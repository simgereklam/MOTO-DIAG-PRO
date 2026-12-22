# -*- coding: utf-8 -*-
"""MOTO DIAG PRO v2.0 — J2534, Viecar Wi-Fi, ABS UDS, Seed-Key, CAN Sniffer, AI ve Atölye Testleri."""
from __future__ import annotations

import ctypes
import struct
from pathlib import Path
from typing import Dict, List, Optional

import pytest
from flask import Flask
from flask_socketio import SocketIO

from motodiag.intelligence import (
    DiagnosticIntelligenceEngine,
    MotoKnowledgeBase,
    SeyfiProAgent,
    WorkshopDatabase,
)
from motodiag.protocols import (
    AbsDiagnosticEngine,
    PassiveCanUdsAnalyzer,
    UdsClient,
    decode_uds_dtc_bytes,
)
from motodiag.security import SeedKeyManager
from motodiag.transports import (
    CanFrame,
    DiagTransport,
    IsoTpAddress,
    J2534Transport,
    TransportCapabilities,
    TransportRegistry,
    ViecarWifiTransport,
    reassemble_elm_isotp,
)
from motodiag.transports.j2534 import (
    ERR_BUFFER_EMPTY,
    IOCTL_READ_VBATT,
    PASSTHRU_MSG,
    PROTOCOL_CAN,
    PROTOCOL_ISO15765,
    STATUS_NOERROR,
)
from motodiag.web import MotoDiagController, register_web_routes


# ---- Yardımcı: Sanal Bosch ABS ECU Cevaplayıcı (ISO-TP üzerinden gerçekçi UDS yanıtları) ----
class FakeAbsBusTransport(DiagTransport):
    transport_type = "mock_bus"
    display_name = "Mock J2534/Viecar Bus"
    capabilities = TransportCapabilities(
        obd2_standard=True, uds_isotp=True, raw_can_sniff=True, battery_voltage_hw=True, multi_ecu_addressing=True
    )

    def __init__(self, expected_key: bytes = b"\x55\x44\x33\x22"):
        self._connected = True
        self._addr: Optional[IsoTpAddress] = None
        self.expected_key = expected_key
        self.dtcs = [bytes([0x40, 0x31, 0x13, 0x09]), bytes([0x40, 0x20, 0x00, 0x89])]  # C0031-13, C0020-00
        self.unlocked = False
        self.seed = b"\xAA\xBB\xCC\xDD"

    def connect(self) -> None:
        self._connected = True

    def close(self) -> None:
        self._connected = False

    def is_connected(self) -> bool:
        return self._connected

    def read_battery_voltage(self) -> Optional[float]:
        return 12.65

    def set_isotp_address(self, address: IsoTpAddress) -> None:
        self._addr = address

    def info(self) -> Dict[str, object]:
        return {"transport_type": self.transport_type, "connected": self._connected, "battery_voltage": 12.65}

    def isotp_exchange(self, payload: bytes, address: Optional[IsoTpAddress] = None, timeout: float = 3.0) -> Optional[bytes]:
        addr = address or self._addr
        # Yalnızca 0x760 -> 0x768 Bosch ABS modülü yanıt verir
        if addr is None or addr.tx_id != 0x760:
            return None
        sid = payload[0]
        if sid == 0x3E:
            return b"\x7E\x00"
        if sid == 0x10:
            return bytes([0x50, payload[1], 0x00, 0x32, 0x01, 0xF4])
        if sid == 0x22 and len(payload) == 3:
            did = (payload[1] << 8) | payload[2]
            dids = {
                0xF187: b"BOSCH-9MP-ABS01",
                0xF189: b"SW2.4.1",
                0xF190: b"JYARJ27E000012345",
                0xF191: b"HW9M-REV3",
            }
            if did in dids:
                return bytes([0x62, payload[1], payload[2]]) + dids[did]
            return bytes([0x7F, 0x22, 0x31])
        if sid == 0x19 and len(payload) >= 2 and payload[1] == 0x02:
            return bytes([0x59, 0x02, 0xFF]) + b"".join(self.dtcs)
        if sid == 0x14:
            self.dtcs = []
            return b"\x54"
        if sid == 0x27 and len(payload) >= 2:
            sub = payload[1]
            if sub == 0x01:
                return bytes([0x67, 0x01]) + (b"\x00\x00\x00\x00" if self.unlocked else self.seed)
            if sub == 0x02:
                if payload[2:] == self.expected_key:
                    self.unlocked = True
                    return b"\x67\x02"
                return b"\x7F\x27\x35"
            return b"\x7F\x27\x12"
        if sid == 0x31:
            if not self.unlocked:
                return b"\x7F\x31\x33"
            return bytes([0x71, payload[1], payload[2], payload[3], 0x00])
        return bytes([0x7F, sid, 0x11])


# ---- 1) J2534 PassThru Mock DLL Testi ----
class MockPassThruDll:
    def __init__(self):
        self.rx_queue: List[bytes] = []
        self.can_frames: List[bytes] = []
        self.filters_started = 0
        self.last_protocol = 0

    def PassThruOpen(self, _name, dev_id_ptr):
        ctypes.cast(dev_id_ptr, ctypes.POINTER(ctypes.c_ulong)).contents.value = 1
        return STATUS_NOERROR

    def PassThruClose(self, _dev_id):
        return STATUS_NOERROR

    def PassThruReadVersion(self, _dev_id, fw, dv, av):
        fw.value = b"FW-1.2"
        dv.value = b"DLL-2.0"
        av.value = b"04.04"
        return STATUS_NOERROR

    def PassThruConnect(self, _dev_id, proto, _flags, _baud, ch_id_ptr):
        self.last_protocol = proto.value
        ch = 10 if proto.value == PROTOCOL_ISO15765 else 20
        ctypes.cast(ch_id_ptr, ctypes.POINTER(ctypes.c_ulong)).contents.value = ch
        return STATUS_NOERROR

    def PassThruDisconnect(self, _ch_id):
        return STATUS_NOERROR

    def PassThruStartMsgFilter(self, _ch_id, _ftype, _mask, _pat, _fc, fid_ptr):
        self.filters_started += 1
        ctypes.cast(fid_ptr, ctypes.POINTER(ctypes.c_ulong)).contents.value = self.filters_started
        return STATUS_NOERROR

    def PassThruStopMsgFilter(self, _ch_id, _fid):
        return STATUS_NOERROR

    def PassThruIoctl(self, _ch_id, ioctl_id, _inp, outp):
        if ioctl_id.value == IOCTL_READ_VBATT and outp is not None:
            ctypes.cast(outp, ctypes.POINTER(ctypes.c_ulong)).contents.value = 12850
        return STATUS_NOERROR

    def PassThruWriteMsgs(self, _ch_id, msg_ptr, _num_ptr, _timeout):
        msg = msg_ptr._obj
        raw = msg.get_data()
        tx_id = struct.unpack(">I", raw[:4])[0]
        body = raw[4:]
        if tx_id == 0x760 and body == b"\x27\x01":
            # Önce 0x78 ResponsePending, ardından gerçek 0x67 0x01 SEED!
            self.rx_queue.append(struct.pack(">I", 0x768) + b"\x7F\x27\x78")
            self.rx_queue.append(struct.pack(">I", 0x768) + b"\x67\x01\xDE\xAD\xBE\xEF")
        return STATUS_NOERROR

    def PassThruReadMsgs(self, ch_id, msg_buf, num_ptr, _timeout):
        if ch_id.value == 20:  # RAW CAN Sniffer
            if not self.can_frames:
                ctypes.cast(num_ptr, ctypes.POINTER(ctypes.c_ulong)).contents.value = 0
                return ERR_BUFFER_EMPTY
            data = self.can_frames.pop(0)
            msg_buf[0].ProtocolID = PROTOCOL_CAN
            msg_buf[0].set_data(data)
            ctypes.cast(num_ptr, ctypes.POINTER(ctypes.c_ulong)).contents.value = 1
            return STATUS_NOERROR
        if not self.rx_queue:
            ctypes.cast(num_ptr, ctypes.POINTER(ctypes.c_ulong)).contents.value = 0
            return ERR_BUFFER_EMPTY
        data = self.rx_queue.pop(0)
        msg_buf._obj.ProtocolID = PROTOCOL_ISO15765
        msg_buf._obj.RxStatus = 0
        msg_buf._obj.set_data(data)
        ctypes.cast(num_ptr, ctypes.POINTER(ctypes.c_ulong)).contents.value = 1
        return STATUS_NOERROR


def test_j2534_isotp_and_raw_can_sniffer():
    mock_dll = MockPassThruDll()
    tr = J2534Transport(dll_path="mock.dll", device_name="MockOpenPort", dll_handle=mock_dll)
    tr.connect()
    assert tr.is_connected()
    assert tr.read_battery_voltage() == 12.85

    abs_addr = IsoTpAddress(tx_id=0x760, rx_id=0x768, name="Bosch ABS")
    resp = tr.isotp_exchange(b"\x27\x01", address=abs_addr, timeout=2.0)
    assert resp == b"\x67\x01\xDE\xAD\xBE\xEF"

    # Pasif CAN Sniff kanalı testi
    tr.start_can_sniff(bitrate=500000)
    mock_dll.can_frames.append(struct.pack(">I", 0x768) + b"\x06\x67\x01\x11\x22\x33\x44\x00")
    frames = tr.read_can_frames(max_frames=4, timeout=0.1)
    assert len(frames) == 1
    assert frames[0].arb_id == 0x768
    assert frames[0].data.startswith(b"\x06\x67\x01")
    tr.close()
    assert not tr.is_connected()


def test_viecar_isotp_reassembly_and_hex_pid_bitmap():
    # ATCAF1 çok çerçeveli VIN yanıtı
    multiline = "014\r\n0: 62 F1 90 4A 59 41\r\n1: 52 4A 32 37 45 30 30\r\n2: 30 30 31 32 33 34 35"
    assembled = reassemble_elm_isotp(multiline)
    assert assembled is not None
    assert assembled[:3] == b"\x62\xF1\x90"
    assert b"JYARJ27E" in assembled

    # Ham ISO-TP (ATCAF0) FF + CF
    raw_isotp = "10 0A 62 F1 89 53 57 32\n21 2E 34 2E 31 00 00 00"
    assembled2 = reassemble_elm_isotp(raw_isotp)
    assert assembled2 == b"\x62\xF1\x89SW2.4.1"

    # Hex PID bitmap testi (0100 -> 4100 + 4 bayt bitmap; bit 12=RPM 0x0C, bit 32=0x20 devam)
    v = ViecarWifiTransport.__new__(ViecarWifiTransport)
    v._exchange = lambda cmd, wait=4.0: "412000000000" if cmd == "0120" else "NO DATA"
    # 0x0C (12. PID) -> byte1 bit(7 - 3) = 0x10; 0x20 (32. PID) -> byte3 bit0 = 0x01
    pids = v._discover_supported_pids("410000100001")
    assert pids is not None
    assert 0x0C in pids
    assert 0x20 in pids


def test_abs_discovery_dtcs_seed_key_plugin_and_lockout_guard(tmp_path: Path):
    # Geçici Python Seed-Key eklentisi oluştur (ör. XOR 0xFF algoritması)
    plugin_file = tmp_path / "test_xor_abs.py"
    plugin_file.write_text(
        "PLUGIN_META = {'name': 'Test XOR ABS', 'brands': ['yamaha']}\n"
        "def compute_key(seed, level, ecu_info):\n"
        "    return bytes(b ^ 0xFF for b in seed)\n",
        encoding="utf-8",
    )
    expected_key = bytes(b ^ 0xFF for b in b"\xAA\xBB\xCC\xDD")
    bus = FakeAbsBusTransport(expected_key=expected_key)
    sk_mgr = SeedKeyManager(plugins_dir=tmp_path)
    kb = MotoKnowledgeBase()
    engine = AbsDiagnosticEngine(transport=bus, seed_key_manager=sk_mgr, dtc_lookup=kb.dtc_title)

    # 1) ABS otomatik keşif
    found = engine.discover_abs_modules(brand="yamaha")
    assert len(found) == 1
    assert found[0]["vendor"] == "BOSCH"
    assert found[0]["address"]["tx_id"] == "0x760"

    # 2) Modüle bağlan ve ABS DTC oku + sil
    conn_res = engine.connect_module(0x760, 0x768)
    assert conn_res["ok"]
    dtc_res = engine.read_abs_dtcs()
    assert dtc_res["ok"]
    assert [d["code"] for d in dtc_res["dtcs"]] == ["C0031", "C0020"]

    # 3) Güvenli seviye tarama (sadece RequestSeed)
    scan_res = engine.scan_security_levels(levels=[0x01, 0x03])
    assert len(scan_res["supported_levels"]) == 1
    assert scan_res["supported_levels"][0]["seed_compact"] == "AABBCCDD"

    # 4) Lockout Guard testi: 2 yanlış manuel key sonrası 3. gönderim engellenmeli!
    bad1 = engine.unlock_with_provider(level=0x01, provider_id="manual", seed_hex="AABBCCDD", manual_key_hex="00000000")
    assert not bad1["ok"]
    bad2 = engine.unlock_with_provider(level=0x01, provider_id="manual", seed_hex="AABBCCDD", manual_key_hex="11111111")
    assert not bad2["ok"]
    blocked = engine.unlock_with_provider(level=0x01, provider_id="manual", seed_hex="AABBCCDD", manual_key_hex="22222222")
    assert not blocked["ok"]
    assert "DENEME KORUMASI" in blocked["message"]

    # Korumayı sıfırla ve Python eklentisiyle kilidi aç!
    engine.uds.lockout_guard.reset()
    unlock_res = engine.unlock_with_provider(level=0x01, provider_id="py:test_xor_abs", request_fresh_seed=True)
    assert unlock_res["ok"]
    assert unlock_res["unlocked"] is True

    # Kilit açıldıktan sonra 0x31 Rutin Kontrolü çalışmalı (onay şartıyla)
    unconfirmed = engine.run_routine("FF01", confirmed=False)
    assert not unconfirmed["ok"]
    confirmed = engine.run_routine("FF01", confirmed=True)
    assert confirmed["ok"]

    # ABS arıza silme doğrulamalı
    clr = engine.clear_abs_dtcs()
    assert clr["ok"]
    engine.stop()


def test_passive_can_sniffer_captures_seed_key_pair():
    analyzer = PassiveCanUdsAnalyzer()
    seq = [
        CanFrame(1.0, 0x760, bytes.fromhex("02 10 03 00 00 00 00 00")),
        CanFrame(1.1, 0x768, bytes.fromhex("06 50 03 00 32 01 F4 00")),
        CanFrame(1.2, 0x760, bytes.fromhex("02 27 01 00 00 00 00 00")),
        CanFrame(1.3, 0x768, bytes.fromhex("06 67 01 DE AD BE EF 00")),
        CanFrame(1.4, 0x760, bytes.fromhex("06 27 02 12 34 56 78 00")),
        CanFrame(1.5, 0x768, bytes.fromhex("02 67 02 00 00 00 00 00")),
    ]
    for f in seq:
        analyzer.feed_frame(f)

    assert len(analyzer.seed_key_pairs) == 1
    pair = analyzer.seed_key_pairs[0]
    assert pair.tx_id == "0x760"
    assert pair.rx_id == "0x768"
    assert pair.level == 0x01
    assert pair.seed_hex == "DE AD BE EF"
    assert pair.key_hex == "12 34 56 78"
    assert pair.unlocked is True


def test_root_cause_intelligence_workshop_db_and_web_api(tmp_path: Path):
    kb = MotoKnowledgeBase()
    db = WorkshopDatabase(db_path=tmp_path / "test_ws.db")
    intel = DiagnosticIntelligenceEngine(kb)

    # Ortak 5V sensör hattı + ABS güç korelasyonu + yüksek şarj testi
    res = intel.analyze(
        engine_dtcs=["P0107", "P0122", "P0563"],
        abs_dtcs=["U0121", "C0031"],
        live_data={"rpm": 0, "map": 60, "voltage": 15.6},
    )
    assert res["risk_score"] >= 80
    titles = " ".join(f["title"] for f in res["findings"])
    assert "5V" in titles
    assert "ABS" in titles
    assert "Aşırı Şarj" in titles

    # Atölye çözülen vaka hafızası + Seyfi Pro AI geri çağırma
    db.save_repair_case(
        brand="Yamaha",
        model="NMAX 155",
        year=2022,
        dtcs="C0031",
        symptom="ABS ışığı yanıyor",
        root_cause="Ön okuyucu halka 2.5mm açık",
        solution="Hava aralığı 0.8mm ayarlandı, ABS düzeldi",
    )
    agent = SeyfiProAgent(kb=kb, analyzer=intel, db=db)
    reply = agent.ask("C0031 ABS ışığı yanıyor ne yapayım?", context={"abs_dtcs": ["C0031"]})
    assert reply["ok"]
    assert "ATÖLYE TECRÜBESİ" in reply["answer"]
    assert "0.8mm" in reply["answer"]

    # Flask Pro Cockpit uçtan uca API testi
    app = Flask(__name__)
    sio = SocketIO(app, async_mode="threading")
    ctrl = MotoDiagController(db_path=tmp_path / "api.db", plugins_dir=tmp_path)
    ctrl.attach_transport(FakeAbsBusTransport(expected_key=b"\x11\x22\x33\x44"))
    register_web_routes(app, sio, ctrl)

    client = app.test_client()
    assert client.get("/pro").status_code == 200
    r_conn = client.post("/api/abs/connect", json={"tx_id": "760", "rx_id": "768"}).get_json()
    assert r_conn["ok"]
    r_seed = client.post("/api/abs/seedkey/request_seed", json={"level": 1, "session_type": 3}).get_json()
    assert r_seed["ok"] and r_seed["seed_compact"] == "AABBCCDD"
    r_unlock = client.post(
        "/api/abs/seedkey/unlock",
        json={"level": 1, "provider_id": "manual", "seed_hex": "AABBCCDD", "manual_key_hex": "11 22 33 44"},
    ).get_json()
    assert r_unlock["ok"] and r_unlock["unlocked"] is True
    assert client.get("/report/latest").status_code == 200
    assert "J2534" in str(TransportRegistry.list_types())

    # Orijinal masaüstü arayüzünün / adresinde korunduğunu ve ABS Seed-Key'in içine gömüldüğünü doğrula
    import SEYFI_USTA_MASAUSTU as desktop_app
    desktop_client = desktop_app.app.test_client()
    root_html = desktop_client.get("/").get_data(as_text=True)
    assert "SMART GAUGE" in root_html
    assert "0x27 SEED-KEY LABORATUVARI" in root_html
    assert "absRequestSeed()" in root_html

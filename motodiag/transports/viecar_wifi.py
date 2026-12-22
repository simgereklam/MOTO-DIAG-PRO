# -*- coding: utf-8 -*-
"""Viecar Wi-Fi / ELM327 TCP taşıma katmanı.

Hem standart OBD-II (Mode 01/02 Freeze Frame/03/04/07/09/0A) hem de
çoklu ECU / ABS için tam ISO 15765-4 CAN / ISO-TP UDS desteği sağlar:
- ATSH / ATCRA / ATFCSH / ATFCSD / ATFCSM ile herhangi bir ABS veya motor ECU'suna adresleme
- Tek çerçeve (SF) ve çok çerçeveli (FF + CF) ISO-TP otomatik birleştirme
- UDS 0x7F xx 0x78 (ResponsePending) bekleme yönetimi
- Hex tabanlı PID destek bitmap keşfi (0100/0120/0140/0160)
- Pasif CAN dinleme (ATMA) desteği
"""
from __future__ import annotations

import re
import socket
import threading
import time
from typing import Any, Dict, List, Optional, Set, Tuple

from .base import (
    AdapterCandidate,
    CanFrame,
    DiagTransport,
    IsoTpAddress,
    TransportCapabilities,
    TransportError,
)


def _tcp_probe(ip: str, port: int, timeout: float = 0.6) -> bool:
    try:
        with socket.create_connection((ip, port), timeout=timeout):
            return True
    except OSError:
        return False


def discover_viecar_wifi_candidates() -> List[AdapterCandidate]:
    """Bilinen Viecar / ELM327 Wi-Fi uç noktalarını tarar."""
    endpoints = [
        ("192.168.0.10", 35000),
        ("192.168.0.11", 35000),
        ("192.168.1.5", 35000),
        ("192.168.1.10", 35000),
        ("192.168.0.10", 35001),
        ("192.168.4.1", 35000),
    ]
    found: List[AdapterCandidate] = []
    for ip, port in endpoints:
        if _tcp_probe(ip, port):
            target = f"{ip}:{port}"
            found.append(
                AdapterCandidate(
                    transport_type="viecar_wifi",
                    target=target,
                    label=f"Viecar / ELM327 Wi-Fi ({target})",
                    details={"host": ip, "port": port},
                )
            )
    return found


def reassemble_elm_isotp(raw_response: str) -> Optional[bytes]:
    """ELM327 çok satırlı / ISO-TP yanıtından UDS/OBD veri yükünü ayrıştırır.

    Hem ATCAF1 (ELM otomatik ISO-TP ayrıştırmalı: '012\\n0: 62 F1 90 ...\\n1: ...')
    hem de tek satırlı ('62 F1 90 56 ...') hem de ham ISO-TP (ATCAF0:
    '03 7F 27 35', '10 14 62 F1 ... / 21 ...') formatlarını destekler.
    """
    if not raw_response:
        return None
    upper = raw_response.upper()
    if any(
        err in upper
        for err in (
            "NO DATA",
            "UNABLE TO CONNECT",
            "BUS INIT: ERROR",
            "CAN ERROR",
            "STOPPED",
            "BUFFER FULL",
            "?",
        )
    ):
        return None

    lines = [ln.strip() for ln in upper.replace("\r", "\n").splitlines() if ln.strip()]
    if not lines:
        return None

    # 1) ELM327 ATCAF1 çok çerçeveli formatı:
    #    "014" (toplam hex bayt sayısı)
    #    "0: 62 F1 90 59 53 33"
    #    "1: 31 32 33 34 35 36 37"
    indexed_frames: Dict[int, bytes] = {}
    declared_len: Optional[int] = None
    for ln in lines:
        if re.fullmatch(r"[0-9A-F]{3}", ln):
            declared_len = int(ln, 16)
            continue
        m = re.match(r"^([0-9A-F])\s*:\s*([0-9A-F\s]+)$", ln)
        if m:
            seq = int(m.group(1), 16)
            hex_str = re.sub(r"[^0-9A-F]", "", m.group(2))
            if len(hex_str) % 2 == 0 and hex_str:
                indexed_frames[seq] = bytes.fromhex(hex_str)

    if indexed_frames:
        assembled = bytearray()
        for seq in sorted(indexed_frames.keys()):
            assembled.extend(indexed_frames[seq])
        if declared_len is not None and declared_len > 0:
            return bytes(assembled[:declared_len])
        return bytes(assembled)

    # 2) Ham ISO-TP çerçeveleri (ATCAF0 veya satır başı PCI baytı)
    raw_frames: List[bytes] = []
    for ln in lines:
        if ln.startswith("SEARCHING"):
            continue
        hex_str = re.sub(r"[^0-9A-F]", "", ln)
        if len(hex_str) >= 2 and len(hex_str) % 2 == 0:
            raw_frames.append(bytes.fromhex(hex_str))

    if not raw_frames:
        return None

    # Birden fazla ham 8-baytlık CAN çerçevesinde PCI kontrolü (FF=0x1x, CF=0x2x)
    first = raw_frames[0]
    if len(raw_frames) > 1 and (first[0] & 0xF0) == 0x10 and len(first) >= 2:
        total_len = ((first[0] & 0x0F) << 8) | first[1]
        assembled = bytearray(first[2:])
        for frame in raw_frames[1:]:
            if frame and (frame[0] & 0xF0) == 0x20:
                assembled.extend(frame[1:])
        return bytes(assembled[:total_len])

    # Tek satır: ATCAF1 tek çerçeve yanıtı doğrudan UDS payload'udur (ör. "67 01 AA BB CC DD")
    if len(raw_frames) == 1:
        return first

    # Birden fazla tek çerçeve yanıtı (ör. önce 7F xx 78 ResponsePending sonra gerçek yanıt)
    for frame in raw_frames:
        if len(frame) >= 3 and frame[0] == 0x7F and frame[2] == 0x78:
            continue
        return frame
    return raw_frames[-1]


class ViecarWifiTransport(DiagTransport):
    """Viecar Wi-Fi / ELM327 TCP adaptörü için hem OBD-II hem tam UDS/ABS sürücüsü."""

    transport_type = "viecar_wifi"
    display_name = "Viecar Wi-Fi (ELM327 TCP / CAN-UDS)"
    capabilities = TransportCapabilities(
        obd2_standard=True,
        uds_isotp=True,
        raw_can_sniff=True,
        kline_kwp=True,
        battery_voltage_hw=True,
        multi_ecu_addressing=True,
        extended_can_29bit=True,
    )

    PID_COMMANDS = {
        "RPM": "010C",
        "SPEED": "010D",
        "COOLANT_TEMP": "0105",
        "THROTTLE_POS": "0111",
        "INTAKE_PRESSURE": "010B",
        "INTAKE_TEMP": "010F",
        "CONTROL_MODULE_VOLTAGE": "0142",
        "SHORT_FUEL_TRIM_1": "0106",
        "LONG_FUEL_TRIM_1": "0107",
        "ENGINE_LOAD": "0104",
        "TIMING_ADVANCE": "010E",
        "MAF": "0110",
        "O2_B1S1": "0114",
        "O2_SENSOR_B1S1": "0114",
        "O2_SENSOR_1": "0114",
        "OIL_TEMP": "015C",
        "TEMP": "0105",
        "TPS": "0111",
        "MAP": "010B",
        "IAT": "010F",
        "VOLT": "0142",
        "STFT": "0106",
        "LTFT": "0107",
        "LOAD": "0104",
        "TIMING": "010E",
        "O2": "0114",
    }

    def __init__(
        self,
        host: str = "192.168.0.10",
        port: int = 35000,
        timeout: float = 4.0,
        require_ecu_probe: bool = False,
        sock: Optional[socket.socket] = None,
    ):
        if ":" in host and not host.startswith("["):
            parts = host.replace("socket://", "", 1).rsplit(":", 1)
            host = parts[0]
            if parts[1].isdigit():
                port = int(parts[1])
        self.host = host.strip()
        self.port = int(port)
        self.timeout = float(timeout)
        self.require_ecu_probe = require_ecu_probe
        self._injected_sock = sock

        self.sock: Optional[socket.socket] = None
        self._lock = threading.RLock()
        self._closed = True
        self._sniffing = False
        self._uds_mode = False
        self._current_address: Optional[IsoTpAddress] = None

        self.adapter_identity = ""
        self.protocol = ""
        self.supported_pids: Optional[Set[int]] = None
        self.last_support_response = ""
        self._live_aux_index = 0
        self._pid_retry_after: Dict[str, float] = {}

    def connect(self) -> None:
        with self._lock:
            if not self._closed and self.sock is not None:
                return
            try:
                if self._injected_sock is not None:
                    self.sock = self._injected_sock
                else:
                    self.sock = socket.create_connection((self.host, self.port), timeout=4.0)
                self.sock.settimeout(0.25)
                self._closed = False

                self._exchange("ATZ", wait=2.0)
                for cmd in ("ATE0", "ATL0", "ATS0", "ATH0", "ATSP0", "ATAT1", "ATAL"):
                    self._exchange(cmd, wait=1.5)
                self.adapter_identity = self._exchange("ATI", wait=1.5)
                self.protocol = self._exchange("ATDP", wait=1.5)

                # Motor ECU 0100 yoklaması: ABS modülüne direkt bağlanırken zorunlu değilse hata fırlatma
                support = self._exchange("0100", wait=4.5)
                self.last_support_response = support
                if self._has_response(support, "4100"):
                    self.supported_pids = self._discover_supported_pids(support)
                elif self.require_ecu_probe:
                    raise TransportError(
                        "Adaptör yanıt verdi ancak motor ECU 0100 destek sorgusuna geçerli cevap vermedi: "
                        + self._short(support)
                    )
                else:
                    self.supported_pids = None
            except Exception as exc:
                self.close()
                if isinstance(exc, TransportError):
                    raise
                raise TransportError(f"Viecar Wi-Fi bağlantısı kurulamadı ({self.host}:{self.port}): {exc}") from exc

    def close(self) -> None:
        with self._lock:
            self._sniffing = False
            self._closed = True
            if self.sock is not None:
                try:
                    self.sock.close()
                except OSError:
                    pass
                self.sock = None

    def is_connected(self) -> bool:
        return not self._closed and self.sock is not None

    def port_name(self) -> str:
        return f"{self.host}:{self.port}"

    def protocol_name(self) -> str:
        return self._short(self.protocol or "Otomatik protokol")

    @staticmethod
    def _short(value: str) -> str:
        return (value or "").replace("\r", " ").replace("\n", " ").strip()[:180]

    @staticmethod
    def _has_response(raw: str, prefix: str) -> bool:
        compact = re.sub(r"[^0-9A-F]", "", (raw or "").upper())
        return prefix in compact

    @staticmethod
    def _hex_payload(raw: str) -> str:
        text = (raw or "").upper()
        if any(x in text for x in ("NO DATA", "UNABLE TO CONNECT", "BUS INIT: ERROR", "STOPPED", "?")):
            return ""
        return re.sub(r"[^0-9A-F]", "", text)

    def _discover_supported_pids(self, first_response: str) -> Optional[Set[int]]:
        """0100 / 0120 / 0140 / 0160 HEX bitmap zincirini okuyup desteklenen PID'leri döndürür."""
        supported: Set[int] = set()
        response = first_response
        for block_base in (0x00, 0x20, 0x40, 0x60):
            prefix = f"41{block_base:02X}"
            payload = self._hex_payload(response)
            pos = payload.find(prefix)
            if pos < 0:
                return supported if supported else None
            hex_data = payload[pos + len(prefix) :]
            if len(hex_data) < 8:
                return supported if supported else None
            try:
                bitmap = bytes.fromhex(hex_data[:8])
            except ValueError:
                return supported if supported else None
            for bit_index in range(32):
                if bitmap[bit_index // 8] & (1 << (7 - (bit_index % 8))):
                    supported.add(block_base + 1 + bit_index)
            # Son bit (0x20, 0x40, 0x60, 0x80) bir sonraki bloğun varlığını gösterir
            next_base = block_base + 0x20
            if block_base == 0x60 or next_base not in supported:
                break
            response = self._exchange(f"01{next_base:02X}", wait=4.0)
        return supported

    def pid_supported(self, pid_hex: str) -> bool:
        if self.supported_pids is None:
            return True
        try:
            return int(pid_hex, 16) in self.supported_pids
        except (TypeError, ValueError):
            return False

    def _exchange(self, command: str, wait: Optional[float] = None) -> str:
        with self._lock:
            if self._closed or self.sock is None:
                raise TransportError("Viecar adaptör soketi kapalı.")
            if self._sniffing:
                self.stop_can_sniff()
            timeout = self.timeout if wait is None else wait
            self.sock.sendall((command.strip() + "\r").encode("ascii"))
            deadline = time.monotonic() + timeout
            chunks: List[str] = []
            while time.monotonic() < deadline:
                try:
                    part = self.sock.recv(4096)
                    if not part:
                        self._closed = True
                        raise TransportError("Viecar adaptörü TCP bağlantısını kapattı.")
                    text = part.decode("ascii", errors="ignore")
                    chunks.append(text)
                    if ">" in text:
                        break
                except socket.timeout:
                    continue
                except OSError as exc:
                    self._closed = True
                    raise TransportError(f"Viecar iletişim hatası: {exc}") from exc
            return "".join(chunks).replace(">", "").strip()

    def send_raw_command(self, command: str, timeout: float = 4.0) -> str:
        return self._exchange(command, wait=timeout)

    def read_battery_voltage(self) -> Optional[float]:
        try:
            raw = self._exchange("ATRV", wait=2.0)
            m = re.search(r"([0-9]+(?:\.[0-9]+)?)\s*V", raw, re.IGNORECASE)
            if m:
                return round(float(m.group(1)), 2)
        except Exception:
            pass
        return None

    # ---- ISO-TP / UDS (ABS & Çoklu ECU Adresleme) ----
    def restore_obd_mode(self) -> None:
        """ABS/UDS adreslemesinden standart motor OBD-II moduna döner."""
        with self._lock:
            if not self.is_connected():
                return
            for cmd in ("ATSP0", "ATSH7DF", "ATCRA", "ATFCSM0", "ATCAF1", "ATH0", "ATS0"):
                try:
                    self._exchange(cmd, wait=1.5)
                except Exception:
                    pass
            self._uds_mode = False
            self._current_address = None

    def set_isotp_address(self, address: IsoTpAddress) -> None:
        """Viecar/ELM327 adaptörünü belirtilen ABS/ECU CAN Tx/Rx adresine kilitler."""
        with self._lock:
            if not self.is_connected():
                raise TransportError("Viecar adaptörü bağlı değil.")
            # 11-bit 500kbps -> ATSP6, 29-bit 500kbps -> ATSP7; 250kbps -> ATSP8 / ATSP9
            if address.bitrate == 250000:
                proto_cmd = "ATSP9" if address.extended else "ATSP8"
            else:
                proto_cmd = "ATSP7" if address.extended else "ATSP6"

            setup_cmds = [
                proto_cmd,
                "ATH0",
                "ATS1",
                "ATCAF1",
                "ATAL",
                "ATST96",  # ~600ms ELM yanıt zaman aşımı
                f"ATSH{address.tx_hex}",
                f"ATCRA{address.rx_hex}",
                f"ATFCSH{address.tx_hex}",
                "ATFCSD300000",
                "ATFCSM1",
            ]
            if address.extended:
                # 29-bit CAN öncelik/üst bayt (ATCP)
                cp_byte = (address.tx_id >> 24) & 0x1F
                setup_cmds.insert(6, f"ATCP{cp_byte:02X}")

            for cmd in setup_cmds:
                self._exchange(cmd, wait=1.5)

            self._uds_mode = True
            self._current_address = address

    def isotp_exchange(
        self,
        payload: bytes,
        address: Optional[IsoTpAddress] = None,
        timeout: float = 3.0,
    ) -> Optional[bytes]:
        with self._lock:
            if not self.is_connected():
                raise TransportError("Viecar adaptörü bağlı değil.")
            if address is not None and address != self._current_address:
                self.set_isotp_address(address)
            hex_req = payload.hex().upper()
            raw = self._exchange(hex_req, wait=max(timeout, 2.5))
            parsed = reassemble_elm_isotp(raw)
            # 0x7F xx 0x78 ResponsePending geldiyse kısa bekleme sonrası ek satırları al
            if parsed and len(parsed) >= 3 and parsed[0] == 0x7F and parsed[2] == 0x78:
                time.sleep(0.4)
                extra = self._drain_extra_response(wait=3.0)
                if extra:
                    parsed2 = reassemble_elm_isotp(extra)
                    if parsed2:
                        return parsed2
            return parsed

    def _drain_extra_response(self, wait: float = 2.0) -> str:
        if self.sock is None:
            return ""
        deadline = time.monotonic() + wait
        chunks: List[str] = []
        while time.monotonic() < deadline:
            try:
                part = self.sock.recv(4096)
                if not part:
                    break
                text = part.decode("ascii", errors="ignore")
                chunks.append(text)
                if ">" in text:
                    break
            except socket.timeout:
                if chunks:
                    break
            except OSError:
                break
        return "".join(chunks).replace(">", "").strip()

    # ---- Pasif CAN Sniffer (ELM327 ATMA) ----
    def start_can_sniff(
        self,
        bitrate: int = 500000,
        filter_ids: Optional[List[int]] = None,
    ) -> None:
        with self._lock:
            if not self.is_connected() or self.sock is None:
                raise TransportError("Viecar adaptörü bağlı değil.")
            proto = "ATSP8" if bitrate == 250000 else "ATSP6"
            for cmd in (proto, "ATH1", "ATS1", "ATCAF0", "ATAL"):
                self._exchange(cmd, wait=1.5)
            if filter_ids and len(filter_ids) == 1:
                self._exchange(f"ATCRA{filter_ids[0]:03X}", wait=1.5)
            else:
                self._exchange("ATCRA", wait=1.5)
            self._sniff_filter_ids = set(filter_ids) if filter_ids else None
            self.sock.sendall(b"ATMA\r")
            self._sniffing = True
            self._sniff_buf = ""

    def read_can_frames(
        self,
        max_frames: int = 32,
        timeout: float = 0.25,
    ) -> List[CanFrame]:
        with self._lock:
            if not self._sniffing or self.sock is None:
                return []
            deadline = time.monotonic() + max(0.05, timeout)
            while time.monotonic() < deadline:
                try:
                    part = self.sock.recv(4096)
                    if not part:
                        break
                    self._sniff_buf += part.decode("ascii", errors="ignore")
                    if "\r" in self._sniff_buf or "\n" in self._sniff_buf:
                        break
                except socket.timeout:
                    break
                except OSError:
                    break

            lines = re.split(r"[\r\n]+", self._sniff_buf)
            self._sniff_buf = lines.pop() if lines else ""
            frames: List[CanFrame] = []
            allowed = getattr(self, "_sniff_filter_ids", None)
            now = time.time()
            for ln in lines:
                tokens = ln.strip().upper().split()
                if len(tokens) < 2:
                    continue
                id_token = tokens[0]
                if not re.fullmatch(r"[0-9A-F]{3}|[0-9A-F]{8}", id_token):
                    continue
                arb_id = int(id_token, 16)
                if allowed is not None and arb_id not in allowed:
                    continue
                data_tokens = [t for t in tokens[1:] if re.fullmatch(r"[0-9A-F]{2}", t)]
                if not data_tokens:
                    continue
                frames.append(
                    CanFrame(
                        timestamp=now,
                        arb_id=arb_id,
                        data=bytes(int(b, 16) for b in data_tokens[:8]),
                        extended=len(id_token) == 8,
                        direction="RX",
                    )
                )
                if len(frames) >= max_frames:
                    break
            return frames

    def stop_can_sniff(self) -> None:
        with self._lock:
            if not self._sniffing:
                return
            self._sniffing = False
            if self.sock is not None:
                try:
                    self.sock.sendall(b"\r")
                    time.sleep(0.15)
                    self._drain_extra_response(wait=0.5)
                except OSError:
                    pass
            try:
                self._exchange("ATH0", wait=1.0)
                self._exchange("ATCAF1", wait=1.0)
            except Exception:
                pass

    # ---- Standart Motor OBD-II Yardımcıları (Mode 01/02/03/04/07/09/0A) ----
    def _ensure_obd_mode(self) -> None:
        if self._uds_mode:
            self.restore_obd_mode()

    def _pid_bytes(self, command: str, response_prefix: str) -> Tuple[Optional[bytes], str]:
        self._ensure_obd_mode()
        raw = self._exchange(command, wait=4.0)
        payload = self._hex_payload(raw)
        pos = payload.find(response_prefix)
        if pos < 0:
            return None, raw
        data = payload[pos + len(response_prefix) :]
        if len(data) < 2:
            return None, raw
        try:
            return bytes.fromhex(data), raw
        except ValueError:
            return None, raw

    def query_pid(self, key: str) -> Optional[float]:
        command = self.PID_COMMANDS.get(key.upper())
        if not command:
            return None
        pid = command[2:]
        if not self.pid_supported(pid):
            return None
        now = time.monotonic()
        if now < self._pid_retry_after.get(pid, 0.0):
            return None
        data, _raw = self._pid_bytes(command, "41" + pid)
        if not data:
            self._pid_retry_after[pid] = now + 8.0
            return None
        self._pid_retry_after.pop(pid, None)
        return self._decode_pid_value(key.upper(), data)

    @staticmethod
    def _decode_pid_value(key_upper: str, data: bytes) -> Optional[float]:
        a = data[0]
        try:
            if key_upper == "RPM":
                return round(((a * 256 + data[1]) / 4.0), 2) if len(data) >= 2 else None
            if key_upper == "SPEED":
                return float(a)
            if key_upper in ("TEMP", "COOLANT_TEMP", "IAT", "INTAKE_TEMP", "OIL_TEMP"):
                return float(a - 40)
            if key_upper in ("TPS", "THROTTLE_POS", "LOAD", "ENGINE_LOAD"):
                return round(a * 100.0 / 255.0, 2)
            if key_upper in ("MAP", "INTAKE_PRESSURE"):
                return float(a)
            if key_upper in ("VOLT", "CONTROL_MODULE_VOLTAGE"):
                return round((a * 256 + data[1]) / 1000.0, 3) if len(data) >= 2 else None
            if key_upper in ("STFT", "SHORT_FUEL_TRIM_1", "LTFT", "LONG_FUEL_TRIM_1"):
                return round((a - 128) * 100.0 / 128.0, 2)
            if key_upper in ("TIMING", "TIMING_ADVANCE"):
                return round(a / 2.0 - 64.0, 2)
            if key_upper == "MAF":
                return round((a * 256 + data[1]) / 100.0, 2) if len(data) >= 2 else None
            if key_upper in ("O2", "O2_B1S1", "O2_SENSOR_B1S1", "O2_SENSOR_1"):
                return round(a / 200.0, 3)
        except (IndexError, ValueError):
            return None
        return None

    @staticmethod
    def _decode_dtc(two_bytes: bytes) -> str:
        a, b = two_bytes[0], two_bytes[1]
        letter = "PCBU"[(a >> 6) & 0x03]
        first = (a >> 4) & 0x03
        second = a & 0x0F
        third = (b >> 4) & 0x0F
        fourth = b & 0x0F
        return f"{letter}{first:X}{second:X}{third:X}{fourth:X}"

    def read_dtcs(self, mode: str = "03") -> Tuple[Optional[List[Tuple[str, str]]], str]:
        self._ensure_obd_mode()
        positive = {"03": "43", "07": "47", "0A": "4A"}.get(mode.upper(), "43")
        raw = self._exchange(mode.upper(), wait=6.0)
        payload = self._hex_payload(raw)
        pos = payload.find(positive)
        if pos < 0:
            if "NO DATA" in raw.upper():
                return [], raw
            return None, raw
        data = payload[pos + 2 :]
        codes: List[Tuple[str, str]] = []
        for i in range(0, len(data) - 3, 4):
            pair = bytes.fromhex(data[i : i + 4])
            if pair != b"\x00\x00":
                codes.append((self._decode_dtc(pair), ""))
        return codes, raw

    def read_freeze_frame(self) -> Dict[str, Any]:
        """OBD-II Mode 02 (Freeze Frame) — arızanın kaydedildiği andaki anlık motor fotoğrafı."""
        self._ensure_obd_mode()
        ff: Dict[str, Any] = {}
        # 020200 -> Freeze Frame'i tetikleyen DTC
        dtc_bytes, _ = self._pid_bytes("020200", "420200")
        if dtc_bytes and len(dtc_bytes) >= 2 and dtc_bytes[:2] != b"\x00\x00":
            ff["trigger_dtc"] = self._decode_dtc(dtc_bytes[:2])

        ff_pids = [
            ("rpm", "0C", "RPM"),
            ("coolant", "05", "TEMP"),
            ("load", "04", "LOAD"),
            ("stft", "06", "STFT"),
            ("ltft", "07", "LTFT"),
            ("map", "0B", "MAP"),
            ("speed", "0D", "SPEED"),
            ("tps", "11", "TPS"),
            ("iat", "0F", "IAT"),
        ]
        for field_name, pid, decode_key in ff_pids:
            data, _ = self._pid_bytes(f"02{pid}00", f"42{pid}00")
            if data:
                val = self._decode_pid_value(decode_key, data)
                if val is not None:
                    ff[field_name] = val
        return ff

    def clear_dtcs(self) -> Tuple[bool, str]:
        self._ensure_obd_mode()
        raw = self._exchange("04", wait=6.0)
        payload = self._hex_payload(raw)
        ok = "44" in payload or "OK" in raw.upper()
        return ok, raw

    def read_vin(self) -> Tuple[Optional[str], str]:
        self._ensure_obd_mode()
        raw = self._exchange("0902", wait=7.0)
        payload = self._hex_payload(raw)
        pos = payload.find("490201")
        if pos < 0:
            return None, raw
        data = payload[pos + 6 :]
        try:
            decoded = bytes.fromhex(data).decode("ascii", errors="ignore")
            vin = "".join(ch for ch in decoded if ch.isalnum())
            return (vin if len(vin) >= 10 else None), raw
        except ValueError:
            return None, raw

    def info(self) -> Dict[str, Any]:
        return {
            "transport_type": self.transport_type,
            "name": self.display_name,
            "target": self.port_name(),
            "connected": self.is_connected(),
            "adapter_identity": self._short(self.adapter_identity),
            "protocol": self.protocol_name(),
            "supported_pid_count": len(self.supported_pids) if self.supported_pids else 0,
            "active_address": self._current_address.to_dict() if self._current_address else None,
            "battery_voltage": self.read_battery_voltage(),
        }

# -*- coding: utf-8 -*-
"""MOTO DIAG PRO v2.0 — Flask + SocketIO Arka Uç Kontrolcüsü.

J2534 PassThru, Viecar Wi-Fi, USB ELM327, python-can, ABS ECU UDS,
SecurityAccess (0x27) Seed-Key, Pasif CAN Sniffer, Motor ECU + Mode 02
Freeze Frame, Kök Neden Korelasyon Motoru, Seyfi Usta Pro AI ve SQLite
Atölye Hafızasını tek bir temiz servis katmanında yönetir.
"""
from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from flask import Flask, jsonify, render_template_string, request
from flask_socketio import SocketIO

from ..intelligence import (
    DiagnosticIntelligenceEngine,
    MotoKnowledgeBase,
    SeyfiProAgent,
    WorkshopDatabase,
)
from ..protocols import AbsDiagnosticEngine, CanSnifferWorker
from ..security import SeedKeyManager
from ..transports import (
    DiagTransport,
    IsoTpAddress,
    TransportError,
    TransportRegistry,
    ViecarWifiTransport,
    discover_j2534_devices,
)
from .cockpit_ui import COCKPIT_HTML


class MotoDiagController:
    """Tüm teşhis oturumu durumunu ve iş mantığını tutan merkezi kontrolcü."""

    def __init__(
        self,
        db_path: Optional[Path] = None,
        plugins_dir: Optional[Path] = None,
        speak_callback: Optional[Callable[[str], None]] = None,
        log_callback: Optional[Callable[[str, str], None]] = None,
    ):
        self.kb = MotoKnowledgeBase()
        self.db = WorkshopDatabase(db_path=db_path)
        self.analyzer = DiagnosticIntelligenceEngine(self.kb)
        self.ai = SeyfiProAgent(kb=self.kb, analyzer=self.analyzer, db=self.db)
        self.seed_key_manager = SeedKeyManager(plugins_dir=plugins_dir)
        self.speak_cb = speak_callback or (lambda _msg: None)
        self.log_cb = log_callback or (lambda _action, _details: None)

        self._lock = threading.RLock()
        self.transport: Optional[DiagTransport] = None
        self.abs_engine: Optional[AbsDiagnosticEngine] = None
        self.sniffer: Optional[CanSnifferWorker] = None

        self.vehicle: Dict[str, Any] = {
            "brand": "yamaha",
            "model": "nmax",
            "year": 2022,
            "plate": "",
            "vin": "",
            "customer": "",
            "connector": "6pin",
            "complaint": "",
        }
        self.engine_dtcs: List[str] = []
        self.abs_dtcs: List[str] = []
        self.freeze_frame: Dict[str, Any] = {}
        self.live_data: Dict[str, Any] = {}

        self._live_stop = threading.Event()
        self._live_thread: Optional[threading.Thread] = None
        self._socketio: Optional[SocketIO] = None

    def bind_socketio(self, sio: SocketIO) -> None:
        self._socketio = sio

    def _emit(self, event: str, data: Dict[str, Any]) -> None:
        if self._socketio is not None:
            try:
                self._socketio.emit(event, data)
            except Exception:
                pass

    # ---- Bağlantı Yönetimi ----
    def discover_transports(self) -> Dict[str, Any]:
        cands = [c.to_dict() for c in TransportRegistry.discover_all()]
        j2534_devs = [d.to_dict() for d in discover_j2534_devices()]
        return {
            "ok": True,
            "types": TransportRegistry.list_types(),
            "candidates": cands,
            "j2534_devices": j2534_devs,
        }

    def connect_transport(self, params: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            self.disconnect_transport()
            t_type = str(params.get("transport_type", "viecar_wifi")).strip().lower()
            try:
                if t_type == "j2534":
                    tr = TransportRegistry.create(
                        "j2534",
                        dll_path=str(params.get("dll_path", "")),
                        bitrate=int(params.get("bitrate") or 500000),
                    )
                elif t_type == "viecar_wifi":
                    target = str(params.get("target") or "192.168.0.10:35000").strip()
                    tr = TransportRegistry.create(
                        "viecar_wifi",
                        host=target,
                        require_ecu_probe=bool(params.get("require_ecu_probe", False)),
                    )
                elif t_type == "elm_serial":
                    tr = TransportRegistry.create(
                        "elm_serial",
                        port=str(params.get("port", "")),
                        baudrate=int(params.get("baudrate") or 38400),
                    )
                elif t_type == "python_can":
                    tr = TransportRegistry.create(
                        "python_can",
                        interface=str(params.get("interface", "socketcan")),
                        channel=str(params.get("channel", "can0")),
                        bitrate=int(params.get("bitrate") or 500000),
                    )
                else:
                    return {"ok": False, "message": f"Desteklenmeyen bağlantı tipi: {t_type}"}

                tr.connect()
                self.transport = tr
                self.abs_engine = AbsDiagnosticEngine(
                    transport=tr,
                    seed_key_manager=self.seed_key_manager,
                    dtc_lookup=self.kb.dtc_title,
                )
                info = tr.info()
                self.log_cb("BAĞLANTI KURULDU", str(info))
                self.speak_cb(f"{tr.display_name} bağlantısı kuruldu. Motor ve ABS teşhisine hazırım.")
                return {"ok": True, "info": info, "message": f"{tr.display_name} bağlantısı kuruldu."}
            except Exception as exc:
                self.transport = None
                self.abs_engine = None
                return {"ok": False, "message": str(exc)}

    def attach_transport(self, transport: DiagTransport) -> None:
        """Dışarıdan (veya testlerden) hazır bir DiagTransport nesnesi bağlar."""
        with self._lock:
            self.transport = transport
            self.abs_engine = AbsDiagnosticEngine(
                transport=transport,
                seed_key_manager=self.seed_key_manager,
                dtc_lookup=self.kb.dtc_title,
            )

    def disconnect_transport(self) -> Dict[str, Any]:
        with self._lock:
            self.stop_live_telemetry()
            if self.sniffer is not None:
                try:
                    self.sniffer.stop()
                except Exception:
                    pass
                self.sniffer = None
            if self.abs_engine is not None:
                try:
                    self.abs_engine.stop()
                except Exception:
                    pass
                self.abs_engine = None
            if self.transport is not None:
                try:
                    self.transport.close()
                except Exception:
                    pass
                self.transport = None
            return {"ok": True, "message": "Adaptör bağlantısı kapatıldı."}

    def transport_info(self) -> Dict[str, Any]:
        if self.transport is None or not self.transport.is_connected():
            return {"connected": False, "info": None}
        return {"connected": True, "info": self.transport.info()}

    # ---- ABS ECU & Seed-Key ----
    def _require_abs(self) -> AbsDiagnosticEngine:
        if self.transport is None or not self.transport.is_connected() or self.abs_engine is None:
            raise TransportError("Önce Bağlantı sekmesinden J2534 veya Viecar Wi-Fi adaptörünü bağlayın.")
        return self.abs_engine

    def discover_abs(self, brand: str = "", bitrate: int = 500000, include_full_range: bool = False) -> Dict[str, Any]:
        try:
            eng = self._require_abs()
            self.stop_live_telemetry()
            modules = eng.discover_abs_modules(
                brand=brand or self.vehicle.get("brand", ""),
                bitrate=bitrate,
                include_full_range=include_full_range,
                on_progress=lambda p: self._emit("abs_scan_progress", p),
            )
            return {
                "ok": True,
                "modules": modules,
                "count": len(modules),
                "message": (
                    f"{len(modules)} yanıt veren ABS/kontrol modülü tespit edildi."
                    if modules
                    else "Aday CAN adreslerinde yanıt veren ABS modülü bulunamadı."
                ),
            }
        except Exception as exc:
            return {"ok": False, "modules": [], "message": str(exc)}

    def connect_abs(self, tx_hex: str, rx_hex: str, extended: bool = False, bitrate: int = 500000) -> Dict[str, Any]:
        try:
            eng = self._require_abs()
            self.stop_live_telemetry()
            tx = int(str(tx_hex).strip().replace("0x", "").replace("0X", ""), 16)
            rx = int(str(rx_hex).strip().replace("0x", "").replace("0X", ""), 16)
            res = eng.connect_module(tx_id=tx, rx_id=rx, extended=extended, bitrate=bitrate)
            if res.get("ok"):
                self.db.save_abs_profile(
                    name=f"{self.vehicle.get('brand','').upper()} {self.vehicle.get('model','')} ABS",
                    tx_id=f"0x{tx:X}",
                    rx_id=f"0x{rx:X}",
                    profile={**res["profile"], "brand": self.vehicle.get("brand", ""), "model": self.vehicle.get("model", "")},
                )
            return res
        except Exception as exc:
            return {"ok": False, "message": str(exc)}

    def read_abs_dtcs(self) -> Dict[str, Any]:
        try:
            eng = self._require_abs()
            res = eng.read_abs_dtcs()
            if res.get("ok"):
                self.abs_dtcs = [d["code"] for d in res.get("dtcs", [])]
                self._persist_current_session()
            return res
        except Exception as exc:
            return {"ok": False, "dtcs": [], "message": str(exc)}

    def clear_abs_dtcs(self) -> Dict[str, Any]:
        try:
            eng = self._require_abs()
            res = eng.clear_abs_dtcs()
            if res.get("ok"):
                self.abs_dtcs = []
            return res
        except Exception as exc:
            return {"ok": False, "message": str(exc)}

    def scan_security_levels(self) -> Dict[str, Any]:
        try:
            eng = self._require_abs()
            res = eng.scan_security_levels()
            for item in res.get("supported_levels", []):
                self._log_seed_event(item, key_hex="", provider="scan_levels", unlocked=item.get("already_unlocked", False))
            return res
        except Exception as exc:
            return {"ok": False, "supported_levels": [], "message": str(exc)}

    def request_abs_seed(self, level: int = 0x01, session_type: int = 0x03) -> Dict[str, Any]:
        try:
            eng = self._require_abs()
            res = eng.request_seed(level=level, session_type=session_type)
            if res.get("ok"):
                self._log_seed_event(res, key_hex="", provider="request_seed", unlocked=res.get("already_unlocked", False))
            return res
        except Exception as exc:
            return {"ok": False, "message": str(exc)}

    def unlock_abs(self, params: Dict[str, Any]) -> Dict[str, Any]:
        try:
            eng = self._require_abs()
            res = eng.unlock_with_provider(
                level=int(params.get("level") or 0x01),
                provider_id=str(params.get("provider_id") or "manual"),
                seed_hex=str(params.get("seed_hex") or ""),
                manual_key_hex=str(params.get("manual_key_hex") or ""),
                dll_path=str(params.get("dll_path") or ""),
                variant=str(params.get("variant") or ""),
                request_fresh_seed=bool(params.get("request_fresh_seed", False)),
            )
            if res.get("seed_hex"):
                uds_r = res.get("uds_response") or {}
                self._log_seed_event(
                    {"level": res.get("level", ""), "seed_hex": res.get("seed_hex", "")},
                    key_hex=str(res.get("key_hex", "")),
                    provider=str(res.get("provider", "")),
                    unlocked=bool(res.get("ok")),
                    nrc=str(uds_r.get("nrc_name") or ""),
                )
            return res
        except Exception as exc:
            return {"ok": False, "message": str(exc)}

    def _log_seed_event(
        self,
        seed_info: Dict[str, Any],
        key_hex: str,
        provider: str,
        unlocked: bool,
        nrc: str = "",
        source: str = "workbench",
    ) -> None:
        prof = (self.abs_engine.active_profile or {}) if self.abs_engine else {}
        addr = prof.get("address") or {}
        ident = prof.get("identification") or {}
        part_no = (ident.get("0xF187") or {}).get("ascii", "")
        self.db.log_seed_key(
            {
                "plate": self.vehicle.get("plate", ""),
                "brand": self.vehicle.get("brand", ""),
                "model": self.vehicle.get("model", ""),
                "tx_id": addr.get("tx_id", "?"),
                "rx_id": addr.get("rx_id", "?"),
                "vendor": prof.get("vendor", ""),
                "part_number": part_no,
                "security_level": seed_info.get("level", ""),
                "seed_hex": seed_info.get("seed_hex", ""),
                "key_hex": key_hex,
                "provider": provider,
                "unlocked": unlocked,
                "nrc": nrc,
                "source": source,
            }
        )

    # ---- Pasif CAN Sniffer ----
    def start_sniffer(self, bitrate: int = 500000, filter_ids: Optional[List[int]] = None) -> Dict[str, Any]:
        try:
            if self.transport is None or not self.transport.is_connected():
                raise TransportError("Önce J2534 veya Viecar Wi-Fi bağlantısını kurun.")
            self.stop_live_telemetry()
            if self.sniffer is not None and self.sniffer.running:
                self.sniffer.stop()

            def _on_seed(pair: Dict[str, Any]) -> None:
                self._emit("sniffer_seed_key", pair)
                if pair.get("seed_hex") and pair.get("key_hex"):
                    self.db.log_seed_key(
                        {
                            "plate": self.vehicle.get("plate", ""),
                            "brand": self.vehicle.get("brand", ""),
                            "model": self.vehicle.get("model", ""),
                            "tx_id": pair.get("tx_id", "?"),
                            "rx_id": pair.get("rx_id", "?"),
                            "security_level": pair.get("level", ""),
                            "seed_hex": pair.get("seed_hex", ""),
                            "key_hex": pair.get("key_hex", ""),
                            "provider": "passive_sniffer",
                            "unlocked": bool(pair.get("unlocked")),
                            "nrc": str(pair.get("nrc") or ""),
                            "source": "can_sniffer",
                        }
                    )

            self.sniffer = CanSnifferWorker(
                transport=self.transport,
                on_uds_event=lambda ev: self._emit("sniffer_uds", ev),
                on_seed_key=_on_seed,
            )
            self.sniffer.start(bitrate=bitrate, filter_ids=filter_ids or None)
            return {"ok": True, "message": f"Pasif CAN & Seed-Key dinleyici başlatıldı ({bitrate} bps)."}
        except Exception as exc:
            return {"ok": False, "message": str(exc)}

    def stop_sniffer(self) -> Dict[str, Any]:
        if self.sniffer is None:
            return {"ok": False, "message": "Aktif CAN sniffer yok."}
        profile = self.sniffer.stop()
        return {"ok": True, "profile": profile, "message": "Pasif CAN dinleme durduruldu ve profil özeti çıkarıldı."}

    # ---- Motor ECU (Viecar Wi-Fi + J2534 OBD-II) ----
    def _read_engine_pid_via_isotp(self, pid: int) -> Optional[bytes]:
        if self.transport is None:
            return None
        addr = IsoTpAddress(tx_id=0x7E0, rx_id=0x7E8, extended=False, name="Motor ECU", bitrate=500000)
        resp = self.transport.isotp_exchange(bytes([0x01, pid]), address=addr, timeout=1.5)
        if resp and len(resp) >= 3 and resp[0] == 0x41 and resp[1] == pid:
            return resp[2:]
        return None

    def read_live_once(self) -> Dict[str, Any]:
        if self.transport is None or not self.transport.is_connected():
            return {}
        data: Dict[str, Any] = {}
        if isinstance(self.transport, ViecarWifiTransport):
            core = ("rpm", "tps", "temp", "map", "volt")
            aux = ("speed", "iat", "stft", "ltft", "o2", "timing", "load")
            keys = list(core) + [aux[self.transport._live_aux_index % len(aux)]]
            self.transport._live_aux_index += 1
            for k in keys:
                val = self.transport.query_pid(k)
                if val is not None:
                    data[k] = val
        else:
            # J2534 / python-can / Serial üzerinden ISO-TP OBD-II Mode 01
            pid_map = [
                ("rpm", 0x0C, "RPM"),
                ("tps", 0x11, "TPS"),
                ("temp", 0x05, "TEMP"),
                ("map", 0x0B, "MAP"),
                ("stft", 0x06, "STFT"),
                ("ltft", 0x07, "LTFT"),
                ("volt", 0x42, "VOLT"),
            ]
            for name, pid, key_u in pid_map:
                raw = self._read_engine_pid_via_isotp(pid)
                if raw:
                    val = ViecarWifiTransport._decode_pid_value(key_u, raw)
                    if val is not None:
                        data[name] = val
            if "volt" not in data:
                vb = self.transport.read_battery_voltage()
                if vb is not None:
                    data["volt"] = vb

        if data:
            self.live_data.update(data)
            self.analyzer.trends.push(data)
        return data

    def start_live_telemetry(self) -> Dict[str, Any]:
        if self.transport is None or not self.transport.is_connected():
            return {"ok": False, "message": "Önce adaptör bağlantısını kurun."}
        if self._live_thread is not None and self._live_thread.is_alive():
            return {"ok": True, "message": "Canlı veri akışı zaten aktif."}
        self._live_stop.clear()

        def _loop() -> None:
            while not self._live_stop.is_set() and self.transport and self.transport.is_connected():
                try:
                    snap = self.read_live_once()
                    if snap:
                        self._emit("telemetry", snap)
                        analysis = self.run_analysis()
                        self._emit("risk_score", {"score": analysis["risk_score"]})
                except Exception:
                    pass
                self._live_stop.wait(0.35)

        self._live_thread = threading.Thread(target=_loop, daemon=True, name="MotoDiag-Live")
        self._live_thread.start()
        return {"ok": True, "message": "Canlı motor telemetri akışı başlatıldı."}

    def stop_live_telemetry(self) -> Dict[str, Any]:
        self._live_stop.set()
        if self._live_thread is not None and self._live_thread.is_alive():
            self._live_thread.join(timeout=1.0)
        self._live_thread = None
        return {"ok": True, "message": "Canlı veri akışı durduruldu."}

    def scan_engine_dtcs(self) -> Dict[str, Any]:
        if self.transport is None or not self.transport.is_connected():
            return {"ok": False, "codes": [], "message": "Adaptör bağlı değil."}
        self.stop_live_telemetry()
        found_plain: List[str] = []
        formatted: List[str] = []
        ff: Dict[str, Any] = {}
        try:
            if isinstance(self.transport, ViecarWifiTransport):
                for mode, label in (("03", "KAYITLI"), ("07", "BEKLEYEN"), ("0A", "KALICI")):
                    codes, _raw = self.transport.read_dtcs(mode)
                    if codes:
                        for c, _d in codes:
                            if c not in found_plain:
                                found_plain.append(c)
                            formatted.append(f"{c} [{label}]: {self.kb.dtc_title(c)}")
                ff = self.transport.read_freeze_frame()
            else:
                addr = IsoTpAddress(tx_id=0x7E0, rx_id=0x7E8, extended=False, name="Motor ECU", bitrate=500000)
                for req_b, pos_b, label in ((0x03, 0x43, "KAYITLI"), (0x07, 0x47, "BEKLEYEN")):
                    resp = self.transport.isotp_exchange(bytes([req_b]), address=addr, timeout=3.0)
                    if resp and resp[0] == pos_b:
                        body = resp[2:] if len(resp) > 2 else b""
                        for i in range(0, len(body) - 1, 2):
                            pair = body[i : i + 2]
                            if pair != b"\x00\x00":
                                c = ViecarWifiTransport._decode_dtc(pair)
                                if c not in found_plain:
                                    found_plain.append(c)
                                formatted.append(f"{c} [{label}]: {self.kb.dtc_title(c)}")

            self.engine_dtcs = found_plain
            self.freeze_frame = ff
            analysis = self.run_analysis()
            self._persist_current_session(analysis)
            msg = (
                "Motor ECU temiz — kayıtlı arıza kodu bulunmadı."
                if not found_plain
                else f"Motor ECU'dan {len(found_plain)} arıza kodu okundu."
            )
            return {"ok": True, "codes": formatted, "plain_codes": found_plain, "freeze_frame": ff, "analysis": analysis, "message": msg}
        except Exception as exc:
            return {"ok": False, "codes": [], "message": f"Motor tarama hatası: {exc}"}

    def clear_engine_dtcs(self) -> Dict[str, Any]:
        if self.transport is None or not self.transport.is_connected():
            return {"ok": False, "message": "Adaptör bağlı değil."}
        self.stop_live_telemetry()
        try:
            if isinstance(self.transport, ViecarWifiTransport):
                ok, raw = self.transport.clear_dtcs()
                if not ok:
                    return {"ok": False, "message": f"ECU Mode 04 silme isteğini onaylamadı: {raw}"}
                time.sleep(0.8)
                after, _ = self.transport.read_dtcs("03")
                if after:
                    rem = [c for c, _ in after]
                    return {"ok": False, "message": f"Silme sonrası kodlar hâlâ mevcut: {', '.join(rem)}"}
                self.engine_dtcs = []
                return {"ok": True, "message": "Motor arıza kodları silindi ve yeniden okunarak doğrulandı."}
            addr = IsoTpAddress(tx_id=0x7E0, rx_id=0x7E8, extended=False, name="Motor ECU", bitrate=500000)
            resp = self.transport.isotp_exchange(bytes([0x04]), address=addr, timeout=4.0)
            if resp and resp[0] == 0x44:
                self.engine_dtcs = []
                return {"ok": True, "message": "Motor ECU 0x04 silme komutunu onayladı (0x44)."}
            return {"ok": False, "message": "Motor ECU silme isteğine olumlu yanıt vermedi."}
        except Exception as exc:
            return {"ok": False, "message": str(exc)}

    def run_analysis(self) -> Dict[str, Any]:
        return self.analyzer.analyze(
            engine_dtcs=self.engine_dtcs,
            abs_dtcs=self.abs_dtcs,
            live_data=self.live_data,
            freeze_frame=self.freeze_frame,
        )

    def _persist_current_session(self, analysis: Optional[Dict[str, Any]] = None) -> int:
        an = analysis or self.run_analysis()
        return self.db.save_scan_session(
            {
                "customer": self.vehicle.get("customer", ""),
                "plate": self.vehicle.get("plate", ""),
                "vin": self.vehicle.get("vin", ""),
                "brand": self.vehicle.get("brand", ""),
                "model": self.vehicle.get("model", ""),
                "year": self.vehicle.get("year", 0),
                "complaint": self.vehicle.get("complaint", ""),
                "transport": self.transport.display_name if self.transport else "Çevrimdışı",
                "risk_score": an["risk_score"],
                "engine_dtcs": self.engine_dtcs,
                "abs_dtcs": self.abs_dtcs,
                "freeze_frame": self.freeze_frame,
                "live_summary": self.live_data,
                "findings": an["findings"],
            }
        )

    def ask_ai(self, question: str) -> Dict[str, Any]:
        ctx = {
            "connected": bool(self.transport and self.transport.is_connected()),
            "transport": self.transport.info() if (self.transport and self.transport.is_connected()) else None,
            "vehicle": self.vehicle,
            "live_data": self.live_data,
            "engine_dtcs": self.engine_dtcs,
            "abs_dtcs": self.abs_dtcs,
            "freeze_frame": self.freeze_frame,
            "abs_profile": self.abs_engine.active_profile if self.abs_engine else None,
            "last_seed": self.abs_engine.last_seed if self.abs_engine else None,
            "lockout_guard": self.abs_engine.uds.lockout_guard.state_dict() if self.abs_engine else None,
        }
        return self.ai.ask(question, context=ctx)


def register_web_routes(app: Flask, socketio: SocketIO, ctrl: MotoDiagController) -> None:
    """Tüm Pro API uç noktalarını ve /pro yedek kokpitini Flask uygulamasına kaydeder."""
    ctrl.bind_socketio(socketio)

    @app.route("/pro")
    def pro_cockpit():
        return render_template_string(COCKPIT_HTML)

    @app.route("/api/transports/discover")
    def api_discover_transports():
        return jsonify(ctrl.discover_transports())

    @app.route("/api/transports/connect", methods=["POST"])
    def api_connect_transport():
        return jsonify(ctrl.connect_transport(request.get_json(silent=True) or {}))

    @app.route("/api/transports/disconnect", methods=["POST"])
    def api_disconnect_transport():
        return jsonify(ctrl.disconnect_transport())

    @app.route("/api/transports/info")
    def api_transport_info():
        return jsonify(ctrl.transport_info())

    @app.route("/api/vehicle", methods=["GET", "POST"])
    def api_vehicle():
        if request.method == "POST":
            data = request.get_json(silent=True) or {}
            ctrl.vehicle.update({k: data[k] for k in data if k in ctrl.vehicle})
            return jsonify({"ok": True, "vehicle": ctrl.vehicle})
        return jsonify({"ok": True, "vehicle": ctrl.vehicle})

    # ---- ABS & Seed-Key ----
    @app.route("/api/abs/discover", methods=["POST"])
    def api_abs_discover():
        d = request.get_json(silent=True) or {}
        return jsonify(
            ctrl.discover_abs(
                brand=str(d.get("brand", "")),
                bitrate=int(d.get("bitrate") or 500000),
                include_full_range=bool(d.get("include_full_range", False)),
            )
        )

    @app.route("/api/abs/connect", methods=["POST"])
    def api_abs_connect():
        d = request.get_json(silent=True) or {}
        return jsonify(
            ctrl.connect_abs(
                tx_hex=str(d.get("tx_id", "760")),
                rx_hex=str(d.get("rx_id", "768")),
                extended=bool(d.get("extended", False)),
                bitrate=int(d.get("bitrate") or 500000),
            )
        )

    @app.route("/api/abs/dtcs/read", methods=["POST"])
    def api_abs_dtcs_read():
        return jsonify(ctrl.read_abs_dtcs())

    @app.route("/api/abs/dtcs/clear", methods=["POST"])
    def api_abs_dtcs_clear():
        return jsonify(ctrl.clear_abs_dtcs())

    @app.route("/api/abs/seedkey/providers")
    def api_seedkey_providers():
        return jsonify({"ok": True, "providers": ctrl.seed_key_manager.reload_plugins()})

    @app.route("/api/abs/seedkey/scan_levels", methods=["POST"])
    def api_seedkey_scan():
        return jsonify(ctrl.scan_security_levels())

    @app.route("/api/abs/seedkey/request_seed", methods=["POST"])
    def api_seedkey_request():
        d = request.get_json(silent=True) or {}
        return jsonify(
            ctrl.request_abs_seed(
                level=int(d.get("level") or 0x01),
                session_type=int(d.get("session_type") or 0x03),
            )
        )

    @app.route("/api/abs/seedkey/unlock", methods=["POST"])
    def api_seedkey_unlock():
        return jsonify(ctrl.unlock_abs(request.get_json(silent=True) or {}))

    @app.route("/api/abs/seedkey/reset_guard", methods=["POST"])
    def api_seedkey_reset_guard():
        if ctrl.abs_engine is None:
            return jsonify({"ok": False, "message": "Aktif ABS bağlantısı yok."})
        ctrl.abs_engine.uds.lockout_guard.reset()
        return jsonify({"ok": True, "lockout_guard": ctrl.abs_engine.uds.lockout_guard.state_dict()})

    @app.route("/api/abs/did", methods=["POST"])
    def api_abs_did():
        d = request.get_json(silent=True) or {}
        try:
            return jsonify(ctrl._require_abs().read_custom_did(str(d.get("did", ""))))
        except Exception as exc:
            return jsonify({"ok": False, "message": str(exc)})

    @app.route("/api/abs/routine", methods=["POST"])
    def api_abs_routine():
        d = request.get_json(silent=True) or {}
        try:
            return jsonify(
                ctrl._require_abs().run_routine(
                    routine_id_hex=str(d.get("routine_id", "")),
                    subfunction=int(d.get("subfunction") or 1),
                    option_hex=str(d.get("option_hex", "")),
                    confirmed=bool(d.get("confirmed", False)),
                )
            )
        except Exception as exc:
            return jsonify({"ok": False, "message": str(exc)})

    # ---- Pasif CAN Sniffer ----
    @app.route("/api/sniffer/start", methods=["POST"])
    def api_sniffer_start():
        d = request.get_json(silent=True) or {}
        return jsonify(
            ctrl.start_sniffer(
                bitrate=int(d.get("bitrate") or 500000),
                filter_ids=d.get("filter_ids"),
            )
        )

    @app.route("/api/sniffer/stop", methods=["POST"])
    def api_sniffer_stop():
        return jsonify(ctrl.stop_sniffer())

    @app.route("/api/sniffer/status")
    def api_sniffer_status():
        if ctrl.sniffer is None:
            return jsonify({"running": False, "profile": None})
        return jsonify({"running": ctrl.sniffer.running, "profile": ctrl.sniffer.analyzer.export_discovered_profile()})

    # ---- Motor ECU & Analiz ----
    @app.route("/api/engine/live/start", methods=["POST"])
    def api_live_start():
        return jsonify(ctrl.start_live_telemetry())

    @app.route("/api/engine/live/stop", methods=["POST"])
    def api_live_stop():
        return jsonify(ctrl.stop_live_telemetry())

    @app.route("/api/engine/dtcs/scan", methods=["POST"])
    def api_engine_scan():
        return jsonify(ctrl.scan_engine_dtcs())

    @app.route("/api/engine/dtcs/clear", methods=["POST"])
    def api_engine_clear():
        return jsonify(ctrl.clear_engine_dtcs())

    @app.route("/api/analysis/run")
    def api_analysis_run():
        return jsonify({"ok": True, "analysis": ctrl.run_analysis()})

    # ---- AI & Atölye ----
    @app.route("/api/ai/ask", methods=["POST"])
    def api_ai_ask():
        d = request.get_json(silent=True) or {}
        return jsonify(ctrl.ask_ai(str(d.get("question", ""))))

    @app.route("/api/ai/config", methods=["POST"])
    def api_ai_config():
        d = request.get_json(silent=True) or {}
        return jsonify(
            ctrl.ai.configure_llm(
                endpoint=str(d.get("endpoint", "")),
                model=str(d.get("model", "")),
                api_key=str(d.get("api_key", "")),
            )
        )

    @app.route("/api/workshop/summary")
    def api_workshop_summary():
        return jsonify(
            {
                "ok": True,
                "sessions": ctrl.db.list_scan_sessions(limit=25),
                "seed_logs": ctrl.db.list_seed_key_logs(limit=40),
                "abs_profiles": ctrl.db.list_abs_profiles(limit=20),
                "cases": ctrl.db.search_repair_cases("", limit=20),
            }
        )

    @app.route("/api/workshop/case", methods=["POST"])
    def api_workshop_case():
        d = request.get_json(silent=True) or {}
        if not str(d.get("symptom", "")).strip() or not str(d.get("solution", "")).strip():
            return jsonify({"ok": False, "message": "Belirti ve çözüm alanları boş olamaz."})
        cid = ctrl.db.save_repair_case(
            symptom=str(d.get("symptom", "")),
            root_cause=str(d.get("root_cause", "")),
            solution=str(d.get("solution", "")),
            brand=str(d.get("brand", "")),
            model=str(d.get("model", "")),
            year=int(d.get("year") or 0),
            dtcs=str(d.get("dtcs", "")),
            notes=str(d.get("notes", "")),
        )
        return jsonify({"ok": True, "case_id": cid, "message": "Vaka atölye hafızasına kaydedildi! Seyfi artık bunu hatırlayacak."})

    @app.route("/report/latest")
    def report_latest():
        sessions = ctrl.db.list_scan_sessions(limit=1)
        if not sessions:
            an = ctrl.run_analysis()
            sess = {**ctrl.vehicle, "risk_score": an["risk_score"], "engine_dtcs": ctrl.engine_dtcs, "abs_dtcs": ctrl.abs_dtcs, "freeze_frame": ctrl.freeze_frame, "live_summary": ctrl.live_data, "findings": an["findings"]}
            return ctrl.db.render_html_report(sess)
        return ctrl.db.render_html_report(sessions[0])

    @app.route("/report/<int:session_id>")
    def report_by_id(session_id: int):
        sessions = ctrl.db.list_scan_sessions(limit=100)
        match = next((s for s in sessions if s["id"] == session_id), None)
        if not match:
            return "Rapor bulunamadı.", 404
        return ctrl.db.render_html_report(match)

# -*- coding: utf-8 -*-
"""Pasif CAN Bus & UDS / Seed-Key Trafik Yakalayıcı (Sniffer & Analyzer).

J2534 ham CAN kanalı, Viecar Wi-Fi (ATMA) veya python-can üzerinden
orijinal servis cihazı (OEM Tester) ile ABS / Motor ECU arasındaki trafiği
pasif olarak dinler:
- ISO 15765-2 tek ve çok çerçeveli (SF / FF + CF) UDS mesajlarını canlı birleştirir
- 0x10 Oturum, 0x22 DID, 0x19 DTC, 0x2F IOControl, 0x31 RoutineControl mesajlarını çözer
- 0x27 / 0x67 SecurityAccess Seed-Key değişimlerini otomatik eşleştirip yakalar!
- Yakalanan oturumdan yeniden kullanılabilir ABS ECU profili JSON'ı üretir.
"""
from __future__ import annotations

import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Callable, Deque, Dict, List, Optional, Tuple

from ..transports.base import CanFrame, DiagTransport
from .uds import decode_nrc

UDS_SERVICE_NAMES: Dict[int, str] = {
    0x10: "DiagnosticSessionControl",
    0x11: "ECUReset",
    0x14: "ClearDiagnosticInformation",
    0x19: "ReadDTCInformation",
    0x22: "ReadDataByIdentifier",
    0x23: "ReadMemoryByAddress",
    0x27: "SecurityAccess",
    0x28: "CommunicationControl",
    0x2E: "WriteDataByIdentifier",
    0x2F: "InputOutputControlByIdentifier",
    0x31: "RoutineControl",
    0x34: "RequestDownload",
    0x36: "TransferData",
    0x37: "RequestTransferExit",
    0x3E: "TesterPresent",
    0x50: "DiagnosticSessionControl (+)",
    0x51: "ECUReset (+)",
    0x54: "ClearDiagnosticInformation (+)",
    0x59: "ReadDTCInformation (+)",
    0x62: "ReadDataByIdentifier (+)",
    0x67: "SecurityAccess (+)",
    0x6E: "WriteDataByIdentifier (+)",
    0x6F: "InputOutputControl (+)",
    0x71: "RoutineControl (+)",
    0x7E: "TesterPresent (+)",
    0x7F: "NegativeResponse",
}


@dataclass
class UdsSniffEvent:
    timestamp: float
    arb_id: int
    extended: bool
    uds_payload: bytes
    service_name: str
    summary: str
    is_security: bool = False

    def to_dict(self) -> Dict[str, Any]:
        width = 8 if self.extended else 3
        return {
            "timestamp": round(self.timestamp, 4),
            "can_id": f"0x{self.arb_id:0{width}X}",
            "service": self.service_name,
            "payload_hex": self.uds_payload.hex(" ").upper(),
            "summary": self.summary,
            "is_security": self.is_security,
        }


@dataclass
class CapturedSeedKeyPair:
    timestamp: float
    tx_id: str
    rx_id: str
    level: int
    seed_hex: str
    key_hex: str = ""
    unlocked: Optional[bool] = None
    nrc: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "timestamp": round(self.timestamp, 3),
            "tx_id": self.tx_id,
            "rx_id": self.rx_id,
            "level": f"0x{self.level:02X}",
            "seed_hex": self.seed_hex,
            "key_hex": self.key_hex,
            "unlocked": self.unlocked,
            "nrc": self.nrc,
        }


class PassiveCanUdsAnalyzer:
    """Ham CAN çerçevelerini ISO-TP olarak birleştirip UDS ve Seed-Key olaylarını çıkarır."""

    def __init__(self, max_events: int = 500):
        self._reassembly: Dict[int, Dict[str, Any]] = {}
        self.events: Deque[UdsSniffEvent] = deque(maxlen=max_events)
        self.seed_key_pairs: List[CapturedSeedKeyPair] = []
        self._pending_seed: Optional[Dict[str, Any]] = None
        self._pending_key_pair: Optional[CapturedSeedKeyPair] = None
        self.discovered_dids: Dict[str, str] = {}
        self.discovered_routines: Dict[str, str] = {}
        self.discovered_ids: Dict[int, int] = {}

    def feed_frame(self, frame: CanFrame) -> Optional[UdsSniffEvent]:
        self.discovered_ids[frame.arb_id] = self.discovered_ids.get(frame.arb_id, 0) + 1
        data = frame.data
        if len(data) < 2:
            return None

        pci_type = data[0] & 0xF0
        payload: Optional[bytes] = None

        if pci_type == 0x00:
            # Single Frame
            length = data[0] & 0x0F
            if 1 <= length <= len(data) - 1:
                payload = data[1 : 1 + length]
        elif pci_type == 0x10:
            # First Frame
            total_len = ((data[0] & 0x0F) << 8) | data[1]
            if total_len > 7:
                self._reassembly[frame.arb_id] = {
                    "expected": total_len,
                    "buf": bytearray(data[2:]),
                    "ts": frame.timestamp,
                }
            return None
        elif pci_type == 0x20:
            # Consecutive Frame
            state = self._reassembly.get(frame.arb_id)
            if state is not None:
                state["buf"].extend(data[1:])
                if len(state["buf"]) >= state["expected"]:
                    payload = bytes(state["buf"][: state["expected"]])
                    del self._reassembly[frame.arb_id]
        elif pci_type == 0x30:
            # Flow Control — veri olayı değil
            return None

        if not payload:
            return None
        return self._decode_uds_event(frame, payload)

    def _decode_uds_event(self, frame: CanFrame, payload: bytes) -> Optional[UdsSniffEvent]:
        sid = payload[0]
        if sid not in UDS_SERVICE_NAMES:
            return None

        svc_name = UDS_SERVICE_NAMES[sid]
        width = 8 if frame.extended else 3
        can_id_str = f"0x{frame.arb_id:0{width}X}"
        summary = f"{svc_name}: {payload.hex(' ').upper()}"
        is_sec = False

        if sid == 0x10 and len(payload) >= 2:
            summary = f"Oturum İsteği → 0x{payload[1]:02X}"
        elif sid == 0x50 and len(payload) >= 2:
            summary = f"Oturum Açıldı → 0x{payload[1]:02X}"
        elif sid == 0x22 and len(payload) >= 3:
            did = f"0x{payload[1]:02X}{payload[2]:02X}"
            summary = f"DID Oku → {did}"
        elif sid == 0x62 and len(payload) >= 3:
            did = f"0x{payload[1]:02X}{payload[2]:02X}"
            val = payload[3:].hex(" ").upper()
            self.discovered_dids[did] = val
            summary = f"DID Yanıt {did} = {val}"
        elif sid == 0x31 and len(payload) >= 4:
            rid = f"0x{payload[2]:02X}{payload[3]:02X}"
            self.discovered_routines[rid] = payload.hex(" ").upper()
            summary = f"Rutin Kontrolü (sub=0x{payload[1]:02X}) → {rid}"
        elif sid == 0x27 and len(payload) >= 2:
            is_sec = True
            sub = payload[1]
            if sub % 2 == 1:
                self._pending_seed = {"tx_id": can_id_str, "level": sub, "ts": frame.timestamp}
                summary = f"🔑 SecurityAccess RequestSeed (Seviye 0x{sub:02X})"
            else:
                key_hex = payload[2:].hex(" ").upper()
                summary = f"🔑 SecurityAccess SendKey (Seviye 0x{sub:02X}) KEY = {key_hex}"
                if self._pending_key_pair and (self._pending_key_pair.level + 1) == sub:
                    self._pending_key_pair.key_hex = key_hex
                    self._pending_key_pair.tx_id = can_id_str
        elif sid == 0x67 and len(payload) >= 2:
            is_sec = True
            sub = payload[1]
            if sub % 2 == 1:
                seed_hex = payload[2:].hex(" ").upper()
                summary = f"🔑 SecurityAccess Seed Yanıtı (0x{sub:02X}) SEED = {seed_hex}"
                tx_id = self._pending_seed["tx_id"] if self._pending_seed else "?"
                pair = CapturedSeedKeyPair(
                    timestamp=frame.timestamp,
                    tx_id=tx_id,
                    rx_id=can_id_str,
                    level=sub,
                    seed_hex=seed_hex,
                )
                self.seed_key_pairs.append(pair)
                self._pending_key_pair = pair
            else:
                summary = f"✅ SecurityAccess KİLİT AÇILDI (Seviye 0x{sub - 1:02X})"
                if self._pending_key_pair and (self._pending_key_pair.level + 1) == sub:
                    self._pending_key_pair.unlocked = True
                    self._pending_key_pair = None
        elif sid == 0x7F and len(payload) >= 3:
            req_sid, nrc = payload[1], payload[2]
            nrc_name, _ = decode_nrc(nrc)
            is_sec = req_sid == 0x27
            summary = f"❌ NRC (Servis 0x{req_sid:02X}): 0x{nrc:02X} {nrc_name}"
            if req_sid == 0x27 and self._pending_key_pair is not None:
                self._pending_key_pair.unlocked = False
                self._pending_key_pair.nrc = f"0x{nrc:02X} {nrc_name}"
                self._pending_key_pair = None

        event = UdsSniffEvent(
            timestamp=frame.timestamp,
            arb_id=frame.arb_id,
            extended=frame.extended,
            uds_payload=payload,
            service_name=svc_name,
            summary=summary,
            is_security=is_sec,
        )
        self.events.append(event)
        return event

    def export_discovered_profile(self) -> Dict[str, Any]:
        """Yakalanan CAN/UDS trafiğinden yeniden kullanılabilir ABS/ECU profili özetler."""
        return {
            "active_can_ids": {f"0x{k:03X}": v for k, v in sorted(self.discovered_ids.items())},
            "discovered_dids": dict(self.discovered_dids),
            "discovered_routines": dict(self.discovered_routines),
            "captured_seed_key_pairs": [p.to_dict() for p in self.seed_key_pairs],
            "uds_event_count": len(self.events),
        }


class CanSnifferWorker:
    """Arka planda çalışan pasif CAN & Seed-Key dinleme işçisi."""

    def __init__(
        self,
        transport: DiagTransport,
        on_frame: Optional[Callable[[Dict[str, Any]], None]] = None,
        on_uds_event: Optional[Callable[[Dict[str, Any]], None]] = None,
        on_seed_key: Optional[Callable[[Dict[str, Any]], None]] = None,
    ):
        self.transport = transport
        self.analyzer = PassiveCanUdsAnalyzer()
        self.on_frame = on_frame
        self.on_uds_event = on_uds_event
        self.on_seed_key = on_seed_key
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self.running = False

    def start(self, bitrate: int = 500000, filter_ids: Optional[List[int]] = None) -> None:
        if self.running:
            return
        self.transport.start_can_sniff(bitrate=bitrate, filter_ids=filter_ids)
        self._stop.clear()
        self.running = True

        def _worker() -> None:
            last_pair_count = len(self.analyzer.seed_key_pairs)
            try:
                while not self._stop.is_set() and self.transport.is_connected():
                    frames = self.transport.read_can_frames(max_frames=32, timeout=0.2)
                    for frame in frames:
                        if self.on_frame:
                            self.on_frame(frame.to_dict())
                        evt = self.analyzer.feed_frame(frame)
                        if evt and self.on_uds_event:
                            self.on_uds_event(evt.to_dict())
                        if len(self.analyzer.seed_key_pairs) > last_pair_count:
                            last_pair_count = len(self.analyzer.seed_key_pairs)
                            if self.on_seed_key:
                                self.on_seed_key(self.analyzer.seed_key_pairs[-1].to_dict())
                        elif evt and evt.is_security and self.analyzer.seed_key_pairs and self.on_seed_key:
                            self.on_seed_key(self.analyzer.seed_key_pairs[-1].to_dict())
            finally:
                self.running = False
                try:
                    self.transport.stop_can_sniff()
                except Exception:
                    pass

        self._thread = threading.Thread(target=_worker, daemon=True, name="CAN-Sniffer")
        self._thread.start()

    def stop(self) -> Dict[str, Any]:
        self._stop.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=1.5)
        self.running = False
        try:
            self.transport.stop_can_sniff()
        except Exception:
            pass
        return self.analyzer.export_discovered_profile()

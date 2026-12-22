# -*- coding: utf-8 -*-
"""ABS Kontrol Ünitesi (ECU) Tarama, Kimlik Okuma, Arıza Teşhisi ve Seed-Key Yönetim Motoru."""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional

from ..security.seed_key import SeedKeyManager
from ..transports.base import DiagTransport, IsoTpAddress
from .uds import UdsClient

# Bilinen motosiklet ABS / Şasi kontrol ünitesi CAN Tx/Rx adres adayları.
# Tarama sırasında yalnızca salt-okunur / zararsız yoklama (0x3E 00 / 0x10 01 / 0x22) gönderilir.
ABS_CANDIDATE_PROFILES: List[Dict[str, Any]] = [
    {
        "id": "iso_abs_760",
        "name": "Standart ABS / Bosch 9M-9MP-10 (0x760/0x768)",
        "brands": ["yamaha", "ktm", "ducati", "triumph", "bmw", "kawasaki"],
        "tx_id": 0x760,
        "rx_id": 0x768,
        "extended": False,
        "bitrate": 500000,
    },
    {
        "id": "yamaha_abs_7b0",
        "name": "Yamaha / ADVICS / Bosch ABS (0x7B0/0x7B8)",
        "brands": ["yamaha", "suzuki"],
        "tx_id": 0x7B0,
        "rx_id": 0x7B8,
        "extended": False,
        "bitrate": 500000,
    },
    {
        "id": "honda_abs_720",
        "name": "Honda / Nissin / Bosch ABS (0x720/0x728)",
        "brands": ["honda", "kawasaki"],
        "tx_id": 0x720,
        "rx_id": 0x728,
        "extended": False,
        "bitrate": 500000,
    },
    {
        "id": "obd_sec_ecu_7e2",
        "name": "İkincil Kontrol Modülü / ABS-TCU (0x7E2/0x7EA)",
        "brands": ["honda", "yamaha", "bmw", "ktm"],
        "tx_id": 0x7E2,
        "rx_id": 0x7EA,
        "extended": False,
        "bitrate": 500000,
    },
    {
        "id": "obd_chassis_7e1",
        "name": "Şanzıman / Şasi Modülü (0x7E1/0x7E9)",
        "brands": ["honda", "yamaha"],
        "tx_id": 0x7E1,
        "rx_id": 0x7E9,
        "extended": False,
        "bitrate": 500000,
    },
    {
        "id": "bosch_abs_713",
        "name": "Bosch ABS / ESP Gen9 (0x713/0x71B)",
        "brands": ["bmw", "ktm", "ducati", "aprilia"],
        "tx_id": 0x713,
        "rx_id": 0x71B,
        "extended": False,
        "bitrate": 500000,
    },
    {
        "id": "abs_740",
        "name": "ABS / IMU Modülü (0x740/0x748)",
        "brands": ["yamaha", "kawasaki", "suzuki"],
        "tx_id": 0x740,
        "rx_id": 0x748,
        "extended": False,
        "bitrate": 500000,
    },
    {
        "id": "abs_7d0",
        "name": "ABS / Gösterge / Şasi (0x7D0/0x7D8)",
        "brands": ["yamaha", "honda", "bmw"],
        "tx_id": 0x7D0,
        "rx_id": 0x7D8,
        "extended": False,
        "bitrate": 500000,
    },
    {
        "id": "abs_7a0",
        "name": "ABS / Continental MK60-MK100 (0x7A0/0x7A8)",
        "brands": ["bmw", "ktm", "triumph"],
        "tx_id": 0x7A0,
        "rx_id": 0x7A8,
        "extended": False,
        "bitrate": 500000,
    },
    {
        "id": "abs_765",
        "name": "ABS / Fren Kontrol (0x765/0x76D)",
        "brands": ["kawasaki", "suzuki", "honda"],
        "tx_id": 0x765,
        "rx_id": 0x76D,
        "extended": False,
        "bitrate": 500000,
    },
    {
        "id": "motor_ecu_7e0",
        "name": "Motor ECU (Referans — 0x7E0/0x7E8)",
        "brands": ["yamaha", "honda", "kawasaki", "suzuki", "bmw", "ktm"],
        "tx_id": 0x7E0,
        "rx_id": 0x7E8,
        "extended": False,
        "bitrate": 500000,
    },
]

COMMON_SECURITY_LEVELS = [0x01, 0x03, 0x05, 0x07, 0x09, 0x11, 0x13, 0x21, 0x61]


def detect_abs_vendor(ident_map: Dict[str, Any]) -> str:
    """Okunan F180–F19E ASCII metinlerinden ABS donanım tedarikçisini tanır."""
    joined = " ".join(str(v.get("ascii", "")) for v in ident_map.values()).upper()
    for vendor in ("BOSCH", "NISSIN", "ADVICS", "CONTINENTAL", "ATE", "BREMBO", "HITACHI", "DENSO", "KEIHIN", "MITSUBISHI"):
        if vendor in joined:
            return vendor
    return "Doğrulanmadı"


class AbsDiagnosticEngine:
    """ABS ECU keşfi, kimlik okuma, arıza tarama/silme ve 0x27 Seed-Key iş akışları."""

    def __init__(
        self,
        transport: DiagTransport,
        seed_key_manager: Optional[SeedKeyManager] = None,
        dtc_lookup: Optional[Callable[[str], str]] = None,
    ):
        self.transport = transport
        self.uds = UdsClient(transport)
        self.seed_key_manager = seed_key_manager or SeedKeyManager()
        self.dtc_lookup = dtc_lookup or (lambda code: "ABS / Üretici arıza kodu")
        self.active_profile: Optional[Dict[str, Any]] = None
        self.last_ident: Dict[str, Any] = {}
        self.last_seed: Optional[Dict[str, Any]] = None
        self.last_dtcs: List[Dict[str, Any]] = []

    def connect_module(
        self,
        tx_id: int,
        rx_id: int,
        extended: bool = False,
        bitrate: int = 500000,
        name: str = "ABS ECU",
        open_extended_session: bool = True,
    ) -> Dict[str, Any]:
        """Belirtilen CAN Tx/Rx adresindeki ABS modülüne bağlanır ve kimlik bilgilerini okur."""
        addr = IsoTpAddress(tx_id=tx_id, rx_id=rx_id, extended=extended, name=name, bitrate=bitrate)
        self.uds.set_address(addr)

        # Önce TesterPresent (0x3E 00) veya Default Session (0x10 01) ile modül varlığını doğrula
        probe = self.uds.tester_present(suppress_response=False)
        if not probe.ok:
            probe = self.uds.diagnostic_session_control(0x01)
        if not probe.ok:
            return {
                "ok": False,
                "address": addr.to_dict(),
                "message": f"0x{addr.tx_hex}/0x{addr.rx_hex} adresinde yanıt veren ABS modülü bulunamadı. ({probe.message})",
            }

        session_info = "Default (0x01)"
        if open_extended_session:
            ext = self.uds.diagnostic_session_control(0x03)
            if ext.ok:
                session_info = "Extended (0x03)"
                self.uds.start_tester_present(interval=2.0)

        ident = self.uds.read_identification()
        vendor = detect_abs_vendor(ident)
        self.last_ident = ident
        self.active_profile = {
            "name": name,
            "address": addr.to_dict(),
            "session": session_info,
            "vendor": vendor,
            "identification": ident,
            "connected_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        }
        return {
            "ok": True,
            "profile": self.active_profile,
            "lockout_guard": self.uds.lockout_guard.state_dict(),
            "message": f"ABS/ECU bağlantısı kuruldu (0x{addr.tx_hex} → 0x{addr.rx_hex}, {session_info}, Tedarikçi: {vendor}).",
        }

    def discover_abs_modules(
        self,
        brand: str = "",
        bitrate: int = 500000,
        include_full_range: bool = False,
        on_progress: Optional[Callable[[Dict[str, Any]], None]] = None,
    ) -> List[Dict[str, Any]]:
        """CAN hattındaki yanıt veren ABS / şasi kontrol ünitelerini güvenle tarar."""
        brand_norm = (brand or "").lower().strip()
        candidates = list(ABS_CANDIDATE_PROFILES)
        if brand_norm:
            # Seçili markaya uyan profilleri öne al
            candidates.sort(key=lambda p: 0 if brand_norm in p["brands"] else 1)

        if include_full_range:
            existing_tx = {c["tx_id"] for c in candidates}
            for tx in range(0x700, 0x7E8):
                if tx in existing_tx or tx == 0x7DF:
                    continue
                candidates.append(
                    {
                        "id": f"scan_{tx:03x}",
                        "name": f"Keşfedilen Modül (0x{tx:03X}/0x{tx + 8:03X})",
                        "brands": [],
                        "tx_id": tx,
                        "rx_id": tx + 8,
                        "extended": False,
                        "bitrate": bitrate,
                    }
                )

        discovered: List[Dict[str, Any]] = []
        total = len(candidates)
        for idx, prof in enumerate(candidates, start=1):
            addr = IsoTpAddress(
                tx_id=prof["tx_id"],
                rx_id=prof["rx_id"],
                extended=bool(prof.get("extended", False)),
                name=prof["name"],
                bitrate=bitrate,
            )
            if on_progress:
                on_progress(
                    {
                        "current": idx,
                        "total": total,
                        "tx": f"0x{addr.tx_hex}",
                        "rx": f"0x{addr.rx_hex}",
                        "name": prof["name"],
                    }
                )
            try:
                self.uds.set_address(addr)
                resp = self.uds.request(bytes([0x3E, 0x00]), timeout=0.6)
                if not resp.ok and resp.nrc is None:
                    resp = self.uds.request(bytes([0x10, 0x01]), timeout=0.6)
                if resp.ok or resp.nrc is not None:
                    ident = self.uds.read_identification([0xF187, 0xF189, 0xF18A, 0xF190, 0xF191, 0xF197])
                    discovered.append(
                        {
                            "id": prof["id"],
                            "name": prof["name"],
                            "address": addr.to_dict(),
                            "vendor": detect_abs_vendor(ident),
                            "identification": ident,
                            "probe_response": resp.to_dict(),
                        }
                    )
            except Exception:
                continue
        return discovered

    def read_abs_dtcs(self) -> Dict[str, Any]:
        resp, dtcs = self.uds.read_dtcs(0xFF)
        if not resp.ok:
            return {"ok": False, "dtcs": [], "message": resp.message, "raw": resp.to_dict()}
        enriched = []
        for item in dtcs:
            desc = self.dtc_lookup(item["code"])
            item["description"] = desc
            enriched.append(item)
        self.last_dtcs = enriched
        return {
            "ok": True,
            "dtcs": enriched,
            "count": len(enriched),
            "message": (
                "ABS ECU'da kayıtlı arıza kodu bulunmadı."
                if not enriched
                else f"ABS ECU'dan {len(enriched)} arıza kodu okundu."
            ),
        }

    def clear_abs_dtcs(self) -> Dict[str, Any]:
        result = self.uds.clear_dtcs(group=0xFFFFFF, verify=True)
        if result["ok"]:
            self.last_dtcs = []
        return result

    # ---- ABS SecurityAccess (0x27) Seed-Key İşlemleri ----
    def scan_security_levels(
        self,
        levels: Optional[List[int]] = None,
        ensure_extended_session: bool = True,
    ) -> Dict[str, Any]:
        """Desteklenen SecurityAccess seviyelerini SADECE RequestSeed ile güvenle keşfeder.

        HİÇBİR tahmin key göndermez — bu nedenle ECU kilitleme riski oluşturmaz.
        """
        if ensure_extended_session and self.uds.active_session != 0x03:
            self.uds.diagnostic_session_control(0x03)

        target_levels = levels or COMMON_SECURITY_LEVELS
        results: List[Dict[str, Any]] = []
        supported_levels: List[Dict[str, Any]] = []
        for lvl in target_levels:
            if lvl % 2 == 0:
                continue
            seed_res = self.uds.security_request_seed(lvl)
            entry = seed_res.to_dict()
            results.append(entry)
            if seed_res.ok:
                supported_levels.append(entry)
                self.last_seed = entry
            # ECU lockout/delay bildirirse taramayı derhal kes
            if seed_res.nrc in (0x36, 0x37):
                break
        return {
            "ok": True,
            "scanned_count": len(results),
            "supported_levels": supported_levels,
            "all_results": results,
            "lockout_guard": self.uds.lockout_guard.state_dict(),
            "message": (
                f"{len(supported_levels)} aktif güvenlik seviyesi (Seed) tespit edildi."
                if supported_levels
                else "Test edilen seviyelerde Seed alınamadı (özel oturum veya ön koşul gerekebilir)."
            ),
        }

    def request_seed(
        self,
        level: int = 0x01,
        session_type: Optional[int] = 0x03,
    ) -> Dict[str, Any]:
        if session_type is not None and self.uds.active_session != session_type:
            sess = self.uds.diagnostic_session_control(session_type)
            if sess.ok:
                self.uds.start_tester_present(interval=2.0)
        res = self.uds.security_request_seed(level)
        out = res.to_dict()
        out["active_session"] = f"0x{self.uds.active_session:02X}"
        out["lockout_guard"] = self.uds.lockout_guard.state_dict()
        if res.ok:
            self.last_seed = out
        return out

    def unlock_with_provider(
        self,
        level: int,
        provider_id: str,
        seed_hex: str = "",
        manual_key_hex: str = "",
        dll_path: str = "",
        variant: str = "",
        request_fresh_seed: bool = False,
    ) -> Dict[str, Any]:
        """Seed alır (veya mevcut seed'i kullanır), seçili sağlayıcı ile Key üretip SendKey gönderir."""
        can_send, guard_msg = self.uds.lockout_guard.can_send_key()
        if not can_send:
            return {
                "ok": False,
                "message": guard_msg,
                "lockout_guard": self.uds.lockout_guard.state_dict(),
            }

        seed_bytes = b""
        if request_fresh_seed or not seed_hex:
            seed_res = self.uds.security_request_seed(level)
            if not seed_res.ok:
                return {
                    "ok": False,
                    "seed": seed_res.to_dict(),
                    "message": seed_res.message,
                    "lockout_guard": self.uds.lockout_guard.state_dict(),
                }
            if seed_res.already_unlocked:
                return {
                    "ok": True,
                    "already_unlocked": True,
                    "seed": seed_res.to_dict(),
                    "message": seed_res.message,
                    "lockout_guard": self.uds.lockout_guard.state_dict(),
                }
            seed_bytes = seed_res.seed
            self.last_seed = seed_res.to_dict()
        else:
            cleaned = "".join(ch for ch in seed_hex.upper() if ch in "0123456789ABCDEF")
            if not cleaned or len(cleaned) % 2 != 0:
                return {"ok": False, "message": "Geçersiz seed HEX değeri."}
            seed_bytes = bytes.fromhex(cleaned)

        key_res = self.seed_key_manager.compute(
            provider_id=provider_id,
            seed=seed_bytes,
            level=level,
            manual_key_hex=manual_key_hex,
            dll_path=dll_path,
            variant=variant,
            ecu_info=self.active_profile or {},
        )
        if not key_res.ok:
            return {
                "ok": False,
                "seed_hex": seed_bytes.hex(" ").upper(),
                "key_compute": key_res.to_dict(),
                "message": key_res.message,
                "lockout_guard": self.uds.lockout_guard.state_dict(),
            }

        send_resp = self.uds.security_send_key(level, key_res.key)
        return {
            "ok": send_resp.ok,
            "unlocked": send_resp.ok,
            "level": f"0x{level:02X}",
            "seed_hex": seed_bytes.hex(" ").upper(),
            "key_hex": key_res.key.hex(" ").upper(),
            "provider": key_res.provider,
            "uds_response": send_resp.to_dict(),
            "lockout_guard": self.uds.lockout_guard.state_dict(),
            "message": send_resp.message,
        }

    def read_custom_did(self, did_hex: str) -> Dict[str, Any]:
        cleaned = "".join(ch for ch in did_hex.upper() if ch in "0123456789ABCDEF")
        if len(cleaned) != 4:
            return {"ok": False, "message": "DID 4 haneli HEX olmalıdır (ör. F190 veya 0100)."}
        did = int(cleaned, 16)
        resp, value = self.uds.read_did(did)
        if not resp.ok or value is None:
            return {"ok": False, "did": f"0x{cleaned}", "message": resp.message, "uds": resp.to_dict()}
        ascii_text = "".join(chr(b) if 32 <= b <= 126 else "." for b in value)
        return {
            "ok": True,
            "did": f"0x{cleaned}",
            "hex": value.hex(" ").upper(),
            "bytes": list(value),
            "ascii": ascii_text,
            "uint16_be": int.from_bytes(value[:2], "big") if len(value) >= 2 else None,
            "message": f"DID 0x{cleaned} okundu ({len(value)} bayt).",
        }

    def run_routine(
        self,
        routine_id_hex: str,
        subfunction: int = 0x01,
        option_hex: str = "",
        confirmed: bool = False,
    ) -> Dict[str, Any]:
        """0x31 RoutineControl (ABS pompa/valf hava alma vb.) — açık kullanıcı onayı ister."""
        if not confirmed:
            return {
                "ok": False,
                "message": "Güvenlik kilidi: Aktif rutin çalıştırmak için kullanıcı onayı (confirmed=True) gereklidir.",
            }
        rid_clean = "".join(ch for ch in routine_id_hex.upper() if ch in "0123456789ABCDEF")
        if len(rid_clean) != 4:
            return {"ok": False, "message": "Rutin kimliği 4 haneli HEX olmalıdır (ör. FF01)."}
        opt_clean = "".join(ch for ch in option_hex.upper() if ch in "0123456789ABCDEF")
        opt_bytes = bytes.fromhex(opt_clean) if (opt_clean and len(opt_clean) % 2 == 0) else b""
        resp = self.uds.routine_control(subfunction, int(rid_clean, 16), opt_bytes)
        return {"ok": resp.ok, "routine_id": f"0x{rid_clean}", "uds": resp.to_dict(), "message": resp.message}

    def stop(self) -> None:
        self.uds.stop_tester_present()

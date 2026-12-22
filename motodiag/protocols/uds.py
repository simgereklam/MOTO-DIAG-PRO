# -*- coding: utf-8 -*-
"""ISO 14229-1 (UDS) istemcisi — Motor ECU, ABS ECU ve TCU kontrol üniteleri için.

J2534 PassThru, Viecar Wi-Fi, USB ELM327 ve python-can dahil herhangi bir
`DiagTransport` üzerinde çalışır.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from ..transports.base import DiagTransport, IsoTpAddress

# ---- ISO 14229-1 Negatif Yanıt Kodları (NRC) ----
NRC_TABLE: Dict[int, Tuple[str, str]] = {
    0x10: ("generalReject", "ECU isteği genel hata ile reddetti."),
    0x11: ("serviceNotSupported", "Bu UDS servisi seçili ECU tarafından desteklenmiyor."),
    0x12: ("subFunctionNotSupported", "İstenen alt fonksiyon (ör. oturum veya güvenlik seviyesi) desteklenmiyor."),
    0x13: ("incorrectMessageLengthOrInvalidFormat", "Mesaj uzunluğu veya formatı ECU beklentisine uymuyor."),
    0x14: ("responseTooLong", "ECU yanıtı maksimum tampon boyutunu aşıyor."),
    0x21: ("busyRepeatRequest", "ECU şu an meşgul; kısa süre sonra tekrar denenmeli."),
    0x22: ("conditionsNotCorrect", "Ön koşullar sağlanmadı (ör. motor çalışıyor, hız > 0 veya kontak konumu uygun değil)."),
    0x24: ("requestSequenceError", "İstek sırası hatalı (ör. önce RequestSeed alınmadan SendKey gönderildi veya oturum açılmadı)."),
    0x31: ("requestOutOfRange", "İstenen DID / rutin / parametre bu ECU aralığı dışında."),
    0x33: ("securityAccessDenied", "Güvenlik kilidi aktif — bu işlem için önce 0x27 SecurityAccess (Seed-Key) açılmalı."),
    0x35: ("invalidKey", "Gönderilen SecurityAccess anahtarı (KEY) geçersiz! Kilitlenmemek için denemeyi durdurun."),
    0x36: ("exceededNumberOfAttempts", "Maksimum hatalı anahtar deneme sayısı aşıldı! ECU güvenlik kilidine geçti."),
    0x37: ("requiredTimeDelayNotExpired", "ECU güvenlik bekleme süresi henüz dolmadı; kontak açık bekleyip tekrar deneyin."),
    0x70: ("uploadDownloadNotAccepted", "Yükleme/indirme kabul edilmedi."),
    0x71: ("transferDataSuspended", "Veri aktarımı askıya alındı."),
    0x72: ("generalProgrammingFailure", "Genel programlama hatası."),
    0x78: ("responsePending", "ECU işlemi sürdürüyor, yanıt bekleniyor."),
    0x7E: ("subFunctionNotSupportedInActiveSession", "Bu alt fonksiyon aktif oturumda desteklenmiyor; Extended Session (0x03) açın."),
    0x7F: ("serviceNotSupportedInActiveSession", "Bu servis aktif oturumda desteklenmiyor; önce 0x10 03 Extended Session açın."),
    0x81: ("rpmTooHigh", "Motor devri çok yüksek — işlem için motor kapalı olmalı."),
    0x82: ("rpmTooLow", "Motor devri çok düşük."),
    0x83: ("engineIsRunning", "Motor çalışıyor — bu işlem yalnızca kontak açık / motor stopta yapılır."),
    0x84: ("engineIsNotRunning", "Motor çalışmıyor."),
    0x88: ("vehicleSpeedTooHigh", "Araç hareket halinde — motosiklet duruyor olmalı."),
    0x92: ("voltageTooHigh", "Akü voltajı çok yüksek."),
    0x93: ("voltageTooLow", "Akü voltajı çok düşük — aküyü şarj edip tekrar deneyin."),
}

STANDARD_IDENT_DIDS: Dict[int, str] = {
    0xF180: "Boot Yazılım Kimliği",
    0xF181: "Uygulama Yazılım Kimliği",
    0xF186: "Aktif Teşhis Oturumu",
    0xF187: "Üretici Yedek Parça No",
    0xF188: "ECU Yazılım Numarası",
    0xF189: "ECU Yazılım Sürümü",
    0xF18A: "Sistem Tedarikçi Kimliği",
    0xF18B: "ECU Üretim Tarihi",
    0xF18C: "ECU Seri Numarası",
    0xF190: "Şasi Numarası (VIN)",
    0xF191: "Donanım Numarası",
    0xF192: "Tedarikçi Donanım No",
    0xF193: "Donanım Sürümü",
    0xF194: "Tedarikçi Yazılım No",
    0xF195: "Yazılım Sürümü",
    0xF197: "Sistem Adı / Motor Tipi",
    0xF19E: "ODX / ASAM Dosya Kimliği",
}


def decode_nrc(nrc: int) -> Tuple[str, str]:
    return NRC_TABLE.get(nrc, (f"NRC_0x{nrc:02X}", f"Bilinmeyen UDS negatif yanıt kodu: 0x{nrc:02X}"))


def decode_uds_dtc_bytes(three_bytes: bytes) -> Tuple[str, str]:
    """3 baytlık ISO 14229 DTC kaydını standart P/C/B/U kodu + FTB alt baytına çevirir."""
    b0, b1, ftb = three_bytes[0], three_bytes[1], three_bytes[2]
    prefix = "PCBU"[(b0 >> 6) & 0x03]
    d1 = (b0 >> 4) & 0x03
    d2 = b0 & 0x0F
    d3 = (b1 >> 4) & 0x0F
    d4 = b1 & 0x0F
    code = f"{prefix}{d1:X}{d2:X}{d3:X}{d4:X}"
    ftb_hex = f"{ftb:02X}"
    return code, ftb_hex


def decode_dtc_status(status_byte: int) -> Dict[str, Any]:
    """ISO 14229-1 DTC Status Availability Mask bitlerini çözer."""
    flags = {
        "raw": f"0x{status_byte:02X}",
        "test_failed": bool(status_byte & 0x01),
        "test_failed_this_cycle": bool(status_byte & 0x02),
        "pending": bool(status_byte & 0x04),
        "confirmed": bool(status_byte & 0x08),
        "test_not_completed_since_clear": bool(status_byte & 0x10),
        "test_failed_since_clear": bool(status_byte & 0x20),
        "test_not_completed_this_cycle": bool(status_byte & 0x40),
        "warning_indicator_requested": bool(status_byte & 0x80),
    }
    labels: List[str] = []
    if flags["test_failed"]:
        labels.append("AKTİF")
    if flags["confirmed"]:
        labels.append("ONAYLI")
    if flags["pending"]:
        labels.append("BEKLEYEN")
    if flags["warning_indicator_requested"]:
        labels.append("ARIZA LAMBASI")
    if not labels and flags["test_failed_since_clear"]:
        labels.append("GEÇMİŞ")
    flags["summary"] = " · ".join(labels) if labels else "KAYITLI"
    return flags


@dataclass
class UdsResponse:
    ok: bool
    service_id: int
    raw: bytes = b""
    data: bytes = b""
    nrc: Optional[int] = None
    nrc_name: str = ""
    message: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "ok": self.ok,
            "service_id": f"0x{self.service_id:02X}",
            "raw_hex": self.raw.hex(" ").upper(),
            "data_hex": self.data.hex(" ").upper(),
            "nrc": f"0x{self.nrc:02X}" if self.nrc is not None else None,
            "nrc_name": self.nrc_name,
            "message": self.message,
        }


@dataclass
class SeedResult:
    ok: bool
    level: int
    seed: bytes = b""
    already_unlocked: bool = False
    nrc: Optional[int] = None
    nrc_name: str = ""
    message: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "ok": self.ok,
            "level": f"0x{self.level:02X}",
            "level_int": self.level,
            "seed_hex": self.seed.hex(" ").upper(),
            "seed_compact": self.seed.hex().upper(),
            "seed_length": len(self.seed),
            "already_unlocked": self.already_unlocked,
            "nrc": f"0x{self.nrc:02X}" if self.nrc is not None else None,
            "nrc_name": self.nrc_name,
            "message": self.message,
        }


@dataclass
class SecurityLockoutGuard:
    """ECU'yu yanlış SecurityAccess denemeleriyle kilitlemeyi engelleyen güvenlik koruyucusu."""

    max_consecutive_failures: int = 2
    cooldown_seconds: float = 15.0
    failed_attempts: int = 0
    locked_until: float = 0.0
    hard_locked: bool = False
    last_reason: str = ""

    def can_send_key(self) -> Tuple[bool, str]:
        now = time.monotonic()
        if self.hard_locked:
            return (
                False,
                "GÜVENLİK KİLİDİ: ECU maksimum deneme sınırına ulaştı (NRC 0x36). "
                "Kontağı kapatıp beklemeden yeni anahtar gönderilmesine izin verilmiyor.",
            )
        if now < self.locked_until:
            wait = int(self.locked_until - now) + 1
            return (
                False,
                f"BEKLEME KORUMASI: ECU güvenlik kilidi riski nedeniyle {wait} saniye boyunca anahtar gönderimi engellendi.",
            )
        if self.failed_attempts >= self.max_consecutive_failures:
            return (
                False,
                f"DENEME KORUMASI: Ardışık {self.failed_attempts} geçersiz anahtar gönderildi. "
                "ECU'yu kilitlememek için gönderim durduruldu; algoritmayı doğrulayıp korumayı elle sıfırlayın.",
            )
        return True, "Güvenli"

    def record_success(self) -> None:
        self.failed_attempts = 0
        self.locked_until = 0.0
        self.hard_locked = False
        self.last_reason = "Kilit açıldı"

    def record_failure(self, nrc: Optional[int]) -> None:
        self.failed_attempts += 1
        if nrc == 0x36:
            self.hard_locked = True
            self.locked_until = time.monotonic() + max(self.cooldown_seconds, 60.0)
            self.last_reason = "NRC 0x36 exceededNumberOfAttempts"
        elif nrc == 0x37:
            self.locked_until = time.monotonic() + max(self.cooldown_seconds, 15.0)
            self.last_reason = "NRC 0x37 requiredTimeDelayNotExpired"
        elif nrc == 0x35:
            self.last_reason = "NRC 0x35 invalidKey"
        else:
            self.last_reason = f"Hata (NRC={hex(nrc) if nrc is not None else 'yok'})"

    def reset(self) -> None:
        self.failed_attempts = 0
        self.locked_until = 0.0
        self.hard_locked = False
        self.last_reason = ""

    def state_dict(self) -> Dict[str, Any]:
        remaining = max(0, int(self.locked_until - time.monotonic()))
        allowed, reason = self.can_send_key()
        return {
            "can_send_key": allowed,
            "reason": reason,
            "failed_attempts": self.failed_attempts,
            "max_consecutive_failures": self.max_consecutive_failures,
            "remaining_cooldown_sec": remaining,
            "hard_locked": self.hard_locked,
            "last_reason": self.last_reason,
        }


class UdsClient:
    """ISO 14229-1 UDS protokol istemcisi."""

    def __init__(self, transport: DiagTransport, address: Optional[IsoTpAddress] = None):
        self.transport = transport
        self.address = address
        self.lockout_guard = SecurityLockoutGuard()
        self.active_session: int = 0x01
        self.unlocked_level: Optional[int] = None
        self._lock = threading.RLock()
        self._tp_stop = threading.Event()
        self._tp_thread: Optional[threading.Thread] = None

    def set_address(self, address: IsoTpAddress) -> None:
        with self._lock:
            self.address = address
            self.active_session = 0x01
            self.unlocked_level = None
            self.transport.set_isotp_address(address)

    def request(self, payload: bytes, timeout: float = 3.0) -> UdsResponse:
        if not payload:
            return UdsResponse(ok=False, service_id=0, message="Boş UDS isteği gönderilemez.")
        sid = payload[0]
        with self._lock:
            raw = self.transport.isotp_exchange(payload, address=self.address, timeout=timeout)
        if not raw:
            return UdsResponse(
                ok=False,
                service_id=sid,
                message=f"ECU 0x{sid:02X} isteğine yanıt vermedi (zaman aşımı / NO DATA).",
            )
        if raw[0] == 0x7F and len(raw) >= 3:
            nrc = raw[2]
            name, desc = decode_nrc(nrc)
            return UdsResponse(
                ok=False,
                service_id=sid,
                raw=raw,
                nrc=nrc,
                nrc_name=name,
                message=f"UDS Negatif Yanıt (0x{nrc:02X} {name}): {desc}",
            )
        expected_pos = (sid + 0x40) & 0xFF
        if raw[0] != expected_pos:
            return UdsResponse(
                ok=False,
                service_id=sid,
                raw=raw,
                message=f"Beklenmeyen UDS yanıt başlığı: 0x{raw[0]:02X} (beklenen 0x{expected_pos:02X}).",
            )
        return UdsResponse(
            ok=True,
            service_id=sid,
            raw=raw,
            data=raw[1:],
            message="Olumlu UDS yanıtı alındı.",
        )

    # ---- 0x10 DiagnosticSessionControl ----
    def diagnostic_session_control(self, session_type: int = 0x03) -> UdsResponse:
        resp = self.request(bytes([0x10, session_type & 0xFF]))
        if resp.ok:
            self.active_session = session_type & 0xFF
            if self.active_session == 0x01:
                self.unlocked_level = None
        return resp

    # ---- 0x3E TesterPresent Keep-Alive ----
    def tester_present(self, suppress_response: bool = False) -> UdsResponse:
        sub = 0x80 if suppress_response else 0x00
        return self.request(bytes([0x3E, sub]), timeout=1.5)

    def start_tester_present(self, interval: float = 2.0) -> None:
        self.stop_tester_present()
        self._tp_stop.clear()

        def _loop() -> None:
            while not self._tp_stop.wait(interval):
                if not self.transport.is_connected():
                    break
                try:
                    self.tester_present(suppress_response=False)
                except Exception:
                    pass

        self._tp_thread = threading.Thread(target=_loop, daemon=True, name="UDS-TesterPresent")
        self._tp_thread.start()

    def stop_tester_present(self) -> None:
        self._tp_stop.set()
        if self._tp_thread is not None and self._tp_thread.is_alive():
            self._tp_thread.join(timeout=0.5)
        self._tp_thread = None

    # ---- 0x22 ReadDataByIdentifier ----
    def read_did(self, did: int) -> Tuple[UdsResponse, Optional[bytes]]:
        hi, lo = (did >> 8) & 0xFF, did & 0xFF
        resp = self.request(bytes([0x22, hi, lo]))
        if not resp.ok:
            return resp, None
        if len(resp.data) >= 2 and resp.data[0] == hi and resp.data[1] == lo:
            return resp, resp.data[2:]
        return resp, resp.data

    def read_identification(self, dids: Optional[List[int]] = None) -> Dict[str, Any]:
        """Standart F180–F19E ECU kimlik DID'lerini okur."""
        target_dids = dids or [0xF190, 0xF187, 0xF188, 0xF189, 0xF18A, 0xF18C, 0xF191, 0xF194, 0xF195, 0xF197]
        result: Dict[str, Any] = {}
        for did in target_dids:
            resp, value = self.read_did(did)
            if resp.ok and value:
                ascii_text = "".join(chr(b) if 32 <= b <= 126 else "" for b in value).strip()
                label = STANDARD_IDENT_DIDS.get(did, f"DID_0x{did:04X}")
                result[f"0x{did:04X}"] = {
                    "did": f"0x{did:04X}",
                    "label": label,
                    "ascii": ascii_text,
                    "hex": value.hex(" ").upper(),
                }
        return result

    # ---- 0x19 ReadDTCInformation ----
    def read_dtcs(self, status_mask: int = 0xFF) -> Tuple[UdsResponse, List[Dict[str, Any]]]:
        """0x19 0x02 <mask> ile ABS/ECU arıza kodlarını durum baytlarıyla birlikte okur."""
        resp = self.request(bytes([0x19, 0x02, status_mask & 0xFF]), timeout=5.0)
        if not resp.ok:
            return resp, []
        # data: [subFunction=0x02, availabilityMask, (dtcHi, dtcMid, dtcLo, status)*]
        if len(resp.data) < 2:
            return resp, []
        payload = resp.data[2:]
        dtcs: List[Dict[str, Any]] = []
        for idx in range(0, len(payload) - 3, 4):
            chunk = payload[idx : idx + 4]
            code, ftb = decode_uds_dtc_bytes(chunk[:3])
            status = decode_dtc_status(chunk[3])
            dtcs.append(
                {
                    "code": code,
                    "ftb": ftb,
                    "full_code": f"{code}-{ftb}",
                    "raw_hex": chunk[:3].hex().upper(),
                    "status": status,
                }
            )
        return resp, dtcs

    # ---- 0x14 ClearDiagnosticInformation (Doğrulamalı) ----
    def clear_dtcs(self, group: int = 0xFFFFFF, verify: bool = True) -> Dict[str, Any]:
        g_bytes = bytes([(group >> 16) & 0xFF, (group >> 8) & 0xFF, group & 0xFF])
        resp = self.request(bytes([0x14]) + g_bytes, timeout=6.0)
        if not resp.ok:
            return {
                "ok": False,
                "message": resp.message,
                "nrc": resp.nrc,
                "remaining_dtcs": [],
            }
        if not verify:
            return {"ok": True, "message": "0x14 silme komutu ECU tarafından onaylandı.", "remaining_dtcs": []}
        time.sleep(0.5)
        v_resp, remaining = self.read_dtcs(0xFF)
        if not v_resp.ok:
            return {
                "ok": False,
                "message": "0x14 onaylandı ancak silme sonrası doğrulama okuması başarısız: " + v_resp.message,
                "remaining_dtcs": [],
            }
        if not remaining:
            return {
                "ok": True,
                "message": "ABS/ECU arıza hafızası silindi ve yeniden okunarak sıfırlandığı doğrulandı.",
                "remaining_dtcs": [],
            }
        return {
            "ok": False,
            "message": f"Silme sonrası {len(remaining)} aktif/kalıcı kod hâlâ mevcut.",
            "remaining_dtcs": remaining,
        }

    # ---- 0x27 SecurityAccess (ABS Seed-Key) ----
    def security_request_seed(self, level: int = 0x01) -> SeedResult:
        """0x27 <tek_seviye> ile ECU'dan Seed alır. Anahtar göndermez; lockout riski oluşturmaz."""
        level = level & 0xFF
        if level % 2 == 0:
            return SeedResult(
                ok=False,
                level=level,
                message=f"Seed isteme seviyesi tek sayı olmalıdır (ör. 0x01, 0x03, 0x05, 0x11). Verilen: 0x{level:02X}",
            )
        resp = self.request(bytes([0x27, level]), timeout=4.0)
        if not resp.ok:
            if resp.nrc in (0x36, 0x37):
                self.lockout_guard.record_failure(resp.nrc)
            return SeedResult(
                ok=False,
                level=level,
                nrc=resp.nrc,
                nrc_name=resp.nrc_name,
                message=resp.message,
            )
        if not resp.data or resp.data[0] != level:
            return SeedResult(
                ok=False,
                level=level,
                message=f"Beklenmeyen SecurityAccess seed yanıtı: {resp.raw.hex(' ').upper()}",
            )
        seed = resp.data[1:]
        already_unlocked = bool(seed) and all(b == 0 for b in seed)
        if already_unlocked:
            self.unlocked_level = level
            self.lockout_guard.record_success()
            msg = f"Seviye 0x{level:02X} zaten açık (sıfır seed döndü)."
        else:
            msg = f"Seviye 0x{level:02X} için {len(seed)} baytlık gerçek Seed alındı: {seed.hex(' ').upper()}"
        return SeedResult(
            ok=True,
            level=level,
            seed=seed,
            already_unlocked=already_unlocked,
            message=msg,
        )

    def security_send_key(self, level: int, key: bytes) -> UdsResponse:
        """0x27 <level+1> <key> gönderir — Lockout Guard koruması altındadır."""
        can_send, guard_msg = self.lockout_guard.can_send_key()
        if not can_send:
            return UdsResponse(ok=False, service_id=0x27, message=guard_msg)
        if not key:
            return UdsResponse(ok=False, service_id=0x27, message="Boş key gönderilemez.")
        key_sub = (level + 1) if (level % 2 == 1) else level
        resp = self.request(bytes([0x27, key_sub & 0xFF]) + key, timeout=4.0)
        if resp.ok:
            self.unlocked_level = (key_sub - 1) & 0xFF
            self.lockout_guard.record_success()
            resp.message = f"BAŞARILI! Seviye 0x{self.unlocked_level:02X} güvenlik kilidi açıldı (67 {key_sub:02X})."
        else:
            self.lockout_guard.record_failure(resp.nrc)
        return resp

    # ---- 0x2F IOControl & 0x31 RoutineControl (ABS Pompa/Valf Testi & Hava Alma) ----
    def io_control(
        self,
        did: int,
        control_param: int,
        control_state: bytes = b"",
    ) -> UdsResponse:
        payload = bytes([0x2F, (did >> 8) & 0xFF, did & 0xFF, control_param & 0xFF]) + control_state
        return self.request(payload, timeout=5.0)

    def routine_control(
        self,
        subfunction: int,
        routine_id: int,
        option_record: bytes = b"",
    ) -> UdsResponse:
        payload = (
            bytes([0x31, subfunction & 0xFF, (routine_id >> 8) & 0xFF, routine_id & 0xFF])
            + option_record
        )
        return self.request(payload, timeout=6.0)

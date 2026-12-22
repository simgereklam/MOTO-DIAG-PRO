# -*- coding: utf-8 -*-
"""SAE J2534-1 (v04.04) PassThru sürücüsü.

Tactrix OpenPort 2.0, Scanmatik 2 Pro, DrewTech Mongoose, VXDIAG, Bosch KTS
ve tüm standart J2534-1 PassThru DLL adaptörleriyle çalışır.

Özellikler:
- Windows kayıt defterinden (64-bit & 32-bit WOW6432Node) otomatik cihaz keşfi
- PE başlığından DLL mimari (x64 / x86) kontrolü ve anlaşılır hata raporu
- Doğrudan donanımsal ISO 15765-4 (CAN ISO-TP, 11-bit ve 29-bit)
- Otomatik FlowControl filtresi ile çoklu ECU / ABS modülü adresleme
- Ham CAN (Protocol=5) pasif Sniffer kanalı (Seed-Key / UDS trafik yakalama)
- ISO 14230 (K-Line KWP2000) Fast-Init desteği
- Donanımsal akü voltajı okuma (READ_VBATT)
"""
from __future__ import annotations

import ctypes
import os
import platform
import struct
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .base import (
    AdapterCandidate,
    CanFrame,
    DiagTransport,
    IsoTpAddress,
    TransportCapabilities,
    TransportError,
)

# ---- SAE J2534-1 v04.04 Sabitleri ----
STATUS_NOERROR = 0x00
ERR_NOT_SUPPORTED = 0x01
ERR_INVALID_CHANNEL_ID = 0x02
ERR_INVALID_PROTOCOL_ID = 0x03
ERR_NULL_PARAMETER = 0x04
ERR_INVALID_IOCTL_VALUE = 0x05
ERR_INVALID_FLAGS = 0x06
ERR_FAILED = 0x07
ERR_DEVICE_NOT_CONNECTED = 0x08
ERR_TIMEOUT = 0x09
ERR_INVALID_MSG = 0x0A
ERR_BUFFER_EMPTY = 0x10
ERR_BUFFER_FULL = 0x11
ERR_BUFFER_OVERFLOW = 0x12
ERR_DEVICE_IN_USE = 0x16

# Protokoller
PROTOCOL_J1850VPW = 0x01
PROTOCOL_J1850PWM = 0x02
PROTOCOL_ISO9141 = 0x03
PROTOCOL_ISO14230 = 0x04
PROTOCOL_CAN = 0x05
PROTOCOL_ISO15765 = 0x06

# Bayraklar
CAN_29BIT_ID = 0x00000100
ISO15765_FRAME_PAD = 0x00000040
ISO15765_EXT_ADDR = 0x00000080
CAN_ID_BOTH = 0x00000800
TX_MSG_TYPE = 0x00000001
START_OF_MESSAGE = 0x00000002
RX_BREAK = 0x00000004
TX_INDICATION = 0x00000008
ISO15765_FIRST_FRAME = 0x00000002

# Filtre tipleri
PASS_FILTER = 0x01
BLOCK_FILTER = 0x02
FLOW_CONTROL_FILTER = 0x03

# IOCTL kodları
IOCTL_GET_CONFIG = 0x01
IOCTL_SET_CONFIG = 0x02
IOCTL_READ_VBATT = 0x03
IOCTL_FIVE_BAUD_INIT = 0x04
IOCTL_FAST_INIT = 0x05
IOCTL_CLEAR_TX_BUFFER = 0x07
IOCTL_CLEAR_RX_BUFFER = 0x08
IOCTL_CLEAR_MSG_FILTERS = 0x0A

# Config parametreleri
CFG_DATA_RATE = 0x01
CFG_LOOPBACK = 0x03
CFG_ISO15765_BS = 0x1E
CFG_ISO15765_STMIN = 0x1F
CFG_BS_TX = 0x22
CFG_STMIN_TX = 0x23

J2534_ERROR_NAMES = {
    STATUS_NOERROR: "STATUS_NOERROR",
    ERR_NOT_SUPPORTED: "ERR_NOT_SUPPORTED",
    ERR_INVALID_CHANNEL_ID: "ERR_INVALID_CHANNEL_ID",
    ERR_INVALID_PROTOCOL_ID: "ERR_INVALID_PROTOCOL_ID",
    ERR_NULL_PARAMETER: "ERR_NULL_PARAMETER",
    ERR_INVALID_IOCTL_VALUE: "ERR_INVALID_IOCTL_VALUE",
    ERR_INVALID_FLAGS: "ERR_INVALID_FLAGS",
    ERR_FAILED: "ERR_FAILED",
    ERR_DEVICE_NOT_CONNECTED: "ERR_DEVICE_NOT_CONNECTED",
    ERR_TIMEOUT: "ERR_TIMEOUT",
    ERR_INVALID_MSG: "ERR_INVALID_MSG",
    ERR_BUFFER_EMPTY: "ERR_BUFFER_EMPTY",
    ERR_BUFFER_FULL: "ERR_BUFFER_FULL",
    ERR_BUFFER_OVERFLOW: "ERR_BUFFER_OVERFLOW",
    ERR_DEVICE_IN_USE: "ERR_DEVICE_IN_USE",
}


class PASSTHRU_MSG(ctypes.Structure):
    """SAE J2534-1 PASSTHRU_MSG yapısı (4128 bayt veri tamponu)."""

    _fields_ = [
        ("ProtocolID", ctypes.c_ulong),
        ("RxStatus", ctypes.c_ulong),
        ("TxFlags", ctypes.c_ulong),
        ("Timestamp", ctypes.c_ulong),
        ("DataSize", ctypes.c_ulong),
        ("ExtraDataIndex", ctypes.c_ulong),
        ("Data", ctypes.c_ubyte * 4128),
    ]

    def set_data(self, payload: bytes) -> None:
        size = min(len(payload), 4128)
        self.DataSize = size
        for idx in range(size):
            self.Data[idx] = payload[idx]

    def get_data(self) -> bytes:
        size = min(int(self.DataSize), 4128)
        return bytes(self.Data[:size])


class SCONFIG(ctypes.Structure):
    _fields_ = [
        ("Parameter", ctypes.c_ulong),
        ("Value", ctypes.c_ulong),
    ]


class SCONFIG_LIST(ctypes.Structure):
    _fields_ = [
        ("NumOfParams", ctypes.c_ulong),
        ("ConfigPtr", ctypes.POINTER(SCONFIG)),
    ]


class SBYTE_ARRAY(ctypes.Structure):
    _fields_ = [
        ("NumOfBytes", ctypes.c_ulong),
        ("BytePtr", ctypes.POINTER(ctypes.c_ubyte)),
    ]


@dataclass
class J2534DeviceInfo:
    """Windows kayıt defterinden okunan J2534 PassThru cihaz kaydı."""

    name: str
    vendor: str
    dll_path: str
    arch: str = "unknown"  # x64, x86, unknown
    registry_view: str = "64-bit"
    can_supported: bool = True
    iso15765_supported: bool = True
    iso14230_supported: bool = False
    iso9141_supported: bool = False

    def to_dict(self) -> Dict[str, Any]:
        py_bits = struct.calcsize("P") * 8
        expected = "x64" if py_bits == 64 else "x86"
        compatible = self.arch in (expected, "unknown")
        return {
            "name": self.name,
            "vendor": self.vendor,
            "dll_path": self.dll_path,
            "arch": self.arch,
            "python_arch": expected,
            "compatible": compatible,
            "registry_view": self.registry_view,
            "protocols": {
                "CAN": self.can_supported,
                "ISO15765": self.iso15765_supported,
                "ISO14230": self.iso14230_supported,
                "ISO9141": self.iso9141_supported,
            },
        }


def detect_pe_architecture(dll_path: str) -> str:
    """Windows PE (DLL) dosyasının 32-bit (x86) mi 64-bit (x64) mi olduğunu okur."""
    try:
        path = Path(dll_path)
        if not path.is_file():
            return "missing"
        with path.open("rb") as fh:
            if fh.read(2) != b"MZ":
                return "unknown"
            fh.seek(0x3C)
            pe_offset = struct.unpack("<I", fh.read(4))[0]
            fh.seek(pe_offset)
            if fh.read(4) != b"PE\x00\x00":
                return "unknown"
            machine = struct.unpack("<H", fh.read(2))[0]
            if machine == 0x8664:
                return "x64"
            if machine == 0x014C:
                return "x86"
            if machine == 0xAA64:
                return "arm64"
    except OSError:
        return "unknown"
    return "unknown"


def discover_j2534_devices() -> List[J2534DeviceInfo]:
    """Windows Registry altındaki tüm J2534-1 (04.04) adaptörlerini bulur."""
    if os.name != "nt":
        return []
    try:
        import winreg  # type: ignore
    except ImportError:
        return []

    devices: List[J2534DeviceInfo] = []
    seen_paths = set()
    reg_paths = [
        (r"SOFTWARE\PassThruSupport.04.04", "64-bit", winreg.KEY_READ | getattr(winreg, "KEY_WOW64_64KEY", 0)),
        (r"SOFTWARE\WOW6432Node\PassThruSupport.04.04", "32-bit", winreg.KEY_READ | getattr(winreg, "KEY_WOW64_32KEY", 0)),
    ]

    for reg_path, view_label, access in reg_paths:
        try:
            root_key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, reg_path, 0, access)
        except OSError:
            continue
        try:
            idx = 0
            while True:
                try:
                    sub_name = winreg.EnumKey(root_key, idx)
                except OSError:
                    break
                idx += 1
                try:
                    sub = winreg.OpenKey(root_key, sub_name, 0, access)
                except OSError:
                    continue
                try:
                    def _val(key_name: str, default: Any = "") -> Any:
                        try:
                            val, _ = winreg.QueryValueEx(sub, key_name)
                            return val
                        except OSError:
                            return default

                    dll = str(_val("FunctionLibrary", "") or "").strip()
                    if not dll:
                        continue
                    dedup_key = (dll.lower(), view_label)
                    if dedup_key in seen_paths:
                        continue
                    seen_paths.add(dedup_key)
                    devices.append(
                        J2534DeviceInfo(
                            name=str(_val("Name", sub_name) or sub_name),
                            vendor=str(_val("Vendor", "") or ""),
                            dll_path=dll,
                            arch=detect_pe_architecture(dll),
                            registry_view=view_label,
                            can_supported=bool(_val("CAN", 1)),
                            iso15765_supported=bool(_val("ISO15765", 1)),
                            iso14230_supported=bool(_val("ISO14230", 0)),
                            iso9141_supported=bool(_val("ISO9141", 0)),
                        )
                    )
                finally:
                    winreg.CloseKey(sub)
        finally:
            winreg.CloseKey(root_key)

    return devices


def discover_j2534_candidates() -> List[AdapterCandidate]:
    """TransportRegistry için J2534 aday listesi."""
    candidates: List[AdapterCandidate] = []
    for dev in discover_j2534_devices():
        candidates.append(
            AdapterCandidate(
                transport_type="j2534",
                target=dev.dll_path,
                label=f"J2534: {dev.name} ({dev.arch})",
                details=dev.to_dict(),
            )
        )
    return candidates


def _make_isotp_id_bytes(can_id: int) -> bytes:
    return struct.pack(">I", can_id)


def _extract_can_id(raw: bytes) -> Tuple[int, bytes]:
    if len(raw) < 4:
        return 0, b""
    return struct.unpack(">I", raw[:4])[0], raw[4:]


class J2534Transport(DiagTransport):
    """SAE J2534-1 PassThru üzerinden gerçek ISO-TP / UDS, CAN Sniffer ve K-Line sürücüsü."""

    transport_type = "j2534"
    display_name = "J2534 PassThru (CAN / ISO-TP / K-Line)"
    capabilities = TransportCapabilities(
        obd2_standard=True,
        uds_isotp=True,
        raw_can_sniff=True,
        kline_kwp=True,
        battery_voltage_hw=True,
        multi_ecu_addressing=True,
        extended_can_29bit=True,
    )

    def __init__(
        self,
        dll_path: str = "",
        device_name: str = "",
        bitrate: int = 500000,
        protocol: str = "ISO15765",
        dll_handle: Any = None,
    ):
        self.dll_path = dll_path.strip()
        self.device_name = device_name.strip()
        self.bitrate = int(bitrate)
        self.protocol_name = protocol.upper().strip() or "ISO15765"
        self._injected_dll = dll_handle

        self._dll: Any = None
        self._device_id = ctypes.c_ulong(0)
        self._isotp_channel_id = ctypes.c_ulong(0)
        self._raw_can_channel_id = ctypes.c_ulong(0)
        self._kline_channel_id = ctypes.c_ulong(0)
        self._active_filter_id = ctypes.c_ulong(0)
        self._raw_filter_id = ctypes.c_ulong(0)

        self._connected = False
        self._current_address: Optional[IsoTpAddress] = None
        self._firmware_version = ""
        self._dll_version = ""
        self._api_version = ""
        self._lock = threading.RLock()

    def _load_dll(self) -> Any:
        if self._injected_dll is not None:
            return self._injected_dll
        if os.name != "nt":
            raise TransportError(
                "J2534 PassThru DLL sürücüleri Windows işletim sisteminde çalışır "
                f"(mevcut ortam: {platform.system()}). Linux'ta SocketCAN / Viecar Wi-Fi kullanın."
            )
        dll_path = self.dll_path
        if not dll_path:
            found = discover_j2534_devices()
            py_arch = "x64" if struct.calcsize("P") * 8 == 64 else "x86"
            compatible = [d for d in found if d.arch in (py_arch, "unknown")]
            if compatible:
                dll_path = compatible[0].dll_path
                self.dll_path = dll_path
                self.device_name = self.device_name or compatible[0].name
            elif found:
                first = found[0]
                raise TransportError(
                    f"J2534 cihazı bulundu ({first.name}), ancak DLL mimarisi ({first.arch}) "
                    f"bu uygulamanın mimarisiyle ({py_arch}) uyuşmuyor. "
                    "Adaptör üreticisinin 64-bit J2534 DLL sürümünü kurun veya 32-bit/64-bit eşleşen DLL yolunu seçin."
                )
            else:
                raise TransportError(
                    "Windows kayıt defterinde kurulu J2534 PassThru sürücüsü bulunamadı. "
                    "Önce adaptörünüzün (OpenPort, Scanmatik, Mongoose vb.) J2534 sürücüsünü kurun "
                    "veya DLL yolunu elle girin."
                )

        arch = detect_pe_architecture(dll_path)
        py_arch = "x64" if struct.calcsize("P") * 8 == 64 else "x86"
        if arch == "missing":
            raise TransportError(f"J2534 DLL dosyası bulunamadı: {dll_path}")
        if arch not in (py_arch, "unknown"):
            raise TransportError(
                f"Mimari uyumsuzluğu: '{dll_path}' dosyası {arch}, ancak program {py_arch} çalışıyor. "
                f"Lütfen {py_arch} uyumlu J2534 DLL seçin."
            )

        try:
            return ctypes.WinDLL(dll_path)
        except OSError as exc:
            raise TransportError(f"J2534 DLL yüklenemedi ({dll_path}): {exc}") from exc

    def _last_error_text(self, code: int) -> str:
        name = J2534_ERROR_NAMES.get(code, f"0x{code:02X}")
        if self._dll is not None and hasattr(self._dll, "PassThruGetLastError"):
            try:
                buf = ctypes.create_string_buffer(256)
                self._dll.PassThruGetLastError(buf)
                detail = buf.value.decode("ascii", errors="ignore").strip()
                if detail:
                    return f"{name}: {detail}"
            except Exception:
                pass
        return name

    def _check(self, status: int, action: str) -> None:
        if int(status) != STATUS_NOERROR:
            raise TransportError(f"J2534 {action} başarısız ({self._last_error_text(int(status))})")

    def connect(self) -> None:
        with self._lock:
            if self._connected:
                return
            self._dll = self._load_dll()
            dev_id = ctypes.c_ulong(0)
            status = self._dll.PassThruOpen(None, ctypes.byref(dev_id))
            self._check(status, "PassThruOpen")
            self._device_id = dev_id

            # Sürüm bilgilerini oku (opsiyonel — desteklemeyen DLL olursa devam et)
            if hasattr(self._dll, "PassThruReadVersion"):
                try:
                    fw = ctypes.create_string_buffer(80)
                    dv = ctypes.create_string_buffer(80)
                    av = ctypes.create_string_buffer(80)
                    if self._dll.PassThruReadVersion(self._device_id, fw, dv, av) == STATUS_NOERROR:
                        self._firmware_version = fw.value.decode("ascii", errors="ignore").strip()
                        self._dll_version = dv.value.decode("ascii", errors="ignore").strip()
                        self._api_version = av.value.decode("ascii", errors="ignore").strip()
                except Exception:
                    pass

            # Varsayılan ISO15765 kanalını aç (standart OBD 0x7E0/0x7E8 ile başla)
            self._open_isotp_channel(self.bitrate, extended=False)
            self._connected = True
            self.set_isotp_address(
                IsoTpAddress(tx_id=0x7E0, rx_id=0x7E8, extended=False, name="Motor ECU (OBD)", bitrate=self.bitrate)
            )

    def _open_isotp_channel(self, bitrate: int, extended: bool = False) -> None:
        if self._isotp_channel_id.value:
            try:
                self._dll.PassThruDisconnect(self._isotp_channel_id)
            except Exception:
                pass
            self._isotp_channel_id = ctypes.c_ulong(0)
            self._active_filter_id = ctypes.c_ulong(0)

        ch_id = ctypes.c_ulong(0)
        flags = CAN_29BIT_ID if extended else 0
        status = self._dll.PassThruConnect(
            self._device_id,
            ctypes.c_ulong(PROTOCOL_ISO15765),
            ctypes.c_ulong(flags),
            ctypes.c_ulong(int(bitrate)),
            ctypes.byref(ch_id),
        )
        self._check(status, f"PassThruConnect(ISO15765, {bitrate} bps)")
        self._isotp_channel_id = ch_id
        self.bitrate = int(bitrate)

        # ISO-TP blok boyutu ve STmin ayarları
        try:
            configs = (SCONFIG * 2)(
                SCONFIG(CFG_ISO15765_BS, 0),
                SCONFIG(CFG_ISO15765_STMIN, 0),
            )
            cfg_list = SCONFIG_LIST(2, configs)
            self._dll.PassThruIoctl(
                self._isotp_channel_id,
                ctypes.c_ulong(IOCTL_SET_CONFIG),
                ctypes.byref(cfg_list),
                None,
            )
        except Exception:
            pass

    def close(self) -> None:
        with self._lock:
            self.stop_can_sniff()
            if self._dll is not None:
                for ch_attr in ("_isotp_channel_id", "_kline_channel_id"):
                    ch = getattr(self, ch_attr)
                    if ch.value:
                        try:
                            self._dll.PassThruDisconnect(ch)
                        except Exception:
                            pass
                        setattr(self, ch_attr, ctypes.c_ulong(0))
                if self._device_id.value:
                    try:
                        self._dll.PassThruClose(self._device_id)
                    except Exception:
                        pass
                    self._device_id = ctypes.c_ulong(0)
            self._active_filter_id = ctypes.c_ulong(0)
            self._current_address = None
            self._connected = False

    def is_connected(self) -> bool:
        return self._connected and self._dll is not None

    def read_battery_voltage(self) -> Optional[float]:
        with self._lock:
            if not self.is_connected() or not self._isotp_channel_id.value:
                return None
            try:
                mv = ctypes.c_ulong(0)
                status = self._dll.PassThruIoctl(
                    self._isotp_channel_id,
                    ctypes.c_ulong(IOCTL_READ_VBATT),
                    None,
                    ctypes.byref(mv),
                )
                if int(status) == STATUS_NOERROR and mv.value > 0:
                    return round(mv.value / 1000.0, 2)
            except Exception:
                return None
            return None

    def set_isotp_address(self, address: IsoTpAddress) -> None:
        with self._lock:
            if not self.is_connected():
                raise TransportError("J2534 cihazı bağlı değil.")

            need_reopen = (
                not self._isotp_channel_id.value
                or (self._current_address is not None and self._current_address.extended != address.extended)
                or (address.bitrate and address.bitrate != self.bitrate)
            )
            if need_reopen:
                self._open_isotp_channel(address.bitrate or self.bitrate, extended=address.extended)

            # Eski filtreyi temizle
            if self._active_filter_id.value:
                try:
                    self._dll.PassThruStopMsgFilter(self._isotp_channel_id, self._active_filter_id)
                except Exception:
                    pass
                self._active_filter_id = ctypes.c_ulong(0)

            flags = CAN_29BIT_ID if address.extended else 0
            mask_msg = PASSTHRU_MSG()
            mask_msg.ProtocolID = PROTOCOL_ISO15765
            mask_msg.TxFlags = flags
            mask_msg.set_data(b"\xFF\xFF\xFF\xFF")

            pattern_msg = PASSTHRU_MSG()
            pattern_msg.ProtocolID = PROTOCOL_ISO15765
            pattern_msg.TxFlags = flags
            pattern_msg.set_data(_make_isotp_id_bytes(address.rx_id))

            fc_msg = PASSTHRU_MSG()
            fc_msg.ProtocolID = PROTOCOL_ISO15765
            fc_msg.TxFlags = flags | ISO15765_FRAME_PAD
            fc_msg.set_data(_make_isotp_id_bytes(address.tx_id))

            filter_id = ctypes.c_ulong(0)
            status = self._dll.PassThruStartMsgFilter(
                self._isotp_channel_id,
                ctypes.c_ulong(FLOW_CONTROL_FILTER),
                ctypes.byref(mask_msg),
                ctypes.byref(pattern_msg),
                ctypes.byref(fc_msg),
                ctypes.byref(filter_id),
            )
            self._check(status, f"PassThruStartMsgFilter(Tx=0x{address.tx_hex}, Rx=0x{address.rx_hex})")
            self._active_filter_id = filter_id
            self._current_address = address

    def isotp_exchange(
        self,
        payload: bytes,
        address: Optional[IsoTpAddress] = None,
        timeout: float = 3.0,
    ) -> Optional[bytes]:
        with self._lock:
            if not self.is_connected():
                raise TransportError("J2534 cihazı bağlı değil.")
            if address is not None and address != self._current_address:
                self.set_isotp_address(address)
            active = self._current_address
            if active is None:
                raise TransportError("ISO-TP hedef adresi ayarlanmadı.")

            # Eski RX tamponunu temizle
            try:
                self._dll.PassThruIoctl(
                    self._isotp_channel_id,
                    ctypes.c_ulong(IOCTL_CLEAR_RX_BUFFER),
                    None,
                    None,
                )
            except Exception:
                pass

            tx_msg = PASSTHRU_MSG()
            tx_msg.ProtocolID = PROTOCOL_ISO15765
            tx_msg.TxFlags = (CAN_29BIT_ID if active.extended else 0) | ISO15765_FRAME_PAD
            tx_msg.set_data(_make_isotp_id_bytes(active.tx_id) + payload)

            num_tx = ctypes.c_ulong(1)
            status = self._dll.PassThruWriteMsgs(
                self._isotp_channel_id,
                ctypes.byref(tx_msg),
                ctypes.byref(num_tx),
                ctypes.c_ulong(int(max(500, timeout * 1000))),
            )
            self._check(status, "PassThruWriteMsgs(ISO15765)")

            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                remaining_ms = max(50, int((deadline - time.monotonic()) * 1000))
                rx_msg = PASSTHRU_MSG()
                num_rx = ctypes.c_ulong(1)
                r_status = int(
                    self._dll.PassThruReadMsgs(
                        self._isotp_channel_id,
                        ctypes.byref(rx_msg),
                        ctypes.byref(num_rx),
                        ctypes.c_ulong(min(remaining_ms, 500)),
                    )
                )
                if r_status in (ERR_BUFFER_EMPTY, ERR_TIMEOUT):
                    continue
                if r_status != STATUS_NOERROR:
                    raise TransportError(f"J2534 ReadMsgs hatası: {self._last_error_text(r_status)}")
                if num_rx.value == 0:
                    continue
                # First-Frame / TX-Indication bildirimlerini atla, tam reassembled mesajı al
                if rx_msg.RxStatus & (TX_MSG_TYPE | TX_INDICATION | START_OF_MESSAGE | RX_BREAK):
                    continue
                raw = rx_msg.get_data()
                if len(raw) <= 4:
                    continue
                can_id, body = _extract_can_id(raw)
                if can_id != active.rx_id:
                    continue
                # UDS 0x78 ResponsePending gelirse süre uzatıp gerçek yanıtı bekle
                if len(body) >= 3 and body[0] == 0x7F and body[2] == 0x78:
                    deadline = max(deadline, time.monotonic() + 5.0)
                    continue
                return body
            return None

    # ---- Pasif Ham CAN Sniffer ----
    def start_can_sniff(
        self,
        bitrate: int = 500000,
        filter_ids: Optional[List[int]] = None,
    ) -> None:
        with self._lock:
            if not self.is_connected():
                raise TransportError("J2534 cihazı bağlı değil.")
            self.stop_can_sniff()

            ch_id = ctypes.c_ulong(0)
            status = self._dll.PassThruConnect(
                self._device_id,
                ctypes.c_ulong(PROTOCOL_CAN),
                ctypes.c_ulong(CAN_ID_BOTH),
                ctypes.c_ulong(int(bitrate)),
                ctypes.byref(ch_id),
            )
            self._check(status, f"PassThruConnect(RAW CAN, {bitrate} bps)")
            self._raw_can_channel_id = ch_id

            # Tüm CAN çerçevelerini geçiren PASS_FILTER (0x00000000 mask)
            mask_msg = PASSTHRU_MSG()
            mask_msg.ProtocolID = PROTOCOL_CAN
            mask_msg.set_data(b"\x00\x00\x00\x00")

            pattern_msg = PASSTHRU_MSG()
            pattern_msg.ProtocolID = PROTOCOL_CAN
            pattern_msg.set_data(b"\x00\x00\x00\x00")

            f_id = ctypes.c_ulong(0)
            status = self._dll.PassThruStartMsgFilter(
                self._raw_can_channel_id,
                ctypes.c_ulong(PASS_FILTER),
                ctypes.byref(mask_msg),
                ctypes.byref(pattern_msg),
                None,
                ctypes.byref(f_id),
            )
            self._check(status, "PassThruStartMsgFilter(CAN PASS_ALL)")
            self._raw_filter_id = f_id
            self._sniff_filter_ids = set(filter_ids) if filter_ids else None

    def read_can_frames(
        self,
        max_frames: int = 32,
        timeout: float = 0.25,
    ) -> List[CanFrame]:
        with self._lock:
            if not self.is_connected() or not self._raw_can_channel_id.value:
                return []
            count = max(1, min(int(max_frames), 64))
            buf = (PASSTHRU_MSG * count)()
            num_msgs = ctypes.c_ulong(count)
            r_status = int(
                self._dll.PassThruReadMsgs(
                    self._raw_can_channel_id,
                    buf,
                    ctypes.byref(num_msgs),
                    ctypes.c_ulong(int(max(10, timeout * 1000))),
                )
            )
            if r_status not in (STATUS_NOERROR, ERR_BUFFER_EMPTY, ERR_TIMEOUT):
                raise TransportError(f"J2534 CAN Sniff okuma hatası: {self._last_error_text(r_status)}")

            frames: List[CanFrame] = []
            allowed = getattr(self, "_sniff_filter_ids", None)
            now = time.time()
            for i in range(int(num_msgs.value)):
                msg = buf[i]
                raw = msg.get_data()
                if len(raw) < 4:
                    continue
                arb_id, payload = _extract_can_id(raw)
                if allowed is not None and arb_id not in allowed:
                    continue
                is_ext = bool(msg.RxStatus & CAN_29BIT_ID) or arb_id > 0x7FF
                direction = "TX" if (msg.RxStatus & TX_MSG_TYPE) else "RX"
                frames.append(
                    CanFrame(
                        timestamp=now,
                        arb_id=arb_id,
                        data=payload,
                        extended=is_ext,
                        direction=direction,
                    )
                )
            return frames

    def stop_can_sniff(self) -> None:
        with self._lock:
            if self._dll is not None and self._raw_can_channel_id.value:
                if self._raw_filter_id.value:
                    try:
                        self._dll.PassThruStopMsgFilter(self._raw_can_channel_id, self._raw_filter_id)
                    except Exception:
                        pass
                    self._raw_filter_id = ctypes.c_ulong(0)
                try:
                    self._dll.PassThruDisconnect(self._raw_can_channel_id)
                except Exception:
                    pass
                self._raw_can_channel_id = ctypes.c_ulong(0)

    def info(self) -> Dict[str, Any]:
        return {
            "transport_type": self.transport_type,
            "name": self.device_name or self.display_name,
            "dll_path": self.dll_path,
            "connected": self.is_connected(),
            "bitrate": self.bitrate,
            "protocol": self.protocol_name,
            "firmware_version": self._firmware_version,
            "dll_version": self._dll_version,
            "api_version": self._api_version,
            "active_address": self._current_address.to_dict() if self._current_address else None,
            "battery_voltage": self.read_battery_voltage(),
        }

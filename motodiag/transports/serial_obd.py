# -*- coding: utf-8 -*-
"""USB/COM ELM327, Bluetooth Seri (SPP) ve python-can (PCAN/SocketCAN/Kvaser/SLCAN) bağlantıları.

Genişletilebilir bağlantı mimarisi sayesinde kullanıcı J2534 ve Viecar Wi-Fi
yanında USB ELM327, Bluetooth seri port veya python-can destekli herhangi bir
CAN arayüzünü de anında kullanabilir.
"""
from __future__ import annotations

import re
import threading
import time
from typing import Any, Dict, List, Optional

from .base import (
    AdapterCandidate,
    CanFrame,
    DiagTransport,
    IsoTpAddress,
    TransportCapabilities,
    TransportError,
)
from .viecar_wifi import reassemble_elm_isotp

try:
    import serial
    import serial.tools.list_ports

    PYSERIAL_OK = True
except ImportError:
    PYSERIAL_OK = False

try:
    import can

    PYTHON_CAN_OK = True
except ImportError:
    PYTHON_CAN_OK = False


def discover_serial_candidates() -> List[AdapterCandidate]:
    if not PYSERIAL_OK:
        return []
    found: List[AdapterCandidate] = []
    try:
        for p in serial.tools.list_ports.comports():
            device = str(getattr(p, "device", "") or "").strip()
            if not device:
                continue
            desc = str(getattr(p, "description", "") or "USB/Seri adaptör")
            found.append(
                AdapterCandidate(
                    transport_type="elm_serial",
                    target=device,
                    label=f"USB/Bluetooth ELM327: {device} ({desc})",
                    details={"port": device, "description": desc},
                )
            )
    except Exception:
        pass
    return found


class ElmSerialTransport(DiagTransport):
    """USB/COM veya Bluetooth SPP üzerinden ELM327 / STN1110 / OBDLink adaptörü."""

    transport_type = "elm_serial"
    display_name = "USB / Bluetooth ELM327 (Seri Port)"
    capabilities = TransportCapabilities(
        obd2_standard=True,
        uds_isotp=True,
        raw_can_sniff=True,
        kline_kwp=True,
        battery_voltage_hw=True,
        multi_ecu_addressing=True,
        extended_can_29bit=True,
    )

    def __init__(self, port: str = "", baudrate: int = 38400, timeout: float = 3.0):
        self.port = port.strip()
        self.baudrate = int(baudrate)
        self.timeout = float(timeout)
        self._ser: Any = None
        self._lock = threading.RLock()
        self._connected = False
        self._current_address: Optional[IsoTpAddress] = None
        self.adapter_identity = ""
        self.protocol = ""

    def connect(self) -> None:
        with self._lock:
            if not PYSERIAL_OK:
                raise TransportError("USB/Seri bağlantı için pyserial kütüphanesi kurulu değil.")
            if not self.port:
                cands = discover_serial_candidates()
                if not cands:
                    raise TransportError("Bağlı USB/COM seri adaptör bulunamadı.")
                self.port = cands[0].target
            try:
                self._ser = serial.Serial(self.port, baudrate=self.baudrate, timeout=0.25)
                self._connected = True
                self._exchange("ATZ", wait=2.0)
                for cmd in ("ATE0", "ATL0", "ATS0", "ATH0", "ATSP0", "ATAT1", "ATAL"):
                    self._exchange(cmd, wait=1.5)
                self.adapter_identity = self._exchange("ATI", wait=1.5)
                self.protocol = self._exchange("ATDP", wait=1.5)
            except Exception as exc:
                self.close()
                raise TransportError(f"Seri ELM327 bağlantısı kurulamadı ({self.port}): {exc}") from exc

    def close(self) -> None:
        with self._lock:
            self._connected = False
            if self._ser is not None:
                try:
                    self._ser.close()
                except Exception:
                    pass
                self._ser = None

    def is_connected(self) -> bool:
        return self._connected and self._ser is not None

    def _exchange(self, command: str, wait: Optional[float] = None) -> str:
        with self._lock:
            if not self.is_connected():
                raise TransportError("Seri adaptör bağlı değil.")
            timeout = self.timeout if wait is None else wait
            self._ser.reset_input_buffer()
            self._ser.write((command.strip() + "\r").encode("ascii"))
            self._ser.flush()
            deadline = time.monotonic() + timeout
            chunks: List[str] = []
            while time.monotonic() < deadline:
                raw = self._ser.read(1024)
                if raw:
                    text = raw.decode("ascii", errors="ignore")
                    chunks.append(text)
                    if ">" in text:
                        break
            return "".join(chunks).replace(">", "").strip()

    def send_raw_command(self, command: str, timeout: float = 4.0) -> str:
        return self._exchange(command, wait=timeout)

    def read_battery_voltage(self) -> Optional[float]:
        try:
            raw = self._exchange("ATRV", wait=1.5)
            m = re.search(r"([0-9]+(?:\.[0-9]+)?)\s*V", raw, re.IGNORECASE)
            if m:
                return round(float(m.group(1)), 2)
        except Exception:
            pass
        return None

    def set_isotp_address(self, address: IsoTpAddress) -> None:
        with self._lock:
            proto_cmd = (
                ("ATSP9" if address.extended else "ATSP8")
                if address.bitrate == 250000
                else ("ATSP7" if address.extended else "ATSP6")
            )
            for cmd in (
                proto_cmd,
                "ATH0",
                "ATS1",
                "ATCAF1",
                "ATAL",
                f"ATSH{address.tx_hex}",
                f"ATCRA{address.rx_hex}",
                f"ATFCSH{address.tx_hex}",
                "ATFCSD300000",
                "ATFCSM1",
            ):
                self._exchange(cmd, wait=1.5)
            self._current_address = address

    def isotp_exchange(
        self,
        payload: bytes,
        address: Optional[IsoTpAddress] = None,
        timeout: float = 3.0,
    ) -> Optional[bytes]:
        with self._lock:
            if address is not None and address != self._current_address:
                self.set_isotp_address(address)
            raw = self._exchange(payload.hex().upper(), wait=max(timeout, 2.5))
            return reassemble_elm_isotp(raw)

    def info(self) -> Dict[str, Any]:
        return {
            "transport_type": self.transport_type,
            "name": self.display_name,
            "target": self.port,
            "baudrate": self.baudrate,
            "connected": self.is_connected(),
            "adapter_identity": self.adapter_identity,
            "protocol": self.protocol,
            "active_address": self._current_address.to_dict() if self._current_address else None,
            "battery_voltage": self.read_battery_voltage(),
        }


class PythonCanTransport(DiagTransport):
    """python-can üzerinden PCAN, Kvaser, SocketCAN, SLCAN, Vector CAN bağlantısı."""

    transport_type = "python_can"
    display_name = "CAN Arayüzü (PCAN / Kvaser / SocketCAN / SLCAN)"
    capabilities = TransportCapabilities(
        obd2_standard=True,
        uds_isotp=True,
        raw_can_sniff=True,
        kline_kwp=False,
        battery_voltage_hw=False,
        multi_ecu_addressing=True,
        extended_can_29bit=True,
    )

    def __init__(
        self,
        interface: str = "socketcan",
        channel: str = "can0",
        bitrate: int = 500000,
    ):
        self.interface = interface.strip()
        self.channel = channel.strip()
        self.bitrate = int(bitrate)
        self._bus: Any = None
        self._lock = threading.RLock()
        self._current_address: Optional[IsoTpAddress] = None

    def connect(self) -> None:
        with self._lock:
            if not PYTHON_CAN_OK:
                raise TransportError("python-can kurulu değil.")
            try:
                self._bus = can.interface.Bus(
                    interface=self.interface,
                    channel=self.channel,
                    bitrate=self.bitrate,
                )
            except Exception as exc:
                raise TransportError(
                    f"CAN arayüzü açılamadı ({self.interface}/{self.channel}): {exc}"
                ) from exc

    def close(self) -> None:
        with self._lock:
            if self._bus is not None:
                try:
                    self._bus.shutdown()
                except Exception:
                    pass
                self._bus = None

    def is_connected(self) -> bool:
        return self._bus is not None

    def set_isotp_address(self, address: IsoTpAddress) -> None:
        self._current_address = address

    def isotp_exchange(
        self,
        payload: bytes,
        address: Optional[IsoTpAddress] = None,
        timeout: float = 3.0,
    ) -> Optional[bytes]:
        """Saf yazılım ISO 15765-2 (ISO-TP) gönderim/alım (ek C kütüphanesi gerektirmeden)."""
        with self._lock:
            if self._bus is None:
                raise TransportError("CAN arayüzü bağlı değil.")
            addr = address or self._current_address
            if addr is None:
                raise TransportError("ISO-TP hedef adresi seçilmedi.")

            # Gönderim (SF veya FF+CF)
            if len(payload) <= 7:
                frame_data = bytes([len(payload)]) + payload
                frame_data = frame_data.ljust(8, b"\x00")
                self._bus.send(
                    can.Message(
                        arbitration_id=addr.tx_id,
                        data=frame_data,
                        is_extended_id=addr.extended,
                    )
                )
            else:
                total = len(payload)
                ff = bytes([0x10 | ((total >> 8) & 0x0F), total & 0xFF]) + payload[:6]
                self._bus.send(
                    can.Message(arbitration_id=addr.tx_id, data=ff, is_extended_id=addr.extended)
                )
                # FlowControl (0x30) bekle
                fc_deadline = time.monotonic() + 1.0
                got_fc = False
                while time.monotonic() < fc_deadline:
                    msg = self._bus.recv(timeout=0.1)
                    if msg and msg.arbitration_id == addr.rx_id and msg.data and (msg.data[0] & 0xF0) == 0x30:
                        got_fc = True
                        break
                if not got_fc:
                    return None
                offset = 6
                seq = 1
                while offset < total:
                    chunk = payload[offset : offset + 7]
                    cf = bytes([0x20 | (seq & 0x0F)]) + chunk
                    self._bus.send(
                        can.Message(
                            arbitration_id=addr.tx_id,
                            data=cf.ljust(8, b"\x00"),
                            is_extended_id=addr.extended,
                        )
                    )
                    offset += 7
                    seq = (seq + 1) & 0x0F
                    time.sleep(0.005)

            # Alım (SF veya FF + FlowControl + CF)
            deadline = time.monotonic() + timeout
            assembled = bytearray()
            expected_len: Optional[int] = None
            while time.monotonic() < deadline:
                msg = self._bus.recv(timeout=0.1)
                if not msg or msg.arbitration_id != addr.rx_id or not msg.data:
                    continue
                d = bytes(msg.data)
                pci = d[0] & 0xF0
                if pci == 0x00:
                    length = d[0] & 0x0F
                    body = d[1 : 1 + length]
                    if len(body) >= 3 and body[0] == 0x7F and body[2] == 0x78:
                        deadline = max(deadline, time.monotonic() + 5.0)
                        continue
                    return body
                elif pci == 0x10 and len(d) >= 2:
                    expected_len = ((d[0] & 0x0F) << 8) | d[1]
                    assembled = bytearray(d[2:])
                    # FlowControl (CTS) gönder
                    self._bus.send(
                        can.Message(
                            arbitration_id=addr.tx_id,
                            data=b"\x30\x00\x00\x00\x00\x00\x00\x00",
                            is_extended_id=addr.extended,
                        )
                    )
                elif pci == 0x20 and expected_len is not None:
                    assembled.extend(d[1:])
                    if len(assembled) >= expected_len:
                        return bytes(assembled[:expected_len])
            return None

    def start_can_sniff(
        self,
        bitrate: int = 500000,
        filter_ids: Optional[List[int]] = None,
    ) -> None:
        self._sniff_filter_ids = set(filter_ids) if filter_ids else None

    def read_can_frames(
        self,
        max_frames: int = 32,
        timeout: float = 0.25,
    ) -> List[CanFrame]:
        if self._bus is None:
            return []
        frames: List[CanFrame] = []
        allowed = getattr(self, "_sniff_filter_ids", None)
        deadline = time.monotonic() + timeout
        while len(frames) < max_frames and time.monotonic() < deadline:
            msg = self._bus.recv(timeout=0.05)
            if msg is None:
                break
            if allowed is not None and msg.arbitration_id not in allowed:
                continue
            frames.append(
                CanFrame(
                    timestamp=float(msg.timestamp or time.time()),
                    arb_id=int(msg.arbitration_id),
                    data=bytes(msg.data),
                    extended=bool(msg.is_extended_id),
                    direction="RX",
                )
            )
        return frames

    def info(self) -> Dict[str, Any]:
        return {
            "transport_type": self.transport_type,
            "name": self.display_name,
            "interface": self.interface,
            "channel": self.channel,
            "bitrate": self.bitrate,
            "connected": self.is_connected(),
        }

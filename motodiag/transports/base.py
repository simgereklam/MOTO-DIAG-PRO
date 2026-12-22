# -*- coding: utf-8 -*-
"""Genişletilebilir bağlantı (transport) arayüzü.

Yeni bir adaptör (ör. Bluetooth ELM327, PCAN, Kvaser, ENET, SocketCAN)
eklemek için `DiagTransport` alt sınıfını yazıp `TransportRegistry.register`
ile kaydetmek yeterlidir.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple, Type


@dataclass(frozen=True)
class TransportCapabilities:
    """Bağlantı sürücüsünün donanımsal ve protokol yetenekleri."""

    obd2_standard: bool = True
    uds_isotp: bool = False
    raw_can_sniff: bool = False
    kline_kwp: bool = False
    battery_voltage_hw: bool = False
    multi_ecu_addressing: bool = False
    extended_can_29bit: bool = False


@dataclass(frozen=True)
class IsoTpAddress:
    """ISO 15765-4 CAN / ISO-TP tek bir kontrol ünitesi adres çifti."""

    tx_id: int
    rx_id: int
    extended: bool = False
    name: str = ""
    bitrate: int = 500000

    @property
    def tx_hex(self) -> str:
        width = 8 if self.extended else 3
        return f"{self.tx_id:0{width}X}"

    @property
    def rx_hex(self) -> str:
        width = 8 if self.extended else 3
        return f"{self.rx_id:0{width}X}"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "tx_id": f"0x{self.tx_hex}",
            "rx_id": f"0x{self.rx_hex}",
            "extended": self.extended,
            "name": self.name,
            "bitrate": self.bitrate,
        }


@dataclass
class CanFrame:
    """Ham CAN çerçevesi (Pasif CAN Sniffer ve donanım logları için)."""

    timestamp: float
    arb_id: int
    data: bytes
    extended: bool = False
    direction: str = "RX"  # RX veya TX

    def to_dict(self) -> Dict[str, Any]:
        width = 8 if self.extended else 3
        return {
            "timestamp": round(self.timestamp, 4),
            "id": f"0x{self.arb_id:0{width}X}",
            "arb_id": self.arb_id,
            "dlc": len(self.data),
            "data_hex": self.data.hex(" ").upper(),
            "extended": self.extended,
            "direction": self.direction,
        }


@dataclass
class AdapterCandidate:
    """Keşfedilen fiziksel veya sanal bağlantı adayı."""

    transport_type: str
    target: str
    label: str
    details: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "transport_type": self.transport_type,
            "target": self.target,
            "label": self.label,
            "details": self.details,
        }


class TransportError(ConnectionError):
    """Bağlantı veya düşük seviye haberleşme hatası."""


class DiagTransport(ABC):
    """Tüm teşhis bağlantılarının (J2534, Viecar Wi-Fi, USB/COM, CAN vb.) ortak arayüzü."""

    transport_type: str = "generic"
    display_name: str = "Genel Adaptör"
    capabilities: TransportCapabilities = TransportCapabilities()

    @abstractmethod
    def connect(self) -> None:
        """Fiziksel/mantıksal adaptör bağlantısını aç."""

    @abstractmethod
    def close(self) -> None:
        """Bağlantıyı güvenli şekilde kapat."""

    @abstractmethod
    def is_connected(self) -> bool:
        """Bağlantının aktif olup olmadığını bildir."""

    @abstractmethod
    def info(self) -> Dict[str, Any]:
        """Adaptör kimliği, protokol, hedef ve yetenek bilgilerini döndür."""

    def read_battery_voltage(self) -> Optional[float]:
        """Adaptörden akü voltajı okuyabiliyorsa döndür."""
        return None

    # ---- ISO-TP / UDS (Motor ECU + ABS ECU + TCU) ----
    def set_isotp_address(self, address: IsoTpAddress) -> None:
        """Aktif ISO-TP hedef ECU adresini ayarla (ör. ABS ECU Tx/Rx)."""
        raise NotImplementedError(
            f"{self.display_name} ISO-TP adres değiştirmeyi desteklemiyor."
        )

    def isotp_exchange(
        self,
        payload: bytes,
        address: Optional[IsoTpAddress] = None,
        timeout: float = 3.0,
    ) -> Optional[bytes]:
        """Tek bir UDS/OBD ISO-TP isteği gönderip tek veya çok çerçeveli yanıtı döndür."""
        raise NotImplementedError(
            f"{self.display_name} ISO-TP veri alışverişini desteklemiyor."
        )

    # ---- Pasif CAN Sniffer (J2534 Raw CAN / ELM ATMA / python-can) ----
    def start_can_sniff(
        self,
        bitrate: int = 500000,
        filter_ids: Optional[List[int]] = None,
    ) -> None:
        """Pasif CAN dinleme modunu başlat."""
        raise NotImplementedError(
            f"{self.display_name} pasif CAN dinlemeyi desteklemiyor."
        )

    def read_can_frames(
        self,
        max_frames: int = 32,
        timeout: float = 0.25,
    ) -> List[CanFrame]:
        """Pasif CAN hattından ham çerçeveleri oku."""
        raise NotImplementedError(
            f"{self.display_name} ham CAN çerçevesi okumasını desteklemiyor."
        )

    def stop_can_sniff(self) -> None:
        """Pasif CAN dinleme modunu durdur."""

    # ---- Standart OBD-II yardımcıları ----
    def send_raw_command(self, command: str, timeout: float = 4.0) -> str:
        """Salt-okunur ham adaptör/OBD komutu (varsa)."""
        raise NotImplementedError(
            f"{self.display_name} ham metin komutu desteklemiyor."
        )


class TransportRegistry:
    """Genişletilebilir bağlantı eklenti kaydı (Plugin Registry)."""

    _drivers: Dict[str, Type[DiagTransport]] = {}
    _discoverers: Dict[str, Callable[[], List[AdapterCandidate]]] = {}

    @classmethod
    def register(
        cls,
        transport_type: str,
        driver_cls: Type[DiagTransport],
        discoverer: Optional[Callable[[], List[AdapterCandidate]]] = None,
    ) -> None:
        key = transport_type.strip().lower()
        cls._drivers[key] = driver_cls
        if discoverer is not None:
            cls._discoverers[key] = discoverer

    @classmethod
    def get_driver(cls, transport_type: str) -> Type[DiagTransport]:
        key = transport_type.strip().lower()
        if key not in cls._drivers:
            available = ", ".join(sorted(cls._drivers.keys()))
            raise ValueError(
                f"Bilinmeyen bağlantı tipi: '{transport_type}'. Desteklenenler: {available}"
            )
        return cls._drivers[key]

    @classmethod
    def list_types(cls) -> List[Dict[str, Any]]:
        out = []
        for key, driver_cls in sorted(cls._drivers.items()):
            caps = driver_cls.capabilities
            out.append(
                {
                    "type": key,
                    "name": driver_cls.display_name,
                    "capabilities": {
                        "obd2_standard": caps.obd2_standard,
                        "uds_isotp": caps.uds_isotp,
                        "raw_can_sniff": caps.raw_can_sniff,
                        "kline_kwp": caps.kline_kwp,
                        "battery_voltage_hw": caps.battery_voltage_hw,
                        "multi_ecu_addressing": caps.multi_ecu_addressing,
                        "extended_can_29bit": caps.extended_can_29bit,
                    },
                }
            )
        return out

    @classmethod
    def discover_all(cls) -> List[AdapterCandidate]:
        found: List[AdapterCandidate] = []
        for _key, discoverer in cls._discoverers.items():
            try:
                found.extend(discoverer())
            except Exception:
                continue
        return found

    @classmethod
    def create(cls, transport_type: str, **kwargs: Any) -> DiagTransport:
        driver_cls = cls.get_driver(transport_type)
        return driver_cls(**kwargs)

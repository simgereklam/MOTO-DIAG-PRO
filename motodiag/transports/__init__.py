# -*- coding: utf-8 -*-
"""Desteklenen tüm bağlantı sürücülerini kaydeder."""
from .base import (
    AdapterCandidate,
    CanFrame,
    DiagTransport,
    IsoTpAddress,
    TransportCapabilities,
    TransportError,
    TransportRegistry,
)
from .j2534 import J2534DeviceInfo, J2534Transport, discover_j2534_candidates, discover_j2534_devices
from .serial_obd import ElmSerialTransport, PythonCanTransport, discover_serial_candidates
from .viecar_wifi import ViecarWifiTransport, discover_viecar_wifi_candidates, reassemble_elm_isotp

TransportRegistry.register("j2534", J2534Transport, discover_j2534_candidates)
TransportRegistry.register("viecar_wifi", ViecarWifiTransport, discover_viecar_wifi_candidates)
TransportRegistry.register("elm_serial", ElmSerialTransport, discover_serial_candidates)
TransportRegistry.register("python_can", PythonCanTransport, None)

__all__ = [
    "AdapterCandidate",
    "CanFrame",
    "DiagTransport",
    "ElmSerialTransport",
    "IsoTpAddress",
    "J2534DeviceInfo",
    "J2534Transport",
    "PythonCanTransport",
    "TransportCapabilities",
    "TransportError",
    "TransportRegistry",
    "ViecarWifiTransport",
    "discover_j2534_candidates",
    "discover_j2534_devices",
    "discover_serial_candidates",
    "discover_viecar_wifi_candidates",
    "reassemble_elm_isotp",
]

# -*- coding: utf-8 -*-
"""ABS / ECU SecurityAccess (0x27) Seed-Key Sağlayıcı ve Eklenti Motoru.

Gerçek atölye ve mühendislik akışları için 3 doğrulanabilir yöntem destekler:
1. Manuel Key Girişi (dış hesaplayıcı / OEM servis portalından alınan key)
2. Python Eklentisi (`seed_key_plugins/*.py` — kullanıcının kendi algoritmasını takması)
3. Standart Otomotiv Seed-Key DLL (`GenerateKeyEx` / `GenerateKeyExOpt` — Vector/CANoe ABI)

NOT: Hiçbir üreticiye ait doğrulanmamış sahte anahtar uydurulmaz.
"""
from __future__ import annotations

import ctypes
import importlib.util
import os
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional


@dataclass
class KeyComputeResult:
    ok: bool
    key: bytes = b""
    provider: str = ""
    message: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "ok": self.ok,
            "key_hex": self.key.hex(" ").upper(),
            "key_compact": self.key.hex().upper(),
            "key_length": len(self.key),
            "provider": self.provider,
            "message": self.message,
        }


class SeedKeyProvider(ABC):
    provider_id: str = "base"
    display_name: str = "Temel Sağlayıcı"

    @abstractmethod
    def compute_key(
        self,
        seed: bytes,
        level: int,
        ecu_info: Optional[Dict[str, Any]] = None,
    ) -> KeyComputeResult:
        """Seed'den ilgili SecurityAccess seviyesine ait Key'i üretir."""


class ManualKeyProvider(SeedKeyProvider):
    """Operatörün elle girdiği hex anahtarı doğrular ve döndürür."""

    provider_id = "manual"
    display_name = "Manuel Anahtar Girişi"

    def __init__(self, key_hex: str):
        self.key_hex = key_hex

    def compute_key(
        self,
        seed: bytes,
        level: int,
        ecu_info: Optional[Dict[str, Any]] = None,
    ) -> KeyComputeResult:
        cleaned = "".join(ch for ch in (self.key_hex or "").upper() if ch in "0123456789ABCDEF")
        if not cleaned or len(cleaned) % 2 != 0:
            return KeyComputeResult(
                ok=False,
                provider=self.provider_id,
                message="Geçerli çift haneli HEX anahtar girin (ör. 'A1 B2 C3 D4').",
            )
        key = bytes.fromhex(cleaned)
        return KeyComputeResult(
            ok=True,
            key=key,
            provider=self.provider_id,
            message=f"Manuel key hazır ({len(key)} bayt).",
        )


class PythonPluginKeyProvider(SeedKeyProvider):
    """`seed_key_plugins/` klasöründeki kullanıcı Python modülünü çalıştırır."""

    def __init__(self, plugin_path: Path):
        self.plugin_path = Path(plugin_path)
        self.provider_id = f"py:{self.plugin_path.stem}"
        self.display_name = self.plugin_path.stem
        self._module: Any = None
        self.meta: Dict[str, Any] = {}
        self._load()

    def _load(self) -> None:
        spec = importlib.util.spec_from_file_location(
            f"motodiag_seedkey_{self.plugin_path.stem}", str(self.plugin_path)
        )
        if spec is None or spec.loader is None:
            raise ValueError(f"Eklenti yüklenemedi: {self.plugin_path}")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        if not callable(getattr(mod, "compute_key", None)):
            raise ValueError(f"{self.plugin_path.name} içinde 'compute_key(seed, level, ecu_info)' fonksiyonu yok.")
        self._module = mod
        self.meta = dict(getattr(mod, "PLUGIN_META", {}) or {})
        self.display_name = str(self.meta.get("name", self.plugin_path.stem))

    def compute_key(
        self,
        seed: bytes,
        level: int,
        ecu_info: Optional[Dict[str, Any]] = None,
    ) -> KeyComputeResult:
        try:
            raw = self._module.compute_key(bytes(seed), int(level), dict(ecu_info or {}))
            if isinstance(raw, str):
                cleaned = "".join(ch for ch in raw.upper() if ch in "0123456789ABCDEF")
                key = bytes.fromhex(cleaned)
            elif isinstance(raw, (bytes, bytearray)):
                key = bytes(raw)
            else:
                return KeyComputeResult(
                    ok=False,
                    provider=self.provider_id,
                    message="Eklenti bytes veya HEX string döndürmeli.",
                )
            if not key:
                return KeyComputeResult(
                    ok=False,
                    provider=self.provider_id,
                    message="Eklenti boş anahtar döndürdü.",
                )
            return KeyComputeResult(
                ok=True,
                key=key,
                provider=self.provider_id,
                message=f"'{self.display_name}' eklentisi {len(key)} baytlık key üretti.",
            )
        except Exception as exc:
            return KeyComputeResult(
                ok=False,
                provider=self.provider_id,
                message=f"Eklenti çalıştırma hatası: {exc}",
            )


class VectorDllKeyProvider(SeedKeyProvider):
    """Standart otomotiv Seed-Key DLL arayüzü (GenerateKeyEx / GenerateKeyExOpt).

    VKeyGenResultEx GenerateKeyEx(
        const unsigned char* ipSeedArray, unsigned int iSeedArraySize,
        const unsigned int iSecurityLevel, const char* ipVariant,
        unsigned char* iopKeyArray, unsigned int iMaxKeyArraySize,
        unsigned int& oActualKeyArraySize
    );
    """

    def __init__(self, dll_path: str, variant: str = ""):
        self.dll_path = dll_path
        self.variant = variant
        self.provider_id = f"dll:{Path(dll_path).name}"
        self.display_name = f"DLL: {Path(dll_path).name}"

    def compute_key(
        self,
        seed: bytes,
        level: int,
        ecu_info: Optional[Dict[str, Any]] = None,
    ) -> KeyComputeResult:
        if os.name != "nt":
            return KeyComputeResult(
                ok=False,
                provider=self.provider_id,
                message="Windows Seed-Key DLL sağlayıcısı yalnızca Windows üzerinde çalışır.",
            )
        if not Path(self.dll_path).is_file():
            return KeyComputeResult(
                ok=False,
                provider=self.provider_id,
                message=f"Seed-Key DLL bulunamadı: {self.dll_path}",
            )
        try:
            lib = ctypes.CDLL(self.dll_path)
            seed_arr = (ctypes.c_ubyte * len(seed))(*seed)
            max_key = 64
            key_arr = (ctypes.c_ubyte * max_key)()
            actual_len = ctypes.c_uint(0)
            variant_b = self.variant.encode("ascii", errors="ignore")

            if hasattr(lib, "GenerateKeyExOpt"):
                fn = lib.GenerateKeyExOpt
                fn.argtypes = [
                    ctypes.POINTER(ctypes.c_ubyte),
                    ctypes.c_uint,
                    ctypes.c_uint,
                    ctypes.c_char_p,
                    ctypes.c_char_p,
                    ctypes.POINTER(ctypes.c_ubyte),
                    ctypes.c_uint,
                    ctypes.POINTER(ctypes.c_uint),
                ]
                fn.restype = ctypes.c_int
                rc = fn(seed_arr, len(seed), level, variant_b, b"", key_arr, max_key, ctypes.byref(actual_len))
            elif hasattr(lib, "GenerateKeyEx"):
                fn = lib.GenerateKeyEx
                fn.argtypes = [
                    ctypes.POINTER(ctypes.c_ubyte),
                    ctypes.c_uint,
                    ctypes.c_uint,
                    ctypes.c_char_p,
                    ctypes.POINTER(ctypes.c_ubyte),
                    ctypes.c_uint,
                    ctypes.POINTER(ctypes.c_uint),
                ]
                fn.restype = ctypes.c_int
                rc = fn(seed_arr, len(seed), level, variant_b, key_arr, max_key, ctypes.byref(actual_len))
            else:
                return KeyComputeResult(
                    ok=False,
                    provider=self.provider_id,
                    message="DLL içinde GenerateKeyEx veya GenerateKeyExOpt dışa aktarımı bulunamadı.",
                )

            if rc != 0 or actual_len.value == 0:
                return KeyComputeResult(
                    ok=False,
                    provider=self.provider_id,
                    message=f"DLL anahtar üretemedi (dönüş kodu={rc}, uzunluk={actual_len.value}).",
                )
            key = bytes(key_arr[: actual_len.value])
            return KeyComputeResult(
                ok=True,
                key=key,
                provider=self.provider_id,
                message=f"DLL ({Path(self.dll_path).name}) {len(key)} baytlık key üretti.",
            )
        except Exception as exc:
            return KeyComputeResult(
                ok=False,
                provider=self.provider_id,
                message=f"DLL çalıştırma hatası: {exc}",
            )


class SeedKeyManager:
    """Eklentileri keşfeder ve Seed -> Key üretimini yönetir."""

    def __init__(self, plugins_dir: Optional[Path] = None):
        self.plugins_dir = Path(plugins_dir) if plugins_dir else Path("seed_key_plugins")
        self._plugins: Dict[str, PythonPluginKeyProvider] = {}
        self.reload_plugins()

    def reload_plugins(self) -> List[Dict[str, Any]]:
        self._plugins.clear()
        if not self.plugins_dir.is_dir():
            return []
        for py_file in sorted(self.plugins_dir.glob("*.py")):
            if py_file.name.startswith("_") or py_file.name.upper().startswith("README"):
                continue
            try:
                provider = PythonPluginKeyProvider(py_file)
                self._plugins[provider.provider_id] = provider
            except Exception:
                continue
        return self.list_providers()

    def list_providers(self) -> List[Dict[str, Any]]:
        items: List[Dict[str, Any]] = [
            {
                "id": "manual",
                "name": "Manuel Key Girişi (HEX)",
                "kind": "manual",
                "description": "Harici hesaplayıcı veya OEM portalından alınan key'i doğrudan gönder.",
            },
            {
                "id": "dll",
                "name": "Harici Seed-Key DLL (GenerateKeyEx)",
                "kind": "dll",
                "description": "Standart Vector/CANoe ABI uyumlu Windows .dll dosyası seç.",
            },
        ]
        for pid, prov in self._plugins.items():
            items.append(
                {
                    "id": pid,
                    "name": prov.display_name,
                    "kind": "python_plugin",
                    "description": str(prov.meta.get("description", "Yerel Python Seed-Key eklentisi")),
                    "supported_brands": prov.meta.get("brands", []),
                    "file": str(prov.plugin_path),
                }
            )
        return items

    def compute(
        self,
        provider_id: str,
        seed: bytes,
        level: int,
        manual_key_hex: str = "",
        dll_path: str = "",
        variant: str = "",
        ecu_info: Optional[Dict[str, Any]] = None,
    ) -> KeyComputeResult:
        if provider_id == "manual":
            return ManualKeyProvider(manual_key_hex).compute_key(seed, level, ecu_info)
        if provider_id == "dll":
            return VectorDllKeyProvider(dll_path, variant=variant).compute_key(seed, level, ecu_info)
        plugin = self._plugins.get(provider_id)
        if plugin is None:
            return KeyComputeResult(
                ok=False,
                provider=provider_id,
                message=f"Seed-Key eklentisi bulunamadı: '{provider_id}'.",
            )
        return plugin.compute_key(seed, level, ecu_info)

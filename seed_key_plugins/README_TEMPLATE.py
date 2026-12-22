# -*- coding: utf-8 -*-
"""MOTO DIAG PRO — Özel ABS / ECU Seed-Key Eklenti Şablonu.

Bu dosyayı kopyalayıp yeni bir isimle (ör. `bosch_abs_custom.py`) aynı klasöre
koyduğunuzda MOTO DIAG PRO otomatik olarak tanır ve ABS Seed-Key Laboratuvarı
menüsünde listeler.

NOT: `README` veya `_` ile başlayan dosyalar otomatik yüklenmez.
"""
from __future__ import annotations

from typing import Any, Dict

PLUGIN_META = {
    "name": "Örnek ABS Seed-Key Şablonu",
    "description": "Kendi doğrulanmış Seed-Key algoritmanızı eklemek için şablon dosya.",
    "brands": ["yamaha", "honda", "bmw", "ktm"],
}


def compute_key(seed: bytes, level: int, ecu_info: Dict[str, Any]) -> bytes:
    """ECU'dan alınan `seed` baytlarından ilgili `level` için Key baytlarını üretir.

    Parametreler:
      - seed: ECU'dan 0x67 <level> ile dönen ham baytlar (örn. 4 bayt)
      - level: Güvenlik seviyesi (örn. 0x01, 0x03, 0x11)
      - ecu_info: Okunan ABS ECU kimlik bilgileri (vendor, identification, address)

    Dönüş:
      - bytes veya HEX string (örn. b'\\x12\\x34\\x56\\x78' veya '12345678')
    """
    raise NotImplementedError(
        "Bu dosya yalnızca şablondur. Kendi doğrulanmış ECU Seed-Key algoritmanızı "
        "yeni bir .py dosyasına yazıp bu klasöre yerleştirin."
    )

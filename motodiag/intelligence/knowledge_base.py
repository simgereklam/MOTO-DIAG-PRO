# -*- coding: utf-8 -*-
"""Çevrimdışı Motosiklet + ABS Bilgi Bankası ve Hafif Yerel RAG Arama Motoru."""
from __future__ import annotations

import json
import math
import re
import sys
import unicodedata
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


def normalize_tr(text: str) -> str:
    s = str(text or "").lower().replace("ı", "i").replace("İ", "i")
    s = "".join(ch for ch in unicodedata.normalize("NFKD", s) if not unicodedata.combining(ch))
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _find_kb_path() -> Path:
    candidates: List[Path] = []
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        candidates.extend(
            [
                exe_dir / "_internal" / "assets" / "knowledge" / "moto_kb.json",
                exe_dir / "assets" / "knowledge" / "moto_kb.json",
            ]
        )
    pkg_root = Path(__file__).resolve().parents[2]
    candidates.append(pkg_root / "assets" / "knowledge" / "moto_kb.json")
    candidates.append(Path.cwd() / "assets" / "knowledge" / "moto_kb.json")
    for p in candidates:
        if p.is_file():
            return p
    return candidates[0]


class MotoKnowledgeBase:
    """Motor + ABS DTC sözlüğü ve çevrimdışı BM25/anahtar kelime RAG arama motoru."""

    def __init__(self, kb_path: Optional[Path] = None):
        self.kb_path = Path(kb_path) if kb_path else _find_kb_path()
        self.dtcs: Dict[str, Dict[str, Any]] = {}
        self.symptom_guides: List[Dict[str, Any]] = []
        self._load()

    def _load(self) -> None:
        if not self.kb_path.is_file():
            return
        try:
            raw = json.loads(self.kb_path.read_text(encoding="utf-8"))
            self.dtcs = {k.upper(): v for k, v in (raw.get("dtcs") or {}).items()}
            self.symptom_guides = list(raw.get("symptom_guides") or [])
        except Exception:
            self.dtcs = {}
            self.symptom_guides = []

    def lookup_dtc(self, code: str) -> Optional[Dict[str, Any]]:
        key = str(code or "").strip().upper().split("-")[0].split(" ")[0]
        entry = self.dtcs.get(key)
        if not entry:
            return None
        return {"code": key, **entry}

    def dtc_title(self, code: str) -> str:
        item = self.lookup_dtc(code)
        if item:
            return str(item.get("title", "Tanımlı arıza kodu"))
        key = str(code or "").strip().upper()
        if key.startswith("C"):
            return "ABS / Şasi üreticiye özel arıza kodu"
        if key.startswith("U"):
            return "CAN / Ağ iletişim arıza kodu"
        if key.startswith("B"):
            return "Gövde / Gösterge kontrol arıza kodu"
        return "Üreticiye özel / kütüphanede eşleşmeyen arıza kodu"

    def search_guides(self, query: str, top_k: int = 3) -> List[Dict[str, Any]]:
        """Belirti, soru veya arıza açıklamasına göre en alakalı servis rehberlerini getirir."""
        q_tokens = set(normalize_tr(query).split())
        if not q_tokens:
            return []
        scored: List[Tuple[float, Dict[str, Any]]] = []
        for guide in self.symptom_guides:
            kw_tokens = set()
            for kw in guide.get("keywords", []):
                kw_tokens.update(normalize_tr(kw).split())
            title_tokens = set(normalize_tr(guide.get("title", "")).split())
            body_tokens = set(normalize_tr(" ".join(guide.get("steps", []))).split())

            score = (
                3.0 * len(q_tokens & kw_tokens)
                + 2.0 * len(q_tokens & title_tokens)
                + 0.5 * len(q_tokens & body_tokens)
            )
            if score > 0:
                scored.append((score, guide))
        scored.sort(key=lambda item: item[0], reverse=True)
        return [g for _s, g in scored[:top_k]]

    def search_dtcs(self, query: str, top_k: int = 5) -> List[Dict[str, Any]]:
        q_norm = normalize_tr(query)
        q_tokens = set(q_norm.split())
        if not q_tokens:
            return []
        # Doğrudan kod eşleşmelerini en öne al
        found_codes = re.findall(r"\b[PCBU][0-9A-F]{4}\b", str(query).upper())
        results: List[Dict[str, Any]] = []
        seen = set()
        for c in found_codes:
            entry = self.lookup_dtc(c)
            if entry and c not in seen:
                seen.add(c)
                results.append(entry)

        scored: List[Tuple[float, Dict[str, Any]]] = []
        for code, data in self.dtcs.items():
            if code in seen:
                continue
            text = normalize_tr(
                f"{code} {data.get('title', '')} {data.get('system', '')} "
                + " ".join(data.get("causes", []))
            )
            tokens = set(text.split())
            overlap = len(q_tokens & tokens)
            if overlap > 0:
                idf = 1.0 / math.log(2.0 + len(tokens))
                scored.append((overlap * (1.0 + idf), {"code": code, **data}))
        scored.sort(key=lambda item: item[0], reverse=True)
        for _s, item in scored:
            if len(results) >= top_k:
                break
            results.append(item)
        return results

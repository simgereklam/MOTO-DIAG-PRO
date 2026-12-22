# -*- coding: utf-8 -*-
"""Seyfi Usta Pro AI Beyni (Masaüstü Hibrit: %100 Çevrimdışı Uzman Motor + Opsiyonel Yerel Ollama / Bulut LLM).

İnternet yokken tam teşekküllü çevrimdışı analiz (RAG + Korelasyon + Atölye Geçmişi +
ABS/Seed-Key rehberliği) yapar. Kullanıcı dilerse yerel Ollama (ör. qwen3 / qwen2.5)
veya OpenAI-uyumlu bir API uç noktası tanımlayarak yanıtları doğal dil modeliyle zenginleştirebilir.
"""
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional

from .analyzer import DiagnosticIntelligenceEngine
from .knowledge_base import MotoKnowledgeBase
from .workshop_db import WorkshopDatabase


class SeyfiProAgent:
    """Tüm canlı Motor + ABS + Seed-Key + Freeze Frame + Atölye geçmişini bilen akıllı asistan."""

    def __init__(
        self,
        kb: Optional[MotoKnowledgeBase] = None,
        analyzer: Optional[DiagnosticIntelligenceEngine] = None,
        db: Optional[WorkshopDatabase] = None,
    ):
        self.kb = kb or MotoKnowledgeBase()
        self.analyzer = analyzer or DiagnosticIntelligenceEngine(self.kb)
        self.db = db
        self.llm_endpoint: str = os.environ.get("SEYFI_LLM_ENDPOINT", "").strip()
        self.llm_model: str = os.environ.get("SEYFI_LLM_MODEL", "qwen2.5:7b").strip()
        self.llm_api_key: str = os.environ.get("SEYFI_LLM_API_KEY", "").strip()
        self.history: List[Dict[str, str]] = []

    def configure_llm(self, endpoint: str = "", model: str = "", api_key: str = "") -> Dict[str, Any]:
        self.llm_endpoint = endpoint.strip()
        if model.strip():
            self.llm_model = model.strip()
        self.llm_api_key = api_key.strip()
        return {
            "mode": "hybrid_llm" if self.llm_endpoint else "offline_expert",
            "endpoint": self.llm_endpoint,
            "model": self.llm_model,
            "has_api_key": bool(self.llm_api_key),
        }

    def ask(self, question: str, context: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        q = str(question or "").strip()
        ctx = dict(context or {})
        if not q:
            return {"ok": False, "answer": "Önce bir soru veya belirti yazın.", "mode": "offline_expert"}

        # 1) Tüm gerçek veriler + KB RAG + Atölye vakalarıyla zengin bağlam oluştur
        engine_dtcs = ctx.get("engine_dtcs") or []
        abs_dtcs = ctx.get("abs_dtcs") or []
        live_data = ctx.get("live_data") or {}
        freeze_frame = ctx.get("freeze_frame") or {}
        abs_profile = ctx.get("abs_profile") or {}
        seed_state = ctx.get("last_seed") or {}
        lockout = ctx.get("lockout_guard") or {}

        analysis = self.analyzer.analyze(
            engine_dtcs=engine_dtcs,
            abs_dtcs=abs_dtcs,
            live_data=live_data,
            freeze_frame=freeze_frame,
        )

        # Sorudaki veya aktif ECU'daki tüm kodları RAG ile eşleştir
        question_codes = re.findall(r"\b[PCBU][0-9A-F]{4}\b", q.upper())
        all_target_codes = list(dict.fromkeys(question_codes + [str(c).split("-")[0] for c in (engine_dtcs + abs_dtcs)]))
        matched_dtcs = [item for c in all_target_codes if (item := self.kb.lookup_dtc(c))]
        if not matched_dtcs:
            matched_dtcs = self.kb.search_dtcs(q, top_k=3)

        matched_guides = self.kb.search_guides(q + " " + " ".join(all_target_codes), top_k=2)
        past_cases = self.db.search_repair_cases(q + " " + " ".join(all_target_codes), limit=3) if self.db else []

        # 2) Opsiyonel harici/yerel LLM yapılandırılmışsa önce onu dene (başarısızsa sessizce offline uzmana düş)
        if self.llm_endpoint:
            llm_reply = self._try_llm(q, ctx, analysis, matched_dtcs, matched_guides, past_cases)
            if llm_reply:
                self._append_history(q, llm_reply)
                return {
                    "ok": True,
                    "answer": llm_reply,
                    "mode": "hybrid_llm",
                    "analysis": analysis,
                    "matched_dtcs": matched_dtcs,
                    "guides": matched_guides,
                    "past_cases": past_cases,
                }

        # 3) %100 Çevrimdışı Uzman Seyfi Usta Sentezi
        answer = self._synthesize_offline(
            q, ctx, analysis, matched_dtcs, matched_guides, past_cases, abs_profile, seed_state, lockout
        )
        self._append_history(q, answer)
        return {
            "ok": True,
            "answer": answer,
            "mode": "offline_expert",
            "analysis": analysis,
            "matched_dtcs": matched_dtcs,
            "guides": matched_guides,
            "past_cases": past_cases,
        }

    def _append_history(self, q: str, a: str) -> None:
        self.history.append({"role": "user", "content": q})
        self.history.append({"role": "assistant", "content": a})
        if len(self.history) > 16:
            self.history = self.history[-16:]

    def _synthesize_offline(
        self,
        question: str,
        ctx: Dict[str, Any],
        analysis: Dict[str, Any],
        matched_dtcs: List[Dict[str, Any]],
        matched_guides: List[Dict[str, Any]],
        past_cases: List[Dict[str, Any]],
        abs_profile: Dict[str, Any],
        seed_state: Dict[str, Any],
        lockout: Dict[str, Any],
    ) -> str:
        sections: List[str] = []
        q_low = question.lower()

        # Selamlama
        if any(w in q_low for w in ("merhaba", "selam", "nasilsin", "nasılsın")) and len(question) < 40:
            conn_state = "bağlı" if ctx.get("connected") else "henüz bağlı değil"
            sections.append(
                f"Selam ustam, hazırım! Şu an adaptör {conn_state}. "
                "J2534 veya Viecar Wi-Fi ile Motor ECU, ABS tarama, 0x27 Seed-Key alma, "
                "pasif CAN dinleme ve kök neden analizinde yanındayım. Hangi motosiklete bakıyoruz?"
            )
            return "\n\n".join(sections)

        # ABS / Seed-Key durumu sorulmuşsa öne çıkar
        if any(k in q_low for k in ("abs", "seed", "key", "27", "kilit", "bleed", "hava", "sniffer")):
            if abs_profile:
                addr = abs_profile.get("address") or {}
                sections.append(
                    f"🛑 AKTİF ABS MODÜLÜ: {abs_profile.get('name', 'ABS')} "
                    f"({addr.get('tx_id', '?')} → {addr.get('rx_id', '?')}) · "
                    f"Tedarikçi: {abs_profile.get('vendor', 'Doğrulanmadı')} · "
                    f"Oturum: {abs_profile.get('session', '?')}"
                )
            if seed_state and seed_state.get("seed_hex"):
                sections.append(
                    f"🔑 SON ALINAN ABS SEED: Seviye {seed_state.get('level')} → `{seed_state.get('seed_hex')}` "
                    f"({seed_state.get('seed_length')} bayt). "
                    f"Lockout Koruması: {lockout.get('reason', 'Aktif')}"
                )

        # Kök neden bulguları
        findings = analysis.get("findings") or []
        if findings:
            lines = [f"🧠 KÖK NEDEN ANALİZİ (Risk: {analysis['risk_score']}/100 — {analysis['risk_level']}):"]
            for f in findings[:4]:
                lines.append(f"• [{f['severity'].upper()}] {f['title']}: {f['explanation']}")
                if f.get("recommended_checks"):
                    lines.append("  ↳ İlk kontrol: " + f["recommended_checks"][0])
            sections.append("\n".join(lines))

        # Eşleşen DTC detayları
        if matched_dtcs:
            lines = ["📋 İLGİLİ ARIZA KODU REFERANSI:"]
            for d in matched_dtcs[:4]:
                causes = "; ".join((d.get("causes") or [])[:3])
                checks = "; ".join((d.get("checks") or [])[:2])
                lines.append(f"• {d['code']} — {d['title']} [{d.get('system', 'ecu').upper()}]")
                if causes:
                    lines.append(f"  Olası nedenler: {causes}")
                if checks:
                    lines.append(f"  Kontroller: {checks}")
            sections.append("\n".join(lines))

        # Servis rehberleri (RAG)
        if matched_guides:
            g = matched_guides[0]
            lines = [f"🔧 SERVİS REHBERİ — {g['title']}:"]
            lines.extend(g.get("steps", [])[:5])
            sections.append("\n".join(lines))

        # Atölye geçmişindeki benzer çözülen vakalar
        if past_cases:
            lines = ["📒 ATÖLYE TECRÜBESİ (Daha Önce Çözülen Benzer Vakalar):"]
            for c in past_cases[:2]:
                lines.append(
                    f"• {c.get('brand','')} {c.get('model','')} [{c.get('dtcs','')}] — "
                    f"Kök neden: {c.get('root_cause','')} → Çözüm: {c.get('solution','')}"
                )
            sections.append("\n".join(lines))

        # Canlı veri özeti
        live = ctx.get("live_data") or {}
        if live:
            snap = ", ".join(f"{k}={v}" for k, v in list(live.items())[:8])
            sections.append(f"📡 CANLI ECU ANLIK VERİSİ: {snap}")

        if not sections:
            sections.append(
                "Sorunu netleştirelim ustam: Motosikletin marka/model/yıl bilgisini, şikâyeti "
                "veya okuduğun arıza kodunu (ör. C0031, U0121, P0171) yazarsan ya da J2534/Viecar "
                "üzerinden tarama başlatırsan canlı verilerle nokta atışı teşhis çıkarayım."
            )
        return "\n\n".join(sections)

    def _try_llm(
        self,
        question: str,
        ctx: Dict[str, Any],
        analysis: Dict[str, Any],
        matched_dtcs: List[Dict[str, Any]],
        matched_guides: List[Dict[str, Any]],
        past_cases: List[Dict[str, Any]],
    ) -> Optional[str]:
        """OpenAI-uyumlu (/v1/chat/completions) veya Ollama (/api/chat) uç noktasına istek atar."""
        system_msg = (
            "Sen SEYFİ USTA'sın: EFE MOTO için çalışan uzman motosiklet ECU & ABS teşhis mühendisisin. "
            "Türkçe konuş. Yalnızca sağlanan gerçek ECU/ABS verilerini, NRC kodlarını ve bilgi bankasını kullan; "
            "asla ölçülmemiş veri veya doğrulanmamış üretici Seed-Key algoritması uydurma. "
            "Adım adım, güvenli, ölçüm temelli teşhis öner."
        )
        grounded_context = json.dumps(
            {
                "vehicle": ctx.get("vehicle"),
                "transport": ctx.get("transport"),
                "live_data": ctx.get("live_data"),
                "engine_dtcs": ctx.get("engine_dtcs"),
                "abs_profile": ctx.get("abs_profile"),
                "abs_dtcs": ctx.get("abs_dtcs"),
                "last_seed": ctx.get("last_seed"),
                "root_cause_analysis": analysis,
                "kb_dtcs": matched_dtcs[:4],
                "kb_guides": matched_guides[:2],
                "workshop_past_cases": past_cases[:2],
            },
            ensure_ascii=False,
        )[:7000]

        messages = [{"role": "system", "content": system_msg}]
        messages.extend(self.history[-6:])
        messages.append(
            {
                "role": "user",
                "content": f"GERÇEK TEŞHİS BAĞLAMI:\n{grounded_context}\n\nUSTANIN SORUSU:\n{question}",
            }
        )

        body = json.dumps({"model": self.llm_model, "messages": messages, "stream": False}).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        if self.llm_api_key:
            headers["Authorization"] = f"Bearer {self.llm_api_key}"
        req = urllib.request.Request(self.llm_endpoint, data=body, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                parsed = json.loads(resp.read().decode("utf-8", errors="ignore"))
                # OpenAI formatı
                if "choices" in parsed and parsed["choices"]:
                    return str(parsed["choices"][0]["message"]["content"]).strip()
                # Ollama /api/chat formatı
                if "message" in parsed and isinstance(parsed["message"], dict):
                    return str(parsed["message"].get("content", "")).strip()
        except (urllib.error.URLError, TimeoutError, ValueError, KeyError):
            return None
        return None

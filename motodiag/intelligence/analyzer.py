# -*- coding: utf-8 -*-
"""Çoklu Sensör Füzyonu, Canlı Trend Hafızası ve Kök Neden Korelasyon Motoru.

Motor ECU + ABS ECU verilerini tekil eşikler yerine çapraz fiziksel ilişkilerle
değerlendirerek gerçek bir baş teknisyen gibi kök neden bulur.
"""
from __future__ import annotations

import math
import statistics
import time
from collections import deque
from dataclasses import dataclass
from typing import Any, Deque, Dict, List, Optional, Set, Tuple

from .knowledge_base import MotoKnowledgeBase


class TelemetryTrendBuffer:
    """Son N canlı ölçüm karesini tutup min/max/ortalama/dalgalanma trendi çıkarır."""

    def __init__(self, maxlen: int = 300):
        self._samples: Deque[Tuple[float, Dict[str, float]]] = deque(maxlen=maxlen)

    def push(self, data: Dict[str, Any]) -> None:
        cleaned: Dict[str, float] = {}
        for k, v in (data or {}).items():
            try:
                num = float(v)
                if math.isfinite(num):
                    cleaned[k] = num
            except (TypeError, ValueError):
                continue
        if cleaned:
            self._samples.append((time.time(), cleaned))

    def clear(self) -> None:
        self._samples.clear()

    def count(self) -> int:
        return len(self._samples)

    def latest(self) -> Dict[str, float]:
        if not self._samples:
            return {}
        merged: Dict[str, float] = {}
        for _ts, snap in self._samples:
            merged.update(snap)
        return merged

    def summary(self, window_seconds: float = 120.0) -> Dict[str, Dict[str, float]]:
        now = time.time()
        buckets: Dict[str, List[float]] = {}
        for ts, snap in self._samples:
            if now - ts <= window_seconds:
                for k, v in snap.items():
                    buckets.setdefault(k, []).append(v)

        out: Dict[str, Dict[str, float]] = {}
        for k, vals in buckets.items():
            if not vals:
                continue
            avg = sum(vals) / len(vals)
            std = statistics.pstdev(vals) if len(vals) >= 2 else 0.0
            out[k] = {
                "current": round(vals[-1], 2),
                "min": round(min(vals), 2),
                "max": round(max(vals), 2),
                "avg": round(avg, 2),
                "spread": round(max(vals) - min(vals), 2),
                "std": round(std, 2),
                "samples": len(vals),
            }
        return out


@dataclass
class RootCauseFinding:
    severity: str  # critical, warning, info
    category: str  # abs, electrical, fuel_air, ignition, thermal, network, sensor_fusion
    title: str
    explanation: str
    evidence: List[str]
    recommended_checks: List[str]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "severity": self.severity,
            "category": self.category,
            "title": self.title,
            "explanation": self.explanation,
            "evidence": self.evidence,
            "recommended_checks": self.recommended_checks,
        }


class DiagnosticIntelligenceEngine:
    """Motor + ABS DTC'leri, canlı sensörler, trendler ve Freeze Frame için kök neden analiz motoru."""

    SHARED_5V_CODES = {"P0107", "P0108", "P0112", "P0113", "P0122", "P0123", "P0192", "P0193", "P2135"}
    ABS_WHEEL_CODES = {"C0031", "C0032", "C0034", "C0035", "C0037", "C0040", "C0045", "11", "12", "42"}
    ABS_HYDRAULIC_CODES = {"C0010", "C0011", "C0014", "C0015", "C0020", "C1100"}
    NETWORK_CODES = {"U0100", "U0121", "U0125", "U0155", "P1600", "P1601"}

    def __init__(self, kb: Optional[MotoKnowledgeBase] = None):
        self.kb = kb or MotoKnowledgeBase()
        self.trends = TelemetryTrendBuffer(maxlen=300)

    @staticmethod
    def _num(data: Dict[str, Any], *keys: str) -> Optional[float]:
        for k in keys:
            if k in data and data[k] is not None:
                try:
                    v = float(data[k])
                    if math.isfinite(v):
                        return v
                except (TypeError, ValueError):
                    continue
        return None

    def analyze(
        self,
        engine_dtcs: Optional[List[str]] = None,
        abs_dtcs: Optional[List[str]] = None,
        live_data: Optional[Dict[str, Any]] = None,
        freeze_frame: Optional[Dict[str, Any]] = None,
        trend_summary: Optional[Dict[str, Dict[str, float]]] = None,
    ) -> Dict[str, Any]:
        e_codes: Set[str] = {str(c).strip().upper().split("-")[0].split(" ")[0] for c in (engine_dtcs or []) if str(c).strip()}
        a_codes: Set[str] = {str(c).strip().upper().split("-")[0].split(" ")[0] for c in (abs_dtcs or []) if str(c).strip()}
        all_codes = e_codes | a_codes
        live = dict(live_data or {})
        trends = trend_summary if trend_summary is not None else self.trends.summary()
        ff = dict(freeze_frame or {})

        findings: List[RootCauseFinding] = []
        risk_points = 0
        risk_breakdown: List[str] = []

        # ---- 1) Ortak 5V Sensör Referans / Şase Korelasyonu ----
        five_v_hits = sorted(all_codes & self.SHARED_5V_CODES)
        if len(five_v_hits) >= 2:
            risk_points += 30
            risk_breakdown.append(f"+30 Ortak 5V sensör hattı çakışması ({', '.join(five_v_hits)})")
            findings.append(
                RootCauseFinding(
                    severity="critical",
                    category="electrical",
                    title="Ortak 5V Sensör Besleme / Şase Hattı Şüphesi",
                    explanation=(
                        f"Aynı anda birden fazla 5V sensör kodu ({', '.join(five_v_hits)}) oluşmuş. "
                        "Bu sensörlerin hepsinin birden bozulması düşük ihtimaldir; asıl kök neden ortak 5V referans hattı, "
                        "sensör şasesi veya sensörlerden birinin 5V hattını şaseye çekmesidir."
                    ),
                    evidence=[f"Birlikte gelen kodlar: {', '.join(five_v_hits)}"],
                    recommended_checks=[
                        "Tek tek parça değiştirmeyin! Kontak açıkken MAP/TPS 5V referans pinini ölçün.",
                        "5V hattı 0V'a çöküyorsa sensör soketlerini sırayla çekip hangi sensör çekilince 5V geri geliyor bakın.",
                        "ECU sensör şase pininin akü eksisine direncini (<0.5 Ohm) doğrulayın.",
                    ],
                )
            )

        # ---- 2) ABS İletişim / Güç Beslemesi Kök Neden Korelasyonu ----
        abs_power_trigger = ("U0121" in all_codes) or ("C1200" in all_codes) or (
            bool(all_codes & self.ABS_HYDRAULIC_CODES) and bool(all_codes & {"P0560", "P0562", "P0563", "46"})
        )
        if abs_power_trigger:
            risk_points += 35
            risk_breakdown.append("+35 ABS güç/CAN hattı veya voltaj kaynaklı devre dışı kalma")
            findings.append(
                RootCauseFinding(
                    severity="critical",
                    category="abs",
                    title="ABS Besleme / Şarj Voltajı veya CAN Hattı Kök Nedeni",
                    explanation=(
                        "ABS iletişim kaybı veya hidrolik valf/pompa arızası voltaj/ağ belirtileriyle çakışıyor. "
                        "ABS beynini arızalı ilan etmeden önce besleme sigortaları, şase ve şarj voltajı doğrulanmalıdır."
                    ),
                    evidence=[f"İlgili kodlar: {', '.join(sorted(all_codes & (self.ABS_HYDRAULIC_CODES | self.NETWORK_CODES | {'C1200', 'P0560', 'P0562', 'P0563', '46'})) )}"],
                    recommended_checks=[
                        "ABS sürekli 12V, kontak 12V ve ana şase pinlerini yük altında ölçün.",
                        "Motor çalışırken şarj voltajının 13.8-14.5V aralığında olduğunu teyit edin (>15V ise konjektör ABS'yi koruma moduna alır).",
                        "Kontak kapalı akü sökülüyken CAN-H / CAN-L direncini (~60 Ohm) ölçün.",
                    ],
                )
            )

        # ---- 3) ABS Tekerlek Hız Sensörü Analizi ----
        wheel_hits = sorted(all_codes & self.ABS_WHEEL_CODES)
        if wheel_hits:
            risk_points += 25
            risk_breakdown.append(f"+25 ABS tekerlek hız sensörü kodu ({', '.join(wheel_hits)})")
            findings.append(
                RootCauseFinding(
                    severity="warning",
                    category="abs",
                    title="ABS Tekerlek Hız Sensörü / Okuyucu Halka Arızası",
                    explanation=(
                        f"ABS sistemi tekerlek hız sinyali hatası ({', '.join(wheel_hits)}) kaydetmiş. "
                        "Motosikletlerde bu kodların büyük bölümü lastik değişimi sonrası ezilen kablo, yamulan tone ring "
                        "veya hava aralığının açılmasından kaynaklanır."
                    ),
                    evidence=[f"ABS hız kodları: {', '.join(wheel_hits)}"],
                    recommended_checks=[
                        "Sensör-halka hava aralığını (genelde 0.5-1.5 mm) sentil ile ölçün.",
                        "Okuyucu halkada eğilme, kırık diş veya metal talaşı kontrolü yapın.",
                        "Tekerleği sehpada çevirirken ABS canlı hız verisini izleyin.",
                    ],
                )
            )

        # ---- 4) Yakıt / Hava Karışım Üçgeni (STFT + LTFT + MAP + O2 + P0171/P0172) ----
        stft = self._num(live, "stft")
        ltft = self._num(live, "ltft")
        map_kpa = self._num(live, "map")
        rpm = self._num(live, "rpm")
        tps = self._num(live, "tps")
        total_trim = (stft or 0.0) + (ltft or 0.0) if (stft is not None or ltft is not None) else None

        if "P0171" in all_codes or (total_trim is not None and total_trim > 18.0):
            risk_points += 20
            risk_breakdown.append("+20 Fakir karışım / pozitif yakıt düzeltmesi")
            ev = []
            if "P0171" in all_codes:
                ev.append("DTC: P0171 (Sistem fakir)")
            if stft is not None:
                ev.append(f"STFT = {stft:+.1f}%")
            if ltft is not None:
                ev.append(f"LTFT = {ltft:+.1f}%")
            if map_kpa is not None:
                ev.append(f"MAP = {map_kpa:.1f} kPa")
            if rpm is not None and rpm < 2200 and map_kpa is not None and map_kpa > 52:
                hypo = "Rölantide yüksek MAP + yüksek pozitif trim → EMME / VAKUM KAÇAĞI ihtimali çok yüksek."
            else:
                hypo = "Karışım fakir: emme vakum kaçağı, düşük yakıt basıncı veya kirli enjektör olasılığı."
            findings.append(
                RootCauseFinding(
                    severity="warning",
                    category="fuel_air",
                    title="Fakir Karışım (Hava/Yakıt Dengesizliği)",
                    explanation=hypo,
                    evidence=ev,
                    recommended_checks=[
                        "Rölantide ve 3500 RPM sabit devirde STFT'yi karşılaştırın: devirle düzeliyorsa vakum kaçağı, artıyorsa yakıt basıncı/enjektör zayıftır.",
                        "Emme manifoldu lastiği, kelepçeler ve vakum hortumlarında çatlak arayın.",
                        "Yakıt pompası basıncını manometre ile ölçün.",
                    ],
                )
            )
        elif "P0172" in all_codes or (total_trim is not None and total_trim < -18.0):
            risk_points += 20
            risk_breakdown.append("+20 Zengin karışım / negatif yakıt düzeltmesi")
            findings.append(
                RootCauseFinding(
                    severity="warning",
                    category="fuel_air",
                    title="Zengin Karışım Eğilimi",
                    explanation="ECU yakıtı kısıyor. Tıkalı hava filtresi, sızdıran enjektör veya soğuk okuyan ECT sensörü kontrol edilmeli.",
                    evidence=[f"Toplam yakıt trimi: {total_trim:+.1f}%" if total_trim is not None else "DTC: P0172"],
                    recommended_checks=["Hava filtresini kontrol edin", "ECT değerinin gerçek motor sıcaklığıyla uyumlu olduğunu doğrulayın", "Enjektör sızdırmazlık ve yakıt basıncı testi yapın"],
                )
            )

        # ---- 5) Çapraz Sensör Tutarlılık Testleri (Sensor Fusion) ----
        coolant = self._num(live, "coolant", "temp")
        iat = self._num(live, "iat")
        volt = self._num(live, "voltage", "volt")

        # 5a) Motor kapalı (KOEO) MAP barometrik kontrol
        if rpm is not None and rpm == 0 and map_kpa is not None and not (82.0 <= map_kpa <= 107.0):
            risk_points += 15
            risk_breakdown.append(f"+15 Motor kapalıyken MAP barometrik dışı ({map_kpa:.0f} kPa)")
            findings.append(
                RootCauseFinding(
                    severity="warning",
                    category="sensor_fusion",
                    title="KOEO MAP Sensörü Barometrik Sapma",
                    explanation=(
                        f"Motor duruyorken (0 RPM) emme basıncı atmosfer basıncına (~90-102 kPa) yakın olmalıdır; "
                        f"ancak ECU {map_kpa:.1f} kPa bildiriyor. MAP sensörü, 5V referansı veya şasesi sapmış olabilir."
                    ),
                    evidence=[f"RPM = 0", f"MAP = {map_kpa:.1f} kPa"],
                    recommended_checks=["MAP sensörü soketini ve 5V/şase pinlerini ölçün"],
                )
            )

        # 5b) Hararet & Termal Koruma
        if coolant is not None:
            if coolant >= 112.0:
                risk_points += 40
                risk_breakdown.append(f"+40 KRİTİK HARARET ({coolant:.1f} °C)")
                findings.append(
                    RootCauseFinding(
                        severity="critical",
                        category="thermal",
                        title=f"KRİTİK HARARET ({coolant:.1f} °C)",
                        explanation="Motor tehlikeli sıcaklık sınırında. Contaya ve silindire zarar vermemek için motoru zorlamayın.",
                        evidence=[f"ECT = {coolant:.1f} °C"],
                        recommended_checks=["Radyatör fanı devreye giriyor mu kontrol edin", "Soğutma sıvısı seviyesi, termostat ve su pompasını inceleyin"],
                    )
                )
            elif coolant >= 103.0:
                risk_points += 20
                risk_breakdown.append(f"+20 Yüksek motor sıcaklığı ({coolant:.1f} °C)")
                findings.append(
                    RootCauseFinding(
                        severity="warning",
                        category="thermal",
                        title=f"Yüksek Motor Sıcaklığı ({coolant:.1f} °C)",
                        explanation="Soğutma sıcaklığı yüksek seyrediyor; fan rölesi ve termostat açma sıcaklığı doğrulanmalı.",
                        evidence=[f"ECT = {coolant:.1f} °C"],
                        recommended_checks=["Fan açma sıcaklığını ve soğutma sıvısını kontrol edin"],
                    )
                )

        # 5c) Akü & Şarj Eğrisi Profili
        if volt is not None:
            if volt > 15.0:
                risk_points += 35
                risk_breakdown.append(f"+35 AŞIRI ŞARJ VOLTAJI ({volt:.2f} V)")
                findings.append(
                    RootCauseFinding(
                        severity="critical",
                        category="electrical",
                        title=f"Aşırı Şarj Voltajı ({volt:.2f} V) — Konjektör Riski!",
                        explanation="15V üzeri şarj gerilimi aküyü kaynatır ve Motor ECU + ABS kontrol ünitesine kalıcı hasar verebilir.",
                        evidence=[f"Voltaj = {volt:.2f} V"],
                        recommended_checks=["Motosikleti yüksek devirde çalıştırmayın", "Konjektör/regülatörü ve akü bağlantılarını hemen test edin"],
                    )
                )
            elif rpm is not None and rpm >= 2000 and volt < 13.1:
                risk_points += 25
                risk_breakdown.append(f"+25 Devirde şarj yetersiz ({volt:.2f} V @ {int(rpm)} RPM)")
                findings.append(
                    RootCauseFinding(
                        severity="warning",
                        category="electrical",
                        title="Şarj Sistemi Yetersiz (Stator / Konjektör Şüphesi)",
                        explanation=f"Motor {int(rpm)} RPM'de çalışırken voltaj {volt:.2f} V kalmış (beklenen ~13.8-14.5V).",
                        evidence=[f"RPM = {int(rpm)}", f"Voltaj = {volt:.2f} V"],
                        recommended_checks=["Stator 3 faz AC çıkışını ve sargı şase kaçağını ölçün", "Konjektör soketlerinde erime/oksitlenme kontrolü yapın"],
                    )
                )
            elif 0 < volt < 11.8:
                risk_points += 20
                risk_breakdown.append(f"+20 Düşük akü voltajı ({volt:.2f} V)")
                findings.append(
                    RootCauseFinding(
                        severity="warning",
                        category="electrical",
                        title=f"Düşük Akü / Besleme Voltajı ({volt:.2f} V)",
                        explanation="Düşük besleme voltajı hem ABS sisteminin hem de sensör okumalarının hatalı kod üretmesine neden olabilir.",
                        evidence=[f"Voltaj = {volt:.2f} V"],
                        recommended_checks=["Aküyü şarj edip yük testine sokun", "Kutup başı ve şase bağlantısını sıkılaştırın"],
                    )
                )

        # 5d) Trend Tabanlı Rölanti Dalgalanması Kontrolü
        rpm_trend = trends.get("rpm")
        tps_trend = trends.get("tps")
        if (
            rpm_trend
            and rpm_trend.get("samples", 0) >= 8
            and 800 <= rpm_trend["avg"] <= 2200
            and rpm_trend["std"] > 140
            and (not tps_trend or tps_trend["spread"] < 2.0)
        ):
            risk_points += 15
            risk_breakdown.append(f"+15 Rölanti kararsızlığı (std={rpm_trend['std']:.0f} RPM)")
            findings.append(
                RootCauseFinding(
                    severity="warning",
                    category="sensor_fusion",
                    title="Canlı Trend: Rölanti Dalgalanması Tespit Edildi",
                    explanation=(
                        f"Gaz kelebeği sabitken son kayıtlarda devir {rpm_trend['min']:.0f}–{rpm_trend['max']:.0f} RPM "
                        f"arasında dalgalanıyor (sapma ±{rpm_trend['std']:.0f} RPM)."
                    ),
                    evidence=[f"RPM min/max = {rpm_trend['min']:.0f}/{rpm_trend['max']:.0f}", f"TPS değişimi = {tps_trend['spread']:.1f}%" if tps_trend else "Sabit gaz"],
                    recommended_checks=["ISC/rölanti valfi ve kelebek temizliğini yapın", "Vakum kaçağı ve buji ateşleme istikrarını kontrol edin"],
                )
            )

        # 5e) Tekil bilinen DTC'lerin ayrıntılı uzman yorumları (üstteki gruplara girmeyenler)
        for code in sorted(all_codes):
            entry = self.kb.lookup_dtc(code)
            if entry and not any(code in " ".join(f.evidence) for f in findings):
                risk_points += 15
                risk_breakdown.append(f"+15 Kayıtlı kod ({code})")
                findings.append(
                    RootCauseFinding(
                        severity="warning" if entry.get("system") == "abs" else "info",
                        category=str(entry.get("system", "engine")),
                        title=f"{code} — {entry['title']}",
                        explanation="Kayıtlı arıza kodu tek başına parça değişimini kanıtlamaz; besleme, şase ve canlı veri ile doğrulanmalıdır.",
                        evidence=[f"DTC: {code}"],
                        recommended_checks=list(entry.get("checks", []))[:3],
                    )
                )

        # ---- 6) Freeze Frame özeti ----
        ff_summary = ""
        if ff:
            parts = [f"{k}={v}" for k, v in ff.items()]
            ff_summary = "Arıza oluştuğu andaki Freeze Frame: " + ", ".join(parts)

        risk_score = min(100, max(0, risk_points))
        return {
            "risk_score": risk_score,
            "risk_level": "KRİTİK" if risk_score >= 60 else ("DİKKAT" if risk_score >= 30 else "İYİ"),
            "risk_breakdown": risk_breakdown,
            "findings": [f.to_dict() for f in findings],
            "freeze_frame": ff,
            "freeze_frame_summary": ff_summary,
            "trend_summary": trends,
        }

# -*- coding: utf-8 -*-
"""SQLite Atölye Hafızası — Araç Geçmişi, ABS Seed-Key Kasası, Çözülen Vakalar ve HTML Rapor."""
from __future__ import annotations

import html
import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional


class WorkshopDatabase:
    """Kalıcı servis kayıtları, ABS profilleri, Seed-Key kayıtları ve çözülen arıza vakaları."""

    def __init__(self, db_path: Optional[Path] = None):
        self.db_path = Path(db_path) if db_path else Path("motodiag_workshop.db")
        self._lock = threading.RLock()
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS scan_sessions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    customer TEXT DEFAULT '',
                    plate TEXT DEFAULT '',
                    vin TEXT DEFAULT '',
                    brand TEXT DEFAULT '',
                    model TEXT DEFAULT '',
                    year INTEGER DEFAULT 0,
                    complaint TEXT DEFAULT '',
                    transport TEXT DEFAULT '',
                    risk_score INTEGER DEFAULT 0,
                    engine_dtcs_json TEXT DEFAULT '[]',
                    abs_dtcs_json TEXT DEFAULT '[]',
                    freeze_frame_json TEXT DEFAULT '{}',
                    live_summary_json TEXT DEFAULT '{}',
                    findings_json TEXT DEFAULT '[]'
                );

                CREATE TABLE IF NOT EXISTS abs_seed_key_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    plate TEXT DEFAULT '',
                    brand TEXT DEFAULT '',
                    model TEXT DEFAULT '',
                    tx_id TEXT NOT NULL,
                    rx_id TEXT NOT NULL,
                    vendor TEXT DEFAULT '',
                    part_number TEXT DEFAULT '',
                    security_level TEXT NOT NULL,
                    seed_hex TEXT NOT NULL,
                    key_hex TEXT DEFAULT '',
                    provider TEXT DEFAULT '',
                    unlocked INTEGER DEFAULT 0,
                    nrc TEXT DEFAULT '',
                    source TEXT DEFAULT 'workbench'
                );

                CREATE TABLE IF NOT EXISTS repair_cases (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    brand TEXT DEFAULT '',
                    model TEXT DEFAULT '',
                    year INTEGER DEFAULT 0,
                    dtcs TEXT DEFAULT '',
                    symptom TEXT NOT NULL,
                    root_cause TEXT NOT NULL,
                    solution TEXT NOT NULL,
                    notes TEXT DEFAULT ''
                );

                CREATE TABLE IF NOT EXISTS abs_profiles (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    updated_at TEXT NOT NULL,
                    name TEXT NOT NULL,
                    brand TEXT DEFAULT '',
                    model TEXT DEFAULT '',
                    tx_id TEXT NOT NULL,
                    rx_id TEXT NOT NULL,
                    extended INTEGER DEFAULT 0,
                    bitrate INTEGER DEFAULT 500000,
                    vendor TEXT DEFAULT '',
                    profile_json TEXT NOT NULL
                );
                """
            )

    def save_scan_session(self, payload: Dict[str, Any]) -> int:
        now = time.strftime("%Y-%m-%d %H:%M:%S")
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO scan_sessions (
                    created_at, customer, plate, vin, brand, model, year, complaint,
                    transport, risk_score, engine_dtcs_json, abs_dtcs_json,
                    freeze_frame_json, live_summary_json, findings_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    now,
                    str(payload.get("customer", "")),
                    str(payload.get("plate", "")),
                    str(payload.get("vin", "")),
                    str(payload.get("brand", "")),
                    str(payload.get("model", "")),
                    int(payload.get("year") or 0),
                    str(payload.get("complaint", "")),
                    str(payload.get("transport", "")),
                    int(payload.get("risk_score") or 0),
                    json.dumps(payload.get("engine_dtcs") or [], ensure_ascii=False),
                    json.dumps(payload.get("abs_dtcs") or [], ensure_ascii=False),
                    json.dumps(payload.get("freeze_frame") or {}, ensure_ascii=False),
                    json.dumps(payload.get("live_summary") or {}, ensure_ascii=False),
                    json.dumps(payload.get("findings") or [], ensure_ascii=False),
                ),
            )
            return int(cur.lastrowid)

    def list_scan_sessions(self, plate_or_vin: str = "", limit: int = 25) -> List[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            if plate_or_vin.strip():
                like = f"%{plate_or_vin.strip()}%"
                rows = conn.execute(
                    """
                    SELECT * FROM scan_sessions
                    WHERE plate LIKE ? OR vin LIKE ? OR customer LIKE ?
                    ORDER BY id DESC LIMIT ?
                    """,
                    (like, like, like, int(limit)),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM scan_sessions ORDER BY id DESC LIMIT ?", (int(limit),)
                ).fetchall()
        out = []
        for r in rows:
            out.append(
                {
                    "id": r["id"],
                    "created_at": r["created_at"],
                    "customer": r["customer"],
                    "plate": r["plate"],
                    "vin": r["vin"],
                    "brand": r["brand"],
                    "model": r["model"],
                    "year": r["year"],
                    "complaint": r["complaint"],
                    "transport": r["transport"],
                    "risk_score": r["risk_score"],
                    "engine_dtcs": json.loads(r["engine_dtcs_json"] or "[]"),
                    "abs_dtcs": json.loads(r["abs_dtcs_json"] or "[]"),
                    "freeze_frame": json.loads(r["freeze_frame_json"] or "{}"),
                    "live_summary": json.loads(r["live_summary_json"] or "{}"),
                    "findings": json.loads(r["findings_json"] or "[]"),
                }
            )
        return out

    def log_seed_key(self, record: Dict[str, Any]) -> int:
        now = time.strftime("%Y-%m-%d %H:%M:%S")
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO abs_seed_key_log (
                    created_at, plate, brand, model, tx_id, rx_id, vendor, part_number,
                    security_level, seed_hex, key_hex, provider, unlocked, nrc, source
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    now,
                    str(record.get("plate", "")),
                    str(record.get("brand", "")),
                    str(record.get("model", "")),
                    str(record.get("tx_id", "")),
                    str(record.get("rx_id", "")),
                    str(record.get("vendor", "")),
                    str(record.get("part_number", "")),
                    str(record.get("security_level", "")),
                    str(record.get("seed_hex", "")),
                    str(record.get("key_hex", "")),
                    str(record.get("provider", "")),
                    1 if record.get("unlocked") else 0,
                    str(record.get("nrc", "")),
                    str(record.get("source", "workbench")),
                ),
            )
            return int(cur.lastrowid)

    def list_seed_key_logs(self, limit: int = 50) -> List[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM abs_seed_key_log ORDER BY id DESC LIMIT ?", (int(limit),)
            ).fetchall()
        return [dict(r) for r in rows]

    def save_repair_case(
        self,
        symptom: str,
        root_cause: str,
        solution: str,
        brand: str = "",
        model: str = "",
        year: int = 0,
        dtcs: str = "",
        notes: str = "",
    ) -> int:
        now = time.strftime("%Y-%m-%d %H:%M:%S")
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO repair_cases (created_at, brand, model, year, dtcs, symptom, root_cause, solution, notes)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (now, brand, model, int(year or 0), dtcs.upper(), symptom, root_cause, solution, notes),
            )
            return int(cur.lastrowid)

    def search_repair_cases(self, query: str = "", limit: int = 10) -> List[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            if not query.strip():
                rows = conn.execute(
                    "SELECT * FROM repair_cases ORDER BY id DESC LIMIT ?", (int(limit),)
                ).fetchall()
                return [dict(r) for r in rows]
            terms = [t for t in query.upper().split() if len(t) >= 2]
            rows = conn.execute("SELECT * FROM repair_cases ORDER BY id DESC LIMIT 200").fetchall()
            scored = []
            for r in rows:
                hay = f"{r['brand']} {r['model']} {r['dtcs']} {r['symptom']} {r['root_cause']} {r['solution']}".upper()
                hits = sum(1 for t in terms if t in hay)
                if hits > 0:
                    scored.append((hits, dict(r)))
            scored.sort(key=lambda x: x[0], reverse=True)
            return [item for _h, item in scored[: int(limit)]]

    def save_abs_profile(self, name: str, tx_id: str, rx_id: str, profile: Dict[str, Any]) -> int:
        now = time.strftime("%Y-%m-%d %H:%M:%S")
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO abs_profiles (updated_at, name, brand, model, tx_id, rx_id, extended, bitrate, vendor, profile_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    now,
                    name,
                    str(profile.get("brand", "")),
                    str(profile.get("model", "")),
                    tx_id,
                    rx_id,
                    1 if profile.get("extended") else 0,
                    int(profile.get("bitrate") or 500000),
                    str(profile.get("vendor", "")),
                    json.dumps(profile, ensure_ascii=False),
                ),
            )
            return int(cur.lastrowid)

    def list_abs_profiles(self, limit: int = 30) -> List[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM abs_profiles ORDER BY id DESC LIMIT ?", (int(limit),)
            ).fetchall()
        out = []
        for r in rows:
            item = dict(r)
            item["profile"] = json.loads(item.pop("profile_json", "{}") or "{}")
            out.append(item)
        return out

    def render_html_report(self, session: Dict[str, Any]) -> str:
        """Yazdırılabilir profesyonel EFE MOTO / MOTO DIAG PRO HTML servis raporu üretir."""
        esc = lambda v: html.escape(str(v or "—"))
        e_dtcs = session.get("engine_dtcs") or []
        a_dtcs = session.get("abs_dtcs") or []
        findings = session.get("findings") or []
        live = session.get("live_summary") or {}
        ff = session.get("freeze_frame") or {}

        findings_html = "".join(
            f"<div class='card'><b>[{esc(f.get('severity','').upper())}] {esc(f.get('title'))}</b>"
            f"<p>{esc(f.get('explanation'))}</p>"
            f"<ul>{''.join(f'<li>{esc(c)}</li>' for c in (f.get('recommended_checks') or []))}</ul></div>"
            for f in findings
        ) or "<p>Kritik kök neden uyarısı bulunmadı.</p>"

        live_rows = "".join(
            f"<tr><td>{esc(k)}</td><td>{esc(v)}</td></tr>" for k, v in live.items()
        ) or "<tr><td colspan='2'>Canlı veri kaydedilmedi</td></tr>"

        ff_rows = "".join(
            f"<tr><td>{esc(k)}</td><td>{esc(v)}</td></tr>" for k, v in ff.items()
        ) or "<tr><td colspan='2'>Freeze Frame kaydı yok</td></tr>"

        return f"""<!DOCTYPE html><html lang="tr"><head><meta charset="UTF-8">
<title>MOTO DIAG PRO — Servis Teşhis Raporu</title>
<style>
body{{font-family:Segoe UI,Arial,sans-serif;background:#f4f7fb;color:#111827;margin:24px}}
.sheet{{max-width:920px;margin:0 auto;background:#fff;padding:28px;border-radius:10px;box-shadow:0 4px 20px rgba(0,0,0,.08)}}
h1{{margin:0;color:#0f172a;border-bottom:3px solid #e11d48;padding-bottom:10px}}
.meta{{display:grid;grid-template-columns:repeat(3,1fr);gap:10px;margin:16px 0;background:#f8fafc;padding:12px;border-radius:8px}}
.card{{border-left:4px solid #0284c7;background:#f0f9ff;padding:10px 14px;margin:10px 0;border-radius:4px}}
table{{width:100%;border-collapse:collapse;margin-top:8px}}
th,td{{border:1px solid #cbd5e1;padding:6px 10px;text-align:left;font-size:13px}}
th{{background:#0f172a;color:#fff}}
@media print{{body{{background:#fff;margin:0}}.sheet{{box-shadow:none}}}}
</style></head><body><div class="sheet">
<h1>MOTO DIAG PRO · EFE MOTO SERVİS TEŞHİS RAPORU</h1>
<div class="meta">
<div><b>Tarih:</b> {esc(session.get('created_at') or time.strftime('%Y-%m-%d %H:%M:%S'))}</div>
<div><b>Müşteri:</b> {esc(session.get('customer'))}</div>
<div><b>Plaka / VIN:</b> {esc(session.get('plate'))} / {esc(session.get('vin'))}</div>
<div><b>Motosiklet:</b> {esc(session.get('brand'))} {esc(session.get('model'))} ({esc(session.get('year'))})</div>
<div><b>Bağlantı:</b> {esc(session.get('transport'))}</div>
<div><b>Risk Skoru:</b> {esc(session.get('risk_score'))} / 100</div>
</div>
<p><b>Müşteri Şikâyeti:</b> {esc(session.get('complaint'))}</p>
<h3>Motor ECU Arıza Kodları</h3><p>{esc(', '.join(map(str, e_dtcs)) if e_dtcs else 'Kayıtlı arıza yok')}</p>
<h3>ABS ECU Arıza Kodları</h3><p>{esc(', '.join(map(str, a_dtcs)) if a_dtcs else 'ABS arıza kodu yok / taranmadı')}</p>
<h3>Akıllı Kök Neden & Uzman Değerlendirmesi</h3>{findings_html}
<h3>Canlı ECU Özeti</h3><table><tr><th>Parametre</th><th>Değer</th></tr>{live_rows}</table>
<h3>Mode 02 Freeze Frame</h3><table><tr><th>Parametre</th><th>Değer</th></tr>{ff_rows}</table>
</div></body></html>"""

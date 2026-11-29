"""Lookup CFMOTO buyers/vehicles data from local spreadsheet.

Expected columns (as in data/cfmoto_buyers.xlsx):
VIN, Покупатель, Номенклатура, Номер двигателя, Телефон
"""
from __future__ import annotations

import logging
import re
from pathlib import Path

logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_FILE = BASE_DIR / "data" / "cfmoto_buyers.xlsx"

_cache: list[dict] | None = None
_cache_mtime: float | None = None


def _norm_phone(v: str | None) -> str:
    s = re.sub(r"\D+", "", str(v or ""))
    if len(s) == 11 and s.startswith("8"):
        s = "7" + s[1:]
    if len(s) == 10:
        s = "7" + s
    return s


def _norm_text(v: str | None) -> str:
    return re.sub(r"\s+", " ", str(v or "").strip().lower())


def _pick(rec: dict, *keys: str) -> str:
    for k in keys:
        if k in rec and str(rec.get(k) or "").strip():
            return str(rec.get(k)).strip()
        for rk, rv in rec.items():
            if str(rk).strip().lower() == k.strip().lower() and str(rv or "").strip():
                return str(rv).strip()
    return ""


def _normalize_rec(rec: dict) -> dict:
    vin = _pick(rec, "VIN", "Vin", "vin")
    client = _pick(rec, "Покупатель", "Клиент", "ФИО", "Client")
    model = _pick(rec, "Номенклатура", "Название Модели", "Модель", "Model")
    engine = _pick(rec, "Номер двигателя", "№Двигателя", "№ двигателя", "Двигатель", "Engine")
    phone = _pick(rec, "Телефон", "Phone", "тел")
    return {
        "vin": vin,
        "client": client,
        "model": model,
        "engine_no": engine,
        "phone": phone,
        "phone_norm": _norm_phone(phone),
        "client_norm": _norm_text(client),
        "model_norm": _norm_text(model),
        "vin_norm": _norm_text(vin),
    }


def _load_rows() -> list[dict]:
    global _cache, _cache_mtime
    try:
        if not DATA_FILE.exists():
            _cache = []
            _cache_mtime = None
            return _cache
        mtime = DATA_FILE.stat().st_mtime
        if _cache is not None and _cache_mtime == mtime:
            return _cache
        rows: list[dict] = []
        try:
            from openpyxl import load_workbook
            wb = load_workbook(DATA_FILE, read_only=True, data_only=True)
            ws = wb.active
            headers: list[str] = []
            for i, row in enumerate(ws.iter_rows(values_only=True)):
                vals = [("" if v is None else str(v)).strip() for v in row]
                if i == 0:
                    headers = [h.strip() for h in vals]
                    continue
                if not any(vals):
                    continue
                rec = {headers[j] if j < len(headers) else f"c{j}": vals[j] for j in range(len(vals))}
                rows.append(_normalize_rec(rec))
            try:
                wb.close()
            except Exception:
                pass
        except Exception:
            import pandas as pd
            df = pd.read_excel(DATA_FILE)
            for _, r in df.iterrows():
                rec = {str(k): ("" if pd.isna(v) else str(v)).strip() for k, v in r.to_dict().items()}
                rows.append(_normalize_rec(rec))
        _cache = rows
        _cache_mtime = mtime
        return _cache
    except Exception as e:
        logger.exception(f"[cfmoto_data] load failed: {e}")
        _cache = []
        _cache_mtime = None
        return _cache


def find_for_booking(b: dict) -> dict | None:
    """Return best matching CFMOTO record for booking dict, or None."""
    rows = _load_rows()
    if not rows:
        return None
    b_vin = _norm_text(b.get("vin"))
    b_phone = _norm_phone(b.get("phone"))
    b_name = _norm_text(b.get("full_name"))
    b_model = _norm_text(b.get("vehicle_model"))

    if b_vin:
        for r in rows:
            if r.get("vin_norm") and r["vin_norm"] == b_vin:
                return dict(r)

    candidates = rows
    if b_phone:
        by_phone = [r for r in rows if r.get("phone_norm") and r["phone_norm"] == b_phone]
        if by_phone:
            candidates = by_phone

    best = None
    best_score = -1
    for r in candidates:
        score = 0
        if b_phone and r.get("phone_norm") == b_phone:
            score += 5
        if b_name and r.get("client_norm"):
            if r["client_norm"] == b_name:
                score += 4
            elif b_name in r["client_norm"] or r["client_norm"] in b_name:
                score += 2
        if b_model and r.get("model_norm"):
            if b_model in r["model_norm"] or r["model_norm"] in b_model:
                score += 3
            else:
                bt = set(b_model.split())
                rt = set(r["model_norm"].split())
                if bt and rt and (bt & rt):
                    score += 1
        if b_vin and r.get("vin_norm") == b_vin:
            score += 10
        if score > best_score:
            best_score = score
            best = r

    if best and best_score > 0:
        return dict(best)
    if b_phone:
        by_phone = [r for r in rows if r.get("phone_norm") == b_phone]
        if len(by_phone) == 1:
            return dict(by_phone[0])
    return None


def apply_to_booking(b: dict) -> dict:
    """Return booking dict enriched with CFMOTO file data for work-order/client display.

    Does not mutate DB. If client not found in buyers file, do not substitute VIN/engine.
    VIN/engine are set by owner manually in booking card when needed.
    """
    info = find_for_booking(b)
    out = dict(b)
    vtext = f"{out.get('vehicle_type') or ''} {out.get('vehicle_model') or (info or {}).get('model') or ''}".lower()
    is_cfmoto = ("cfmoto" in vtext or "cf moto" in vtext or "cf-moto" in vtext)
    out["is_cfmoto"] = is_cfmoto
    out["default_hour_rate"] = 3000 if is_cfmoto else 3700
    if not info:
        out["cfmoto_info"] = None
        return out
    out["cfmoto_info"] = info
    # fill blanks from file: model, client, phone, VIN, engine
    if not (out.get("vehicle_model") or "").strip() and info.get("model"):
        out["vehicle_model"] = info.get("model") or out.get("vehicle_model")
    if not (out.get("full_name") or "").strip() and info.get("client"):
        out["full_name"] = info.get("client") or out.get("full_name")
    if not (out.get("phone") or "").strip() and info.get("phone"):
        out["phone"] = info.get("phone") or out.get("phone")
    if not (out.get("vin") or "").strip() and info.get("vin"):
        out["vin"] = info.get("vin")
    if not (out.get("engine_no") or "").strip() and info.get("engine_no"):
        out["engine_no"] = info.get("engine_no")
    vtext2 = f"{out.get('vehicle_type') or ''} {out.get('vehicle_model') or ''}".lower()
    out["is_cfmoto"] = ("cfmoto" in vtext2 or "cf moto" in vtext2 or "cf-moto" in vtext2)
    out["default_hour_rate"] = 3000 if out.get("is_cfmoto") else 3700
    return out

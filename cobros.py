"""Lee la hoja "Cobros" (Google Sheet "Sales") para saber si cada cliente está al día.

Solo lee. Nunca modifica la hoja.

Regla de LM Sterling: si un cliente le debe dinero a la compañía, primero se cobra.
No se activa ni se trabaja hasta que esté al día.
"""
from __future__ import annotations

import difflib
import json
import re
import unicodedata

from doc_reader import client_key

DEBE = {"atrasado": "Atrasado", "verificar": "Por verificar", "sin fecha": "Sin fecha de pago"}
AL_DIA = {"al dia": "Al día", "pagado": "Pagado", "esta semana": "Paga esta semana"}


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", s.lower()).strip()


def _money(s: str) -> float | None:
    s = re.sub(r"[^\d.]", "", s or "")
    try:
        return float(s) if s else None
    except ValueError:
        return None


def parse_rows(values: list[list[str]]) -> list[dict]:
    """values = filas de la hoja (la primera es el encabezado)."""
    if not values:
        return []
    head = [_norm(h) for h in values[0]]

    def col(*names):
        for n in names:
            if n in head:
                return head.index(n)
        return None

    c_saldo = col("saldo pendiente", "saldo")
    c_prox = col("proximo pago")
    c_monto = col("monto proximo pago")
    c_estado = col("estado")
    c_notas = col("notas")
    c_dias = col("dias para cobrar")
    rows = []
    for r in values[1:]:
        get = lambda i: (r[i].strip() if i is not None and i < len(r) and r[i] else "")  # noqa: E731
        name = get(0)
        if not name or not re.search(r"[A-Za-z]{3,}", name):
            continue
        rows.append({
            "name": name,
            "saldo": _money(get(c_saldo)),
            "proximo": get(c_prox),
            "monto": get(c_monto),
            "estado": _norm(get(c_estado)),
            "notas": get(c_notas),
            "dias": int(get(c_dias)) if re.fullmatch(r"-?\d+", get(c_dias) or "") else None,
        })
    return rows


def _tokens(name: str) -> list[str]:
    return [t for t in client_key(name).split() if len(t) > 1]


def _subset(small: list[str], big: list[str], fuzzy: bool) -> bool:
    for s in small:
        if s in big:
            continue
        if fuzzy and any(difflib.SequenceMatcher(None, s, b).ratio() >= 0.85 for b in big):
            continue
        return False
    return True


def match_rows(rows: list[dict], all_names: list[str]) -> dict[str, list[tuple[dict, bool]]]:
    """Une cada fila de Cobros con un cliente de la Dispute List.

    all_names: TODOS los nombres de la Dispute List (no solo los rojos), para no
    confundir a "Nicolas" (Nicolás Arias) con "Nicholas Baron".
    Devuelve {client_key: [(fila, seguro), ...]}. seguro=False → Angel confirma.
    """
    clients = {client_key(n): _tokens(n) for n in all_names}
    out: dict[str, list[tuple[dict, bool]]] = {}
    for row in rows:
        rt = _tokens(row["name"])
        if not rt:
            continue
        cands = [k for k, ct in clients.items() if ct and (_subset(rt, ct, False) or _subset(ct, rt, False))]
        if not cands:
            cands = [k for k, ct in clients.items() if ct and (_subset(rt, ct, True) or _subset(ct, rt, True))]
        if not cands:
            continue
        sure = len(cands) == 1 and len(rt) >= 2
        for k in cands:
            out.setdefault(k, []).append((row, sure))
    return out


def payment_status(matches: list[tuple[dict, bool]] | None) -> dict:
    """Resume el estado de pago de un cliente."""
    if not matches:
        return {"estado": "no_aparece"}
    owing = [(r, s) for r, s in matches if r["estado"] in DEBE and (r["saldo"] is None or r["saldo"] > 0)]
    sure = all(s for _, s in matches)
    names = sorted({r["name"].strip() for r, _ in matches})
    if owing:
        saldo = sum(r["saldo"] or 0 for r, _ in owing)
        r0 = owing[0][0]
        return {
            "estado": "debe",
            "label": DEBE[r0["estado"]],
            "saldo": saldo or None,
            "proximo": r0["proximo"],
            "nota": "; ".join(r["notas"] for r, _ in owing if r["notas"])[:160],
            "filas": len(owing),
            "en_cobros": ", ".join(names),
            "seguro": sure,
        }
    r0 = matches[0][0]
    return {
        "estado": "al_dia",
        "label": AL_DIA.get(r0["estado"], r0["estado"].capitalize() or "Sin estado"),
        "saldo": r0["saldo"],
        "proximo": r0["proximo"],
        "monto": r0["monto"],
        "nota": (r0["notas"] or "")[:160],
        "en_cobros": ", ".join(names),
        "seguro": sure,
    }


def cobros_summary(rows: list[dict]) -> dict:
    """Todos los clientes de la hoja Cobros (no solo los de la Dispute List), agrupados para cobrar."""
    owe = [r for r in rows if (r["saldo"] or 0) > 0 or r["estado"] in DEBE]
    hoy = [r for r in owe if r["dias"] == 0 and r["estado"] not in ("pagado",)]
    semana = [r for r in owe if r["estado"] == "esta semana" and r not in hoy]
    atrasados = sorted([r for r in owe if r["estado"] == "atrasado"], key=lambda r: r["dias"] if r["dias"] is not None else 0)
    verificar = [r for r in owe if r["estado"] in ("verificar", "sin fecha")]
    return {"hoy": hoy, "semana": semana, "atrasados": atrasados, "verificar": verificar}


def row_text(r: dict) -> str:
    parts = [r["name"].strip()]
    if r.get("monto"):
        parts.append(f"toca {r['monto']}")
    if r.get("saldo"):
        parts.append(f"saldo {money(r['saldo'])}")
    if r.get("proximo"):
        parts.append(f"fecha {r['proximo']}")
    if r.get("dias") is not None and r["dias"] < 0:
        parts.append(f"{-r['dias']} días tarde")
    if r.get("notas"):
        parts.append(f"nota: {r['notas'][:80]}")
    return " · ".join(parts)


def money(v: float | None) -> str:
    if v is None:
        return ""
    return f"${v:,.0f}"


def fetch_rows(sheet_id: str, tab: str, service_account_json: str) -> list[dict]:
    from google.oauth2 import service_account
    from googleapiclient.discovery import build

    creds = service_account.Credentials.from_service_account_info(
        json.loads(service_account_json),
        scopes=["https://www.googleapis.com/auth/spreadsheets.readonly"],
    )
    sheets = build("sheets", "v4", credentials=creds, cache_discovery=False)
    res = sheets.spreadsheets().values().get(spreadsheetId=sheet_id, range=f"{tab}!A1:Z1000").execute()
    return parse_rows(res.get("values", []))

"""Pagos reportados por el AGENTE DE EMAILS (otro agente, aparte).

Contrato: el agente de emails revisa los correos de madrugada y escribe una fila por pago
en una hoja de Google (pestaña "Pagos") con estas columnas:

    Fecha | Cliente | Monto | Método | Estado | Nota

    Fecha   → fecha del pago (como venga en el email)
    Cliente → nombre y apellido del cliente
    Monto   → ej. $250
    Método  → Zelle, Stripe, Tarjeta, Cash App, etc.
    Estado  → "Pagado" o "Fallido"
    Nota    → opcional (ej. "pago automático", "tarjeta rechazada")

Este agente lee esa hoja cada mañana (solo lectura), le avisa a Angel quién pagó y cómo,
quién no pagó, y marca al día a los clientes que pagaron.
"""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata

from cobros import match_rows


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", s.lower()).strip()


def parse_rows(values: list[list[str]]) -> list[dict]:
    if not values:
        return []
    head = [_norm(h) for h in values[0]]

    def col(*names):
        for n in names:
            if n in head:
                return head.index(n)
        return None

    c = {
        "fecha": col("fecha", "date"),
        "cliente": col("cliente", "nombre", "client", "name"),
        "monto": col("monto", "amount"),
        "metodo": col("metodo", "metodo de pago", "method"),
        "estado": col("estado", "status"),
        "nota": col("nota", "notas", "note"),
    }
    out = []
    for r in values[1:]:
        get = lambda k: (r[c[k]].strip() if c[k] is not None and c[k] < len(r) and r[c[k]] else "")  # noqa: E731
        name = get("cliente")
        if not name:
            continue
        est = _norm(get("estado"))
        estado = "fallido" if re.search(r"fall|fail|rechaz|declin|no pag", est) else "pagado"
        row = {"fecha": get("fecha"), "name": name, "monto": get("monto"), "metodo": get("metodo"),
               "estado": estado, "nota": get("nota")}
        row["hash"] = hashlib.sha1("|".join(str(row[k]) for k in
                                            ("fecha", "name", "monto", "metodo", "estado")).lower().encode()).hexdigest()
        out.append(row)
    return out


def attach_clients(rows: list[dict], all_names: list[str]) -> list[dict]:
    """Le pone a cada pago el client_key del cliente de la Dispute List (si se encuentra)."""
    matches = match_rows([{**r} for r in rows], all_names)
    by_hash = {}
    for key, lst in matches.items():
        for row, sure in lst:
            by_hash.setdefault(row["hash"], []).append((key, sure))
    for r in rows:
        cands = by_hash.get(r["hash"], [])
        r["client_key"] = cands[0][0] if len(cands) == 1 else None
        r["seguro"] = len(cands) == 1 and cands[0][1]
    return rows


def fetch_rows(sheet_id: str, tab: str, service_account_json: str) -> list[dict]:
    from google.oauth2 import service_account
    from googleapiclient.discovery import build

    creds = service_account.Credentials.from_service_account_info(
        json.loads(service_account_json),
        scopes=["https://www.googleapis.com/auth/spreadsheets.readonly"],
    )
    sheets = build("sheets", "v4", credentials=creds, cache_discovery=False)
    res = sheets.spreadsheets().values().get(spreadsheetId=sheet_id, range=f"{tab}!A1:Z2000").execute()
    return parse_rows(res.get("values", []))

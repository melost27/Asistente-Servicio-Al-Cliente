"""Decide qué hay que hacer con cada cliente en rojo.

Regla de LM Sterling:
  1. ¿Está al día con nosotros? Si debe dinero → PRIMERO se cobra. No se activa
     ni se trabaja hasta que pague (o Angel confirme que está al día).
  2. Si está al día → se resuelve lo que le falta para activarse
     (IdentityIQ, documentos, etc.) para que la disputer lo pueda trabajar.
"""
from __future__ import annotations

from datetime import date, timedelta

from cobros import match_rows, payment_status
from doc_reader import RED, Entry
from playbook import BY_KEY, CS

CONFIRM_DAYS = 14  # cuánto dura la confirmación de "está al día" que da Angel


def triage(entries: list[Entry], cats_by_key: dict[str, list[str]], cobros_rows: list[dict] | None,
           paid_confirmed: dict[str, str | None], today: date,
           cancel_states: dict[str, str] | None = None) -> tuple[list[dict], list[dict]]:
    """Devuelve (tareas_rojas, trabajandose_pero_deben)."""
    matches = match_rows(cobros_rows, [e.name for e in entries]) if cobros_rows is not None else {}
    items, owing_not_red, seen = [], [], set()
    for e in entries:
        if e.key in seen:
            continue
        seen.add(e.key)
        pay = payment_status(matches.get(e.key)) if cobros_rows is not None else {"estado": "sin_hoja"}
        if e.status != RED:
            if pay.get("estado") == "debe" and e.status:
                owing_not_red.append({"name": e.name, "status": e.status, "payment": pay})
            continue
        cats = list(cats_by_key.get(e.key) or ["sin_motivo"])
        doc_owes = "cobro" in cats
        conf = paid_confirmed.get(e.key)
        confirmed = bool(conf) and date.fromisoformat(conf) >= today - timedelta(days=CONFIRM_DAYS)
        if doc_owes and pay.get("estado") == "al_dia":
            pay = {**pay, "conflicto": "La Dispute List dice que debe, pero Cobros dice que está al día."}
        if (pay.get("estado") == "debe" or doc_owes) and not confirmed:
            cats = ["cobro"] + [c for c in cats if c != "cobro"]
        else:
            cats = [c for c in cats if c != "cobro"] or ["sin_motivo"]
        if confirmed:
            pay = {**pay, "confirmado": conf}
        # Cancelados: la nota de la línea o de Cobros dice "cancelado", o Angel lo marcó.
        cstate = (cancel_states or {}).get(e.key)
        cobros_says = "cancelad" in (pay.get("nota") or "").lower()
        if cstate == "seguir":                      # Luis dijo que se siga trabajando
            cats = [c for c in cats if c != "cancelado"] or ["sin_motivo"]
        elif cstate in ("pendiente", "eliminar") or "cancelado" in cats or cobros_says:
            cats = ["cancelado"] + [c for c in cats if c != "cancelado"]
        items.append({
            "key": e.key, "name": e.name, "categories": cats, "payment": pay,
            "note": e.red_text or e.note, "refresh": e.refresh.isoformat() if e.refresh else None,
        })
    return items, owing_not_red


STEP = {
    "pago_idiq": "activar su IdentityIQ (que pague o actualice la tarjeta)",
    "upgrade_idiq": "subir su plan de IdentityIQ",
    "pago_mfsn": "pagar su MyFreeScoreNow",
    "documentos": "mandar los documentos que faltan",
    "problema_idiq": "confirmar que vea sus puntajes en IdentityIQ",
    "nuevo_negativo": "identificar lo nuevo y armar el listado para la disputer",
    "pausa": "confirmar que quiere seguir y retomarlo",
    "sin_motivo": "averiguar por qué estaba en rojo",
}


def next_step(categories: list[str]) -> str:
    """Qué le falta al cliente después de ponerse al día."""
    rest = [BY_KEY[c] for c in categories[1:] if c in BY_KEY and c != "cobro"]
    if not rest:
        return "nada más: pasarlo a amarillo y mandarle el listado a la disputer"
    cs = [c for c in rest if c.owner == CS]
    if cs:
        return " y ".join(STEP.get(c.key, c.title.lower()) for c in cs)
    return f"{rest[0].title.lower()} (lo ve Luis)"

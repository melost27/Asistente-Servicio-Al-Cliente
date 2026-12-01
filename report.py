"""Arma los mensajes de la mañana y de la tarde (sin depender de Discord)."""
from __future__ import annotations

from datetime import date

from playbook import BY_KEY, CS, CS_ORDER, GHL_STAGE, GHL_STAGE_LISTO, SHORT

DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
         "septiembre", "octubre", "noviembre", "diciembre"]

C_RED, C_YELLOW, C_GREEN, C_GREY = 0xE53935, 0xFBC02D, 0x43A047, 0x607D8B
MAX_ATTEMPTS = 3
BOT_AUTHORS = {"Agente de emails"}  # lo que anotan otros agentes no cuenta como reporte de Angel
IDIQ_KEYS = {"pago_idiq", "upgrade_idiq", "pago_mfsn", "problema_idiq"}

RESULT_LABEL = {
    "no_contesto": "no contestó",
    "mensaje_enviado": "se le mandó mensaje",
    "numero_equivocado": "número equivocado",
    "va_a_resolver": "dijo que lo resuelve",
    "resuelto": "quedó listo (pasa a amarillo)",
    "pago_recibido": "pagó",
    "al_dia_confirmado": "está al día (confirmado)",
    "promesa_pago": "prometió pagar",
    "resultados": "sacó resultados",
    "otro": "nota",
}


def fecha_larga(d: date) -> str:
    return f"{DIAS[d.weekday()]} {d.day} de {MESES[d.month - 1]}"


def days_late(task: dict, today: date) -> int | None:
    if not task.get("refresh"):
        return None
    d = date.fromisoformat(task["refresh"])
    return (today - d).days if d <= today else None


def is_cs(task: dict) -> bool:
    return BY_KEY[task["categories"][0]].owner == CS


def escalated(task: dict) -> bool:
    return task.get("attempts", 0) >= MAX_ATTEMPTS


def in_focus(task: dict, focus: set | None) -> bool:
    """¿El cliente está en una de las categorías que el agente trabaja ahora?"""
    return is_cs(task) and (not focus or task["categories"][0] in focus)


def call_queue(tasks: list[dict], today: date, focus: set | None = None) -> list[dict]:
    """Tareas de servicio al cliente que tocan hoy, de la más urgente a la menos."""
    elig = [
        t for t in tasks
        if in_focus(t, focus) and not escalated(t)
        and (not t.get("follow_up") or t["follow_up"] <= today.isoformat())
    ]

    def prio(t):
        promised = 0 if (t.get("follow_up") and t["follow_up"] <= today.isoformat()) else 1
        # 0: todo lo de IdentityIQ / MyFreeScoreNow (aunque primero haya que cobrar)
        # 1: lo demás que se puede destrabar hoy · 2: "en pausa" y "sin motivo" (hay que investigar)
        if set(t["categories"]) & IDIQ_KEYS:
            tier = 0
        elif t["categories"][0] in ("pausa", "sin_motivo"):
            tier = 2
        else:
            tier = 1
        late = days_late(t, today)
        return (promised, tier, -(late if late is not None else 9999))

    return sorted(elig, key=prio)


def is_paid(t: dict) -> bool:
    """¿Sabemos que está al día? (confirmado por Angel o así sale en Cobros)."""
    p = t.get("payment") or {}
    return bool(p.get("confirmado") or t.get("paid_confirmed")) or (
        p.get("estado") == "al_dia" and t["categories"][0] != "cobro")


def payment_badge(t: dict) -> str:
    """Lo que dice la hoja de Cobros, en pocas palabras."""
    from cobros import money
    p = t.get("payment") or {}
    st = p.get("estado")
    if t["categories"][0] == "cobro":
        if st == "debe":
            txt = f"💰 **debe {money(p.get('saldo'))}**" if p.get("saldo") else "💰 **debe**"
            if not p.get("seguro", True) or p.get("filas", 1) > 1:
                txt += " (confirmar en Cobros)"
            return txt
        return "💰 la línea dice que debe: confirmar monto"
    if p.get("confirmado") or t.get("paid_confirmed"):
        return "💚 al día"
    if st == "al_dia":
        return "💚 al día"
    return "❔ confirmar que esté al día"


def client_line(t: dict, today: date, show_cat: bool = False) -> str:
    parts = [f"**{t['name']}**"]
    late = days_late(t, today)
    if late is not None:
        parts.append(f"{late} día{'s' if late != 1 else ''} en rojo")
    if show_cat:
        parts.append(BY_KEY[t["categories"][0]].title.lower())
    if t.get("note"):
        parts.append(f"_{t['note'][:70]}_")
    parts.append(payment_badge(t))
    if t.get("attempts"):
        parts.append(f"🔁 intento #{t['attempts'] + 1}")
    return "• " + " · ".join(parts)


def morning_report(tasks: list[dict], today: date, daily_calls: int, changes: dict | None = None,
                   focus: set | None = None, show_others: bool = True,
                   owing_worked: list[dict] | None = None, resolved_7d: int | None = None,
                   pending_subs: list[dict] | None = None, refresh_due: list[str] | None = None,
                   payments: list[dict] | None = None, sent_yellow: list[dict] | None = None,
                   sent_green: list[str] | None = None, cobros_all: dict | None = None) -> list[dict]:
    """Reporte corto de la mañana: solo lo de hoy, agrupado por qué hacer."""
    queue = call_queue(tasks, today, focus)
    today_list = queue if daily_calls <= 0 else queue[:daily_calls]
    later = len(queue) - len(today_list)

    blocks = []
    for key in CS_ORDER:
        group = [t for t in today_list if t["categories"][0] == key]
        if not group:
            continue
        cat = BY_KEY[key]
        etapa = GHL_STAGE.get(key)
        listo = GHL_STAGE_LISTO.get(key)
        lines = [f"{cat.emoji} **{cat.title}**: {SHORT.get(key, cat.action)}"
                 + (f" · GHL → «{etapa}»" if etapa else "")
                 + (f" · cuando quede listo, GHL → «{listo}»" if listo else "")]
        lines += [client_line(t, today) for t in group]
        blocks.append("\n".join(lines))
    desc = "\n\n".join(blocks) if blocks else "Hoy no hay nadie en rojo para llamar. 🙌"
    progress = f"🔴 **{len(tasks)} en rojo**"
    if resolved_7d is not None:
        progress += f" · ✅ **{resolved_7d} salieron del rojo en los últimos 7 días**"
    desc = progress + "\n\n" + desc
    footer = ["",
              "📞 **Llámalos** (ya se les ha escrito). Si no contestan, **WhatsApp** con el mensaje corto. Donde dice "
              "GHL, mueve la oportunidad a esa etapa en **GoHighLevel**.",
              "📝 Ve escribiéndome lo que pase con cada uno y yo lo anoto. "
              "No te voy a interrumpir: **a la 1:00 pm te escribo** para ver qué falta.",
              "📋 Antes de llamar, pídeme *guion de [nombre]*.",
              "✅ Cuando alguien quede listo: pásalo a **amarillo** y lo agrego al listado de la disputer. "
              "Tú decides quién va y qué cuentas NO se trabajan."]
    if later > 0:
        footer.append(f"⏭️ Quedan {later} más en rojo: van saliendo en los próximos días.")
    if pending_subs:
        footer.append(f"📲 Tienes **{len(pending_subs)}** en el listado de la disputer sin mandar: "
                      + ", ".join(s["name"] for s in pending_subs) + ".")
    embeds = [{
        "title": f"📞 {len(today_list)} clientes para hoy: {fecha_larga(today)}",
        "description": desc + "\n" + "\n".join(footer),
        "color": C_RED,
    }]

    extra = []
    if payments:
        ok = [p for p in payments if p.get("estado") == "pagado"]
        bad = [p for p in payments if p.get("estado") == "fallido"]
        if ok:
            extra.append("💳 **Pagos que entraron (según los emails).** Confirma en Cobros si con eso quedan al día: "
                         + ", ".join(f"{p['name']} {p.get('monto') or ''} por {p.get('metodo') or '?'}".replace("  ", " ")
                                     for p in ok))
        if bad:
            extra.append("❌ **Pagos que NO pasaron. Llámalos hoy:** " + ", ".join(
                f"{p['name']} {p.get('monto') or ''} ({p.get('metodo') or '?'})".replace("  ", " ") for p in bad))
    if cobros_all and (cobros_all["hoy"] or cobros_all["atrasados"] or cobros_all["semana"]):
        from cobros import money as _m
        nm = lambda rs: ", ".join(  # noqa: E731
            f"{x['name'].strip()} ({x.get('monto') or _m(x.get('saldo'))})" for x in rs)
        parts = ["💵 **Cobros de la hoja (todos los clientes):**"]
        if cobros_all["hoy"]:
            parts.append(f"• **Toca cobrar hoy:** {nm(cobros_all['hoy'])}")
        if cobros_all["semana"]:
            parts.append(f"• **Esta semana:** {nm(cobros_all['semana'])}")
        if cobros_all["atrasados"]:
            parts.append(f"• **Atrasados ({len(cobros_all['atrasados'])}):** {nm(cobros_all['atrasados'][:8])}"
                         + (" y más (pídeme *cobros atrasados*)" if len(cobros_all["atrasados"]) > 8 else ""))
        extra.append("\n".join(parts))
    if refresh_due:
        extra.append("🔄 **Refresh: sácales resultados y entrégaselos** (luego dime qué salió): "
                     + ", ".join(refresh_due))
    if sent_green:
        extra.append("🟢 **La disputer ya los trabajó (verde):** " + ", ".join(sent_green))
    if sent_yellow:
        extra.append("📬 **Mandados a la disputer que todavía NO salen en verde. Comunícate con la disputer:** " + ", ".join(
            f"{s['name']} (mandado el {int(s['sent'][8:])}/{int(s['sent'][5:7])})" for s in sent_yellow))
    canc = [t for t in tasks if t["categories"][0] == "cancelado"]
    wait = [t for t in canc if t.get("cancel_status") != "eliminar"]
    drop = [t for t in canc if t.get("cancel_status") == "eliminar"]
    if wait:
        extra.append("🚫 **Cancelados, NO llamar (esperando decisión de Luis):** " + ", ".join(t["name"] for t in wait))
    if drop:
        extra.append("🗑️ **Luis decidió sacarlos de la Dispute List. Angel, elimínalos de la lista:** "
                     + ", ".join(t["name"] for t in drop))
    esc = [t for t in tasks if in_focus(t, focus) and escalated(t)]
    if esc:
        extra.append(f"📵 **No contestan ({MAX_ATTEMPTS}+ intentos):** prueba por WhatsApp o a otra hora: "
                     + ", ".join(t["name"] for t in esc))
    if owing_worked and show_others:
        from cobros import money
        extra.append("💸 **Se están trabajando pero deben (según Cobros):** confirmar y cobrar: "
                     + ", ".join(f"{o['name']} ({money(o['payment'].get('saldo')) or '?'})" for o in owing_worked))
    if changes and changes.get("resolved"):
        extra.append("✅ **Salieron del rojo:** " + ", ".join(changes["resolved"]))
    if extra:
        embeds.append({"title": "Además hoy", "description": "\n\n".join(extra), "color": C_GREY})
    return embeds


def disputer_list(subs: list[dict], tasks_by_key: dict[str, dict], today: date) -> str:
    """Texto para mandarle a la disputer por WhatsApp. Lo arma Angel (qué va y qué cuentas NO se trabajan)."""
    lines = ["📋 *Listado para trabajar: LM Sterling*", fecha_larga(today).capitalize(), ""]
    for i, s in enumerate(subs, 1):
        t = tasks_by_key.get(s["client_key"]) or {}
        cats = t.get("categories") or []
        parts = []
        nota = (s.get("nota") or "").strip().rstrip(".")
        if t.get("note") and "nuevo_negativo" in cats:
            parts.append(f"Nuevo en su reporte: {t['note']}" + (f" ({nota})" if nota else ""))
        elif t.get("note"):
            parts.append(f"Estaba en rojo por: {t['note']}. Ya se resolvió" + (f" ({nota})" if nota else ""))
        elif nota:
            parts.append(nota)
        if s.get("trabajar"):
            parts.append(f"✅ Trabajar: {s['trabajar']}")
        if s.get("no_trabajar"):
            parts.append(f"⛔ NO trabajar por ahora: {s['no_trabajar']}")
        body = ". ".join(p.rstrip(".") for p in parts) if parts else "Listo para trabajar"
        if t and is_paid(t):
            body += ". Al día con LM Sterling ✅"
        lines.append(f"{i}. *{s['name']}*: {body}")
    if not subs:
        lines.append("(No hay nadie en el listado todavía.)")
    return "\n".join(lines)


def audit_report(assigned_keys: list[str], tasks_by_key: dict[str, dict], events_today: dict[str, list[dict]],
                 resolved_today: list[str], today: date, pending_subs: list[dict] | None = None,
                 title: str = "🔎 Auditoría de la 1:00 pm") -> list[dict]:
    """Solo lo que se le está pasando a Angel. Lo que ya hizo va en una línea de resumen."""
    from triage import next_step
    human = [k for k, evs in events_today.items() if any(e.get("author") not in BOT_AUTHORS for e in evs)]
    keys = list(dict.fromkeys(list(assigned_keys) + human))
    sin, nocontesta, listo_rojo, falta_activar = [], [], [], []
    done = 0
    for k in keys:
        t = tasks_by_key.get(k)
        if not t:
            continue
        evs = [e for e in events_today.get(k, []) if e.get("author") not in BOT_AUTHORS]
        if not evs:
            sin.append(t)
            continue
        done += 1
        res = [e["result"] for e in evs]
        last = evs[-1]["result"]
        if "resuelto" in res:
            if t.get("open"):
                listo_rojo.append(t)
        elif last in ("pago_recibido", "al_dia_confirmado") and t.get("open"):
            falta_activar.append(t)
        elif last in ("no_contesto", "numero_equivocado", "mensaje_enviado"):
            nocontesta.append(t)

    lines = [f"Llevas **{done} de {len(keys)}** clientes con reporte. Esto es lo que falta:"]
    if sin:
        lines.append(f"⏳ **Sin reporte ({len(sin)}).** Cuéntame qué pasó: " + ", ".join(t["name"] for t in sin))
    if nocontesta:
        lines.append("📵 **No contestaron.** Vuelve a llamarlos esta tarde, a otra hora: "
                     + ", ".join(t["name"] for t in nocontesta))
    if falta_activar:
        lines.append("💰 **Pagaron, pero falta activarlos:** " + ", ".join(
            f"{t['name']} ({next_step(['cobro'] + [c for c in t['categories'] if c != 'cobro'])})" for t in falta_activar))
    if listo_rojo:
        lines.append("🟥 **Listos, pero siguen en rojo en la Dispute List.** Pásalos a amarillo: "
                     + ", ".join(t["name"] for t in listo_rojo))
    if pending_subs:
        lines.append(f"📲 **Listado sin mandar a la disputer ({len(pending_subs)}):** "
                     + ", ".join(s["name"] for s in pending_subs)
                     + ". Revísalo: quita o agrega a quien haga falta y dime qué cuentas NO se trabajan.")
    if len(lines) == 1:
        lines = [f"🎉 Llevas **{done} de {len(keys)}** y no se te pasó nada. ¡Buen trabajo!"]
    if resolved_today:
        lines.append("🟡 Salieron del rojo hoy: " + ", ".join(resolved_today))
    embeds = [{
        "title": f"{title}: {fecha_larga(today)}",
        "description": "\n".join(lines),
        "color": C_YELLOW if (sin or nocontesta or listo_rojo or falta_activar) else C_GREEN,
    }]
    if pending_subs:
        embeds.append({
            "title": "📲 Listado para la disputer (cuando esté bien, cópialo a WhatsApp y dime \"listado enviado\")",
            "description": "```\n" + disputer_list(pending_subs, tasks_by_key, today) + "\n```",
            "color": C_GREEN,
        })
    return embeds


def progress_report(assigned_keys: list[str], tasks_by_key: dict[str, dict], events_today: dict[str, list[dict]],
                    now_hhmm: str) -> tuple[str, str | None]:
    """Avance de Angel para Luis (cada 2 horas). Devuelve (texto, hora del último reporte de Angel)."""
    human = {k: [e for e in evs if e.get("author") not in BOT_AUTHORS | {"Luis", "agente"}]
             for k, evs in events_today.items() if k != "_equipo"}
    human = {k: v for k, v in human.items() if v}
    last = max((e["ts"] for evs in human.values() for e in evs), default=None)
    res = [evs[-1]["result"] for evs in human.values()]
    count = lambda *rs: sum(1 for x in res if x in rs)  # noqa: E731
    reported = len([k for k in assigned_keys if k in human])
    lines = [f"📈 *Avance de Angel ({now_hhmm} hora RD)*",
             f"Reportó **{reported} de {len(assigned_keys)}** asignados"
             + (f" (+{len(human) - reported} fuera de la lista)" if len(human) > reported else "") + "."]
    det = []
    if count("resuelto"):
        det.append(f"✅ listos {count('resuelto')}")
    if count("pago_recibido", "al_dia_confirmado"):
        det.append(f"💰 pagaron/al día {count('pago_recibido', 'al_dia_confirmado')}")
    if count("promesa_pago", "va_a_resolver"):
        det.append(f"📅 quedaron en fecha {count('promesa_pago', 'va_a_resolver')}")
    if count("no_contesto", "numero_equivocado", "mensaje_enviado"):
        det.append(f"📵 no contestaron {count('no_contesto', 'numero_equivocado', 'mensaje_enviado')}")
    if det:
        lines.append(" · ".join(det))
    if last:
        k_last = next(k for k, evs in human.items() if any(e["ts"] == last for e in evs))
        e_last = [e for e in human[k_last] if e["ts"] == last][-1]
        name = (tasks_by_key.get(k_last) or {}).get("name", k_last)
        lines.append(f"Último reporte: {last[11:16]} ({name}: {RESULT_LABEL.get(e_last['result'], e_last['result'])}).")
    else:
        lines.append("⚠️ Todavía no ha reportado nada hoy.")
    return "\n".join(lines), (last[11:16] if last else None)


def closing_report(assigned_keys: list[str], tasks_by_key: dict[str, dict], events_today: dict[str, list[dict]],
                   today: date, pending_subs: list[dict] | None = None) -> list[dict]:
    """Cierre de las 3:00 pm: lo que quedó anotado hoy (respaldo) y lo último que falta."""
    lines = []
    for k, evs in events_today.items():
        if k == "_equipo":
            continue
        t = tasks_by_key.get(k) or {}
        name = t.get("name") or k
        last = evs[-1]
        nota = f" ({last['note'][:60]})" if last.get("note") else ""
        lines.append(f"• **{name}**: {RESULT_LABEL.get(last['result'], last['result'])}{nota}")
    reported = {k for k, evs in events_today.items() if any(e.get("author") not in BOT_AUTHORS for e in evs)}
    sin = [tasks_by_key[k]["name"] for k in assigned_keys if k in tasks_by_key and k not in reported]
    desc = [f"📒 **Quedó anotado hoy ({len(lines)} clientes):**"] + (lines or ["(nada todavía)"])
    if sin:
        desc += ["", f"⏳ **Sin reporte ({len(sin)}):** " + ", ".join(sin)]
    if pending_subs:
        desc += ["", f"📲 **Listado de la disputer sin mandar:** " + ", ".join(s["name"] for s in pending_subs)]
    desc += ["", "Antes de irte: ¿falta algo por contarme? Lo que no me digas hoy vuelve a salir mañana."]
    return [{"title": f"🌇 Cierre del día: {fecha_larga(today)}", "description": "\n".join(desc),
             "color": C_YELLOW if sin else C_GREEN}]


def weekly_report(start: date, end: date, red_start: int | None, red_now: int, out_of_red: int,
                  events: list[dict], payments: list[dict], sent: list[dict], names: dict[str, str],
                  waiting_luis: list[str], escalated_names: list[str], sin_motivo: list[str],
                  owing_worked: list[str], assignments: list[tuple[str, str]] | None = None,
                  ready_still_red: list[str] | None = None, sent_not_green: list[str] | None = None) -> list[dict]:
    """Resumen de la semana + agenda para que Luis hable con Angel el lunes."""
    events = [e for e in events if e["client_key"] != "_equipo"]
    clients = {e["client_key"] for e in events}
    by_res: dict[str, set] = {}
    for e in events:
        by_res.setdefault(e["result"], set()).add(e["client_key"])
    nm = lambda ks: ", ".join(sorted(names.get(k, k) for k in ks))  # noqa: E731
    lines = [f"**Rojo:** {red_start if red_start is not None else '?'} → **{red_now}** · "
             f"✅ **{out_of_red} salieron del rojo** esta semana",
             f"**Clientes trabajados:** {len(clients)} · **mandados a la disputer:** {len(sent)}"]
    if by_res.get("resuelto"):
        lines.append(f"✅ Quedaron listos ({len(by_res['resuelto'])}): {nm(by_res['resuelto'])}")
    paid = by_res.get("pago_recibido", set()) | by_res.get("al_dia_confirmado", set())
    if paid:
        lines.append(f"💰 Pagaron / al día ({len(paid)}): {nm(paid)}")
    if payments:
        ok = [p for p in payments if p.get("estado") == "pagado"]
        bad = [p for p in payments if p.get("estado") == "fallido"]
        lines.append(f"💳 Pagos según los emails: {len(ok)} entraron, {len(bad)} fallaron")
    if by_res.get("resultados"):
        lines.append(f"🔄 Resultados entregados ({len(by_res['resultados'])}): {nm(by_res['resultados'])}")
    if by_res.get("no_contesto"):
        lines.append(f"📵 No contestaron al menos una vez: {len(by_res['no_contesto'])}")
    # ¿Angel reportó lo que se le asignó?
    pts = []
    if assignments:
        reported_days = {(e["ts"][:10], e["client_key"]) for e in events if e.get("author") not in BOT_AUTHORS}
        done = sum(1 for a in assignments if a in reported_days)
        pct = round(100 * done / len(assignments))
        lines.append(f"📝 Angel reportó **{done} de {len(assignments)}** asignaciones ({pct}%)")
        if pct < 80:
            pts.append(f"📝 **Reportar cada cliente:** esta semana quedó sin reporte el {100 - pct}% de lo asignado. "
                       "Sin reporte el agente no sabe qué pasó y el cliente vuelve a salir.")
    lines.append("")
    lines.append("**📋 Para tu reunión del lunes con Angel:**")
    if escalated_names:
        pts.append(f"📵 **No contestan (3+ intentos):** {', '.join(escalated_names)}. Definir otra estrategia "
                   "(otro horario, WhatsApp, llamada tuya).")
    if ready_still_red:
        pts.append(f"🟥 **Quedaron listos pero siguen en rojo:** {', '.join(ready_still_red)}. Pasarlos a amarillo el "
                   "mismo día.")
    if sent_not_green:
        pts.append(f"📬 **Mandados a la disputer que no salen en verde:** {', '.join(sent_not_green)}. Revisar con la "
                   "disputer.")
    if waiting_luis:
        pts.append(f"🚫 **Cancelados esperando tu decisión:** {', '.join(waiting_luis)}")
    if sin_motivo:
        pts.append(f"⚠️ **En rojo sin motivo escrito:** {', '.join(sin_motivo)}. Completar el motivo en la Dispute List.")
    if owing_worked:
        pts.append(f"💸 **Se están trabajando pero deben:** {', '.join(owing_worked)}. ¿Seguimos trabajándolos?")
    lines += pts or ["Nada pendiente. 🎉"]
    return [{
        "title": f"📊 Resumen de la semana: {start.day}/{start.month} al {end.day}/{end.month}",
        "description": "\n".join(lines),
        "color": C_GREEN,
    }]


def chunk_embeds(embeds: list[dict], limit: int = 3900) -> list[dict]:
    """Discord permite 4096 caracteres por embed: parte los largos por líneas."""
    out = []
    for e in embeds:
        desc = e["description"]
        if len(desc) <= limit:
            out.append(e)
            continue
        part, n = "", 1
        for line in desc.split("\n"):
            if len(part) + len(line) + 1 > limit:
                out.append({**e, "title": e["title"] + (f" ({n})" if n > 1 else ""), "description": part})
                part, n = "", n + 1
            part += line + "\n"
        if part:
            out.append({**e, "title": e["title"] + f" ({n})", "description": part})
    return out


def group_messages(embeds: list[dict], max_chars: int = 5500) -> list[list[dict]]:
    """Agrupa embeds en mensajes: máximo 10 embeds y ~6000 caracteres por mensaje."""
    msgs, cur, size = [], [], 0
    for e in embeds:
        s = len(e["title"]) + len(e["description"])
        if cur and (len(cur) == 10 or size + s > max_chars):
            msgs.append(cur)
            cur, size = [], 0
        cur.append(e)
        size += s
    if cur:
        msgs.append(cur)
    return msgs

"""Agente de la Dispute List para Discord.

- Lee la DISPUTE LIST (Google Doc) y detecta quién está en ROJO y por qué.
- Mañana: asigna las llamadas del día a servicio al cliente.
- Tarde: da seguimiento a lo que falta.
- Conversa en el canal: el equipo le cuenta cómo le fue con cada cliente y él lo guarda.
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import discord
from discord.ext import tasks

from brain import Brain
import cobros
import pagos
import transcribe
from whatsapp import WhatsApp
from doc_reader import GREEN, RED, YELLOW, fetch_document, parse_document
from playbook import classify
from triage import triage
from report import (BOT_AUTHORS, audit_report, call_queue, chunk_embeds, closing_report, escalated,
                    group_messages, morning_report, progress_report, weekly_report)
from store import Store

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("agent")


def env(name: str, default: str | None = None, required: bool = False) -> str:
    v = os.environ.get(name, default)
    if required and not v:
        raise SystemExit(f"Falta la variable {name}")
    return v or ""


TOKEN = env("DISCORD_BOT_TOKEN", required=True)
CHANNEL_ID = int(env("DISCORD_CHANNEL_ID", required=True))
CS_ROLE_ID = env("CS_ROLE_ID")
LUIS_USER_ID = env("LUIS_USER_ID")
DOC_ID = env("DISPUTE_DOC_ID", "12VjKSvuhG2PMtrL374PMqeyGQQnJpp6vvhQSddA11VY")
GOOGLE_JSON = env("GOOGLE_SERVICE_ACCOUNT_JSON", required=True)
TZ = ZoneInfo(env("TIMEZONE", "America/Santo_Domingo"))  # hora de Angel (República Dominicana)
# Primera hora = lista del día · las del medio = auditoría · la última (si hay 3 o más) = cierre del día
REPORT_TIMES = [t.strip() for t in env("REPORT_TIMES", "09:00,13:00,15:45").split(",") if t.strip()]
WORKDAYS = {int(d) for d in env("WORKDAYS", "0,1,2,3,4").split(",")}  # 0 = lunes
DAILY_CALLS = int(env("DAILY_CALLS", "20"))  # 0 = todos
# Qué casos trabaja el agente por ahora (ver playbook.py). Vacío = todos.
FOCUS = {k.strip() for k in env("FOCUS_CATEGORIES", "").split(",") if k.strip()} or None
SHOW_OTHERS = env("SHOW_OTHERS", "true").lower() == "true"  # mostrar "verde/amarillo que deben"
# Hoja de Cobros (Google Sheet "Sales"): para saber si cada cliente está al día
COBROS_SHEET_ID = env("COBROS_SHEET_ID", "1uC_gc_fA1QsnwUMqLNLTZbtu7fnFZKC1fZF9nJ8ey5I")
COBROS_TAB = env("COBROS_TAB", "Cobros")
# Hoja donde el AGENTE DE EMAILS anota los pagos de cada madrugada (ver pagos.py). Opcional.
PAGOS_SHEET_ID = env("PAGOS_SHEET_ID")
PAGOS_TAB = env("PAGOS_TAB", "Pagos")
# Resumen semanal para la reunión: "día hora" (0 = lunes … 4 = viernes)
WEEKLY_REPORT = env("WEEKLY_REPORT", "4 16:00")
# Avance de Angel para Luis, cada 2 horas (hora RD). Vacío = apagado.
PROGRESS_TIMES = [t.strip() for t in env("PROGRESS_TIMES", "11:00,13:00,15:00").split(",") if t.strip()]
# Si Angel lleva este tiempo sin reportar nada, el agente le da un toque con sus próximos clientes (0 = nunca)
NUDGE_AFTER_MIN = int(env("NUDGE_AFTER_MIN", "120"))
# Si un cliente no contesta, recordarle a Angel volver a llamarlo en N minutos (0 = no)
RETRY_MINUTES = int(env("RETRY_MINUTES", "120"))
SENT_YELLOW_DAYS = int(env("SENT_YELLOW_DAYS", "1"))  # al día siguiente, si no salió en verde, avisar
SIGNUP_LINK = env("IDIQ_SIGNUP_LINK")
RESPOND_TO_ALL = env("RESPOND_TO_ALL", "true").lower() == "true"
AGENT_NAME = env("AGENT_NAME", "Asistente de Disputas")
COMPANY = env("COMPANY_NAME", "LM Sterling")

store = Store()
wa = WhatsApp()

ai_client = None
if env("ANTHROPIC_API_KEY"):
    import anthropic
    ai_client = anthropic.AsyncAnthropic()

intents = discord.Intents.default()
intents.message_content = True
bot = discord.Client(intents=intents, allowed_mentions=discord.AllowedMentions(roles=True, users=True))


def now() -> datetime:
    return datetime.now(TZ)


def role_mention() -> str:
    return f"<@&{CS_ROLE_ID}>" if CS_ROLE_ID else ""


def luis_mention() -> str:
    return f"<@{LUIS_USER_ID}>" if LUIS_USER_ID else "Luis"


# ---------------------------------------------------------------------------
# Leer la lista
# ---------------------------------------------------------------------------

LAST = {"owing_worked": [], "cobros_ok": False, "entries": {}, "sent_green": [], "cobros_rows": []}


async def refresh() -> dict:
    doc = await asyncio.to_thread(fetch_document, DOC_ID, GOOGLE_JSON)
    entries = parse_document(doc)
    red = [e for e in entries if e.status == RED]
    cats = {e.key: classify(e.red_text or e.note) for e in red}
    unknown = sorted({(e.red_text or e.note) for e in red if not cats[e.key]})
    if unknown:
        ai = await brain.classify_unknown(unknown)
        for e in red:
            if not cats[e.key]:
                cats[e.key] = ai.get(e.red_text or e.note, ["sin_motivo"])
    rows = None
    if COBROS_SHEET_ID:
        try:
            rows = await asyncio.to_thread(cobros.fetch_rows, COBROS_SHEET_ID, COBROS_TAB, GOOGLE_JSON)
        except Exception as e:
            log.warning("No pude leer la hoja de Cobros: %s", e)
    LAST["cobros_ok"] = rows is not None
    if rows is not None:
        LAST["cobros_rows"] = rows
    confirmed = {e.key: store.paid_confirmed(e.key) for e in red}
    items, owing_worked = triage(entries, cats, rows, confirmed, now().date(), store.cancel_states())
    LAST["owing_worked"] = owing_worked
    LAST["entries"] = {e.key: e for e in entries}
    changes = store.sync(items, now().date())
    store.save_stat(now().date(), len(items))
    # Seguimiento de lo que se mandó a la disputer: ¿ya pasó a verde?
    green_now = []
    for s in store.sent_waiting():
        e = LAST["entries"].get(s["client_key"])
        st = e.status if e else ""
        if st and st != s.get("last_status"):
            store.update_sent_status(s["id"], st, now().date())
            if st == GREEN:
                green_now.append(s["name"])
    LAST["sent_green"] = green_now
    # Pagos que reportó el agente de emails
    if PAGOS_SHEET_ID:
        try:
            prows = await asyncio.to_thread(pagos.fetch_rows, PAGOS_SHEET_ID, PAGOS_TAB, GOOGLE_JSON)
            process_payments(pagos.attach_clients(prows, [e.name for e in entries]))
        except Exception as e:
            log.warning("No pude leer la hoja de Pagos: %s", e)
    # Cancelados nuevos: preguntarle a Luis una sola vez
    for t in store.open_tasks():
        if t["categories"][0] == "cancelado" and not t.get("cancel_status"):
            store.set_cancel(t["client_key"], "pendiente", "", now().date().isoformat())
            await ask_luis(store.get_task(t["client_key"]))
    log.info("Lista leída: %d líneas, %d en rojo, cobros=%s, cambios=%s",
             len(entries), len(items), LAST["cobros_ok"], changes)
    return {"total": len(entries), "red": len(items), **changes}


def process_payments(rows: list[dict]):
    """Guarda los pagos nuevos que reportó el agente de emails y los anota en el historial del cliente.

    No marca a nadie "al día" solo: un pago puede ser una cuota. Angel confirma si con eso queda al día.
    """
    today, ts = now().date(), now()
    for p in rows:
        if not store.add_payment(p, today):
            continue  # ya lo había visto
        k = p.get("client_key")
        if k and store.get_task(k):
            txt = f"según los emails: {p.get('monto') or ''} por {p.get('metodo') or '?'}".replace("  ", " ")
            store.record(k, "Agente de emails", "otro",
                         ("PAGÓ " if p["estado"] == "pagado" else "PAGO FALLIDO ") + txt, None, ts)


def refresh_due(today) -> list[str]:
    """Clientes en verde/amarillo con refresh hoy o en los últimos 2 días, sin resultados anotados."""
    from datetime import timedelta
    out = []
    for k, e in LAST["entries"].items():
        if e.status in (GREEN, YELLOW) and e.refresh and today - timedelta(days=2) <= e.refresh <= today \
                and not re.search(r"done|results? ready|resultados? (listos|sacados)|sent to the disputer|limpio",
                                  (e.note or "").lower()):
            done = store.db.execute(
                "SELECT 1 FROM events WHERE client_key=? AND result='resultados' AND substr(ts,1,10)>=?",
                (k, e.refresh.isoformat())).fetchone()
            if not done:
                out.append(e.name)
    return out


async def refresh_for_ai() -> str:
    r = await refresh()
    out = f"Leí la lista: {r['red']} clientes en rojo."
    if r["new"]:
        out += " Nuevos en rojo: " + ", ".join(r["new"]) + "."
    if r["resolved"]:
        out += " Ya no están en rojo: " + ", ".join(r["resolved"]) + "."
    return out


brain = Brain(ai_client, env("CLAUDE_MODEL", "claude-sonnet-5-5"), store, AGENT_NAME, COMPANY,
              refresh_cb=refresh_for_ai,
              report_times=" y ".join(REPORT_TIMES), focus=FOCUS, signup_link=SIGNUP_LINK)


# ---------------------------------------------------------------------------
# Hablar con Luis (solo para cancelados)
# ---------------------------------------------------------------------------

def cancel_question(t: dict) -> str:
    from cobros import money
    p = t.get("payment") or {}
    lines = [f"🚫 **{t['name']}** está marcado como **cancelado**."]
    if t.get("note"):
        lines.append(f"• En la Dispute List: _{t['note']}_")
    if t.get("cancel_note"):
        lines.append(f"• Nota del equipo: _{t['cancel_note']}_")
    if p.get("estado") == "debe":
        lines.append(f"• En Cobros: debe {money(p.get('saldo')) or '(sin monto)'} ({p.get('label', '').lower()})")
    lines.append("¿Lo **eliminamos** de la Dispute List o lo **seguimos** trabajando? "
                 f"Respóndeme: *\"eliminar a {t['name'].split()[0]}\"* o *\"seguir con {t['name'].split()[0]}\"*.")
    return "\n".join(lines)


async def dm_luis(text: str) -> bool:
    if not LUIS_USER_ID:
        return False
    try:
        user = bot.get_user(int(LUIS_USER_ID)) or await bot.fetch_user(int(LUIS_USER_ID))
        await user.send(text[:1950])
        return True
    except Exception as e:
        log.warning("No pude mandarle DM a Luis: %s", e)
        return False


async def notify_luis(text: str) -> bool:
    """A Luis le llega todo por WhatsApp. Si WhatsApp no está configurado o falla, por mensaje directo de Discord."""
    if wa.enabled and await wa.send(text):
        return True
    return await dm_luis(text)


async def on_luis_whatsapp(body: str, audio: tuple | None = None):
    """Luis le escribió al agente por WhatsApp (texto o nota de voz): contestarle ahí mismo."""
    heard_prefix = ""
    if audio:
        if not transcribe.enabled():
            await wa.send("🎙️ Todavía no puedo escuchar audios: falta OPENAI_API_KEY en Railway. Escríbemelo, por favor.")
            return
        try:
            data = await wa.download(audio[0])
            heard = await transcribe.transcribe(data, "audio.ogg", audio[1] or "audio/ogg")
        except Exception as e:
            log.exception("Error transcribiendo audio de WhatsApp")
            await wa.send(f"🎙️ No pude escuchar el audio ({e}). ¿Me lo escribes?")
            return
        body = (body + " " + heard).strip()
        heard_prefix = f"🎙️ Escuché: {heard}\n\n"
    if not body:
        return
    n = now()
    store.add_chat("user", body, n)
    turns = []
    for m in store.recent_chat(16):
        if turns and turns[-1]["role"] == m["role"]:
            turns[-1]["content"] += "\n\n" + m["content"]
        else:
            turns.append({"role": m["role"], "content": m["content"]})
    while turns and turns[0]["role"] != "user":
        turns.pop(0)
    try:
        answer = await brain.reply(turns, "Luis", n, is_owner=True)
    except Exception as e:
        log.exception("Error contestando a Luis por WhatsApp")
        answer = f"Tuve un error: {e}"
    store.add_chat("assistant", answer, now())
    answer = heard_prefix + answer
    if not await wa.send(answer):
        await dm_luis(answer)


async def ask_luis(t: dict):
    """Le pregunta a Luis qué hacer con un cancelado: por DM y en el canal."""
    q = cancel_question(t)
    sent = await notify_luis(q)
    channel = bot.get_channel(CHANNEL_ID)
    if channel:
        await channel.send(f"{luis_mention()} " + q + ("\n(A Luis ya le llegó la pregunta.)" if sent else "")
                           + f"\n{role_mention()} No llamen ni trabajen a {t['name'].split()[0]} hasta que Luis decida.")


async def announce(text: str):
    channel = bot.get_channel(CHANNEL_ID)
    if channel:
        await channel.send(f"{role_mention()} {text}".strip())


brain.ask_owner_cb = ask_luis
brain.entries_cb = lambda: LAST["entries"]
brain.retry_minutes = RETRY_MINUTES
brain.day_end = REPORT_TIMES[-1] if REPORT_TIMES else ""


async def read_cobros() -> list[dict]:
    """La hoja Cobros completa, leída en ese momento (si falla, la última que se leyó)."""
    try:
        LAST["cobros_rows"] = await asyncio.to_thread(cobros.fetch_rows, COBROS_SHEET_ID, COBROS_TAB, GOOGLE_JSON)
    except Exception as e:
        log.warning("No pude leer la hoja de Cobros: %s", e)
    return LAST["cobros_rows"]


brain.cobros_cb = read_cobros
brain.announce_cb = announce


# ---------------------------------------------------------------------------
# Reportes
# ---------------------------------------------------------------------------

async def send_embeds(channel, embeds: list[dict], content: str = ""):
    for i, group in enumerate(group_messages(chunk_embeds(embeds))):
        await channel.send(
            content=content if i == 0 else None,
            embeds=[discord.Embed(title=e["title"], description=e["description"], color=e["color"]) for e in group],
        )


async def send_morning(channel):
    today = now().date()
    try:
        changes = await refresh()
    except Exception as e:
        log.exception("No pude leer la lista")
        await channel.send(f"⚠️ {luis_mention()}, no pude leer la Dispute List: `{e}`")
        return
    tasks_ = store.open_tasks()
    queue = call_queue(tasks_, today, FOCUS)
    todays = queue if DAILY_CALLS <= 0 else queue[:DAILY_CALLS]
    store.assign(today, [t["client_key"] for t in todays])
    embeds = morning_report(tasks_, today, DAILY_CALLS, changes, focus=FOCUS, show_others=SHOW_OTHERS,
                            owing_worked=LAST["owing_worked"],
                            resolved_7d=store.resolved_since(today - timedelta(days=7)),
                            pending_subs=store.pending_submissions(),
                            refresh_due=refresh_due(today),
                            payments=store.payments_on(today),
                            sent_yellow=[s for s in store.sent_waiting()
                                         if (today - date.fromisoformat(s["sent"])).days >= SENT_YELLOW_DAYS],
                            sent_green=LAST["sent_green"],
                            cobros_all=cobros.cobros_summary(LAST["cobros_rows"]) if LAST["cobros_rows"] else None)
    intro = (f"{role_mention()} Buenos días, Angel. Esta es tu lista de hoy. La meta: sacarlos del rojo para poder "
             f"trabajarlos y darles resultados. Si debe, primero se cobra; si está al día, se activa. Trabaja tranquilo "
             f"y ve contándome; a la 1:00 pm te escribo para ver qué falta.").strip()
    if not LAST["cobros_ok"]:
        intro += "\n⚠️ Hoy no pude leer la hoja de Cobros: confirma en GoHighLevel que cada cliente esté al día."
    await send_embeds(channel, embeds, intro)
    # Recordatorio a Luis: cancelados que siguen esperando su decisión
    waiting = [t for t in tasks_ if t["categories"][0] == "cancelado" and t.get("cancel_status") == "pendiente"
               and (t.get("cancel_asked") or "") < today.isoformat()]
    if waiting:
        await notify_luis("⏳ Siguen esperando tu decisión (cancelados): "
                      + ", ".join(t["name"] for t in waiting)
                      + ". Respóndeme *\"eliminar a [nombre]\"* o *\"seguir con [nombre]\"*.")


async def send_afternoon(channel):
    """Auditoría: revisa lo que Angel reportó contra lo asignado, y relee la Dispute List."""
    today = now().date()
    try:
        await refresh()
    except Exception as e:
        log.warning("No pude releer la lista para la auditoría: %s", e)
    assigned = store.assigned(today)
    events = store.events_on(today)
    subs = store.pending_submissions()
    keys = set(assigned) | set(events) | {s["client_key"] for s in subs}
    by_key = {k: t for k in keys if (t := store.get_task(k))}
    embeds = audit_report(assigned, by_key, events, store.resolved_on(today, FOCUS), today, pending_subs=subs)
    missing = [k for k in assigned if k not in events]
    intro = (f"{role_mention()} Angel, como quedamos: esto es lo que falta de hoy." if missing or subs else "")
    await send_embeds(channel, embeds, intro.strip())


async def send_closing(channel):
    """Cierre de las 3:00 pm: confirma lo que Angel reportó (respaldo) y pide lo último que falte."""
    today = now().date()
    try:
        await refresh()
    except Exception as e:
        log.warning("No pude releer la lista para el cierre: %s", e)
    assigned = store.assigned(today)
    events = store.events_on(today)
    subs = store.pending_submissions()
    keys = set(assigned) | set(events)
    by_key = {k: t for k in keys if (t := store.get_task(k))}
    embeds = closing_report(assigned, by_key, events, today, pending_subs=subs)
    await send_embeds(channel, embeds, f"{role_mention()} Angel, cierre del día.".strip())


async def send_weekly(channel):
    today = now().date()
    start = today - timedelta(days=today.weekday())  # lunes de esta semana
    try:
        await refresh()
    except Exception as e:
        log.warning("No pude releer la lista para el resumen semanal: %s", e)
    tasks_ = store.open_tasks()
    names = {t["client_key"]: t["name"] for t in store.all_tasks()}
    names.update({k: e.name for k, e in LAST["entries"].items()})
    embeds = weekly_report(
        start, today, store.stat_on_or_after(start), len(tasks_), store.resolved_since(start),
        store.events_between(start, today), store.payments_between(start, today), store.sent_between(start, today),
        names,
        waiting_luis=[t["name"] for t in tasks_ if t["categories"][0] == "cancelado"
                      and t.get("cancel_status") == "pendiente"],
        escalated_names=[t["name"] for t in tasks_ if escalated(t)],
        sin_motivo=[t["name"] for t in tasks_ if t["categories"][0] == "sin_motivo"],
        owing_worked=[o["name"] for o in LAST["owing_worked"]],
        assignments=store.assignments_between(start, today),
        ready_still_red=sorted({names.get(ev["client_key"], ev["client_key"])
                                for ev in store.events_between(start, today) if ev["result"] == "resuelto"
                                and (store.get_task(ev["client_key"]) or {}).get("open")}),
        sent_not_green=[s["name"] for s in store.sent_waiting()
                        if (today - date.fromisoformat(s["sent"])).days >= 2],
    )
    await send_embeds(channel, embeds, f"{role_mention()} Resumen de la semana.")
    e = embeds[0]
    await notify_luis(f"**{e['title']}**\n{e['description']}")


async def send_progress(channel):
    """Cada 2 horas: le dice a Luis cómo va Angel. Si Angel lleva rato sin reportar, le da un toque."""
    n = now()
    today = n.date()
    assigned = store.assigned(today)
    if not assigned:
        return  # todavía no salió la lista del día
    events = store.events_on(today)
    by_key = {k: t for k in set(assigned) | set(events) if (t := store.get_task(k))}
    text, last = progress_report(assigned, by_key, events, n.strftime("%H:%M"))
    await notify_luis(text)
    # Toque a Angel solo si lleva rato callado (y no coincide con la auditoría)
    if NUDGE_AFTER_MIN <= 0 or n.strftime("%H:%M") in REPORT_TIMES:
        return
    first_slot = REPORT_TIMES[0] if REPORT_TIMES else "00:00"
    ref = last or first_slot
    h, m = map(int, ref.split(":"))
    quiet_min = (n - n.replace(hour=h, minute=m, second=0, microsecond=0)).total_seconds() / 60
    if quiet_min < NUDGE_AFTER_MIN:
        return
    pending = [by_key[k]["name"] for k in assigned if k in by_key and k not in events][:3]
    if not pending:
        return
    since = f"desde las {last}" if last else "hoy"
    await channel.send(f"{role_mention()} Angel, ¿cómo vas? No me has contado nada {since}. "
                       f"Tus próximos: **{', '.join(pending)}**. Cuéntame cómo te va con cada uno y yo lo anoto.".strip())


async def send_reminders(channel):
    """Manda los recordatorios que ya tocan (los programó Luis o Angel hablando con el agente)."""
    n = now()
    for r in store.due_reminders(n):
        if not store.mark_reminder(r["id"], n):
            continue
        if r["target"] == "luis":
            await notify_luis(f"⏰ Recordatorio: {r['message']}")
        else:
            who = f" (lo pidió {r['author']})" if r.get("author") and r["author"] not in ("Angel", "agente") else ""
            await channel.send(f"{role_mention()} ⏰ **Recordatorio**{who}: {r['message']}".strip())


@tasks.loop(minutes=1)
async def scheduler():
    n = now()
    channel = bot.get_channel(CHANNEL_ID)
    if channel is None:
        return
    try:
        await send_reminders(channel)
    except Exception:
        log.exception("Error mandando recordatorios")
    if n.weekday() not in WORKDAYS:
        return
    for i, hhmm in enumerate(PROGRESS_TIMES):
        h, m = map(int, hhmm.split(":"))
        slot = n.replace(hour=h, minute=m, second=0, microsecond=0)
        if 0 <= (n - slot).total_seconds() / 60 <= 30 and not store.ran(f"avance{i}", n.date()):
            store.mark_ran(f"avance{i}", n.date())
            try:
                await send_progress(channel)
            except Exception:
                log.exception("Error mandando el avance")
    try:
        wd, whm = WEEKLY_REPORT.split()
        wh, wm = map(int, whm.split(":"))
        wslot = n.replace(hour=wh, minute=wm, second=0, microsecond=0)
        if n.weekday() == int(wd) and 0 <= (n - wslot).total_seconds() / 60 <= 90 and not store.ran("semana", n.date()):
            store.mark_ran("semana", n.date())
            await send_weekly(channel)
    except ValueError:
        pass
    for i, hhmm in enumerate(REPORT_TIMES):
        h, m = map(int, hhmm.split(":"))
        slot = n.replace(hour=h, minute=m, second=0, microsecond=0)
        mins = (n - slot).total_seconds() / 60
        kind = "manana" if i == 0 else f"tarde{i}"
        if 0 <= mins <= 90 and not store.ran(kind, n.date()):
            store.mark_ran(kind, n.date())
            log.info("Mandando reporte %s", kind)
            if i == 0:
                await send_morning(channel)
            elif i == len(REPORT_TIMES) - 1 and len(REPORT_TIMES) >= 3:
                await send_closing(channel)
            else:
                await send_afternoon(channel)


# ---------------------------------------------------------------------------
# Conversación
# ---------------------------------------------------------------------------

def _msg_text(m: discord.Message) -> str:
    text = m.content or ""
    for e in m.embeds:
        text += f"\n[{e.title}]\n{(e.description or '')[:1500]}"
    return text.strip()


async def build_history(message: discord.Message, override: str | None = None) -> list[dict]:
    raw = [m async for m in message.channel.history(limit=20, before=message)]
    raw.reverse()
    raw.append(message)
    turns: list[dict] = []
    for m in raw:
        role = "assistant" if m.author == bot.user else "user"
        text = override if (override is not None and m.id == message.id) else _msg_text(m)
        if not text:
            continue
        if role == "user":
            text = f"{m.author.display_name}: {text}"
        if turns and turns[-1]["role"] == role:
            turns[-1]["content"] += "\n\n" + text
        else:
            turns.append({"role": role, "content": text})
    while turns and turns[0]["role"] != "user":
        turns.pop(0)
    return turns


@bot.event
async def on_ready():
    log.info("Conectado como %s", bot.user)
    if not scheduler.is_running():
        scheduler.start()
    if wa.enabled and not getattr(bot, "_wa_started", False):
        bot._wa_started = True
        await wa.start_webhook(on_luis_whatsapp)


@bot.event
async def on_message(message: discord.Message):
    if message.author.bot:
        return
    is_owner = bool(LUIS_USER_ID) and str(message.author.id) == str(LUIS_USER_ID)
    is_dm = isinstance(message.channel, discord.DMChannel)
    if is_dm and not is_owner:
        return  # por mensaje directo solo atiende a Luis
    if not is_dm and message.channel.id != CHANNEL_ID:
        return
    content = (message.content or "").strip()
    override = None
    audios = [x for x in message.attachments if transcribe.is_audio(x.filename, x.content_type)]
    if audios:
        if not transcribe.enabled():
            await message.channel.send("🎙️ Todavía no puedo escuchar audios: falta la llave de transcripción "
                                       "(OPENAI_API_KEY en Railway). Por ahora escríbemelo, por favor.")
            return
        try:
            async with message.channel.typing():
                heard = await transcribe.transcribe(await audios[0].read(), audios[0].filename,
                                                    audios[0].content_type or "audio/ogg")
        except Exception as e:
            log.exception("Error transcribiendo audio")
            await message.channel.send(f"🎙️ No pude escuchar el audio ({e}). ¿Me lo escribes?")
            return
        if not heard:
            await message.channel.send("🎙️ No se escuchó nada en el audio. ¿Me lo repites o me lo escribes?")
            return
        await message.channel.send(f"🎙️ *Escuché:* {heard}")
        content = (content + " " + heard).strip()
        override = f"(nota de voz) {content}"
    if content.lower().startswith("!reporte"):
        await send_morning(message.channel)
        return
    if content.lower().startswith("!tarde"):
        await send_afternoon(message.channel)
        return
    if content.lower().startswith("!cierre"):
        await send_closing(message.channel)
        return
    if content.lower().startswith("!semana"):
        await send_weekly(message.channel)
        return
    mentioned = bot.user in message.mentions
    replying = (message.reference and message.reference.resolved
                and getattr(message.reference.resolved, "author", None) == bot.user)
    if not (RESPOND_TO_ALL or mentioned or replying or is_dm):
        return
    async with message.channel.typing():
        try:
            history = await build_history(message, override)
            answer = await brain.reply(history, message.author.display_name, now(), is_owner)
        except Exception as e:
            log.exception("Error respondiendo")
            answer = f"Tuve un error: `{e}`"
    for i in range(0, len(answer), 1900):
        await message.channel.send(answer[i:i + 1900])


if __name__ == "__main__":
    bot.run(TOKEN, log_handler=None)

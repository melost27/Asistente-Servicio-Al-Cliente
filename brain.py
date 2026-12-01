"""La parte con IA: entiende notas nuevas y conversa con el equipo en Discord."""
from __future__ import annotations

import difflib
import hashlib
import json
import logging
import re
from datetime import date, datetime, timedelta

from doc_reader import client_key
from cobros import money
from playbook import (BY_KEY, CS, GENERIC_SCRIPT, GHL_STAGE, GHL_STAGE_LISTO, PASOS_ANGEL, PASOS_ANGEL_SIN_GHL,
                      RESULTADOS_MSG, fill, playbook_text)
from triage import next_step
from report import RESULT_LABEL, call_queue, days_late, disputer_list, fecha_larga, is_paid

log = logging.getLogger("brain")

RESULTS = list(RESULT_LABEL.keys())


def _text_hash(s: str) -> str:
    return hashlib.sha1(s.strip().lower().encode()).hexdigest()


class Brain:
    def __init__(self, client, model: str, store, agent_name: str, company: str,
                 refresh_cb=None, report_times: str = "", focus: set | None = None, signup_link: str = "",
                 ask_owner_cb=None, announce_cb=None):
        self.client = client  # anthropic.AsyncAnthropic o None
        self.model = model
        self.store = store
        self.agent_name = agent_name
        self.company = company
        self.refresh_cb = refresh_cb  # async () -> str
        self.report_times = report_times
        self.focus = focus
        self.signup_link = signup_link
        self.ask_owner_cb = ask_owner_cb    # async (task) -> None : le pregunta a Luis por un cancelado
        self.announce_cb = announce_cb      # async (texto) -> None : avisa en el canal del equipo
        self.entries_cb = None              # () -> {client_key: Entry} : todas las líneas de la Dispute List
        self.cobros_cb = None               # async () -> filas de la hoja Cobros (todos los clientes)
        self.retry_minutes = 120            # si no contesta, recordar volver a llamar en N minutos (0 = no)
        self.day_end = ""                   # "HH:MM": después de esta hora no programa reintentos

    def _fill(self, template: str, task: dict, quien: str, today: date, cat=None) -> str:
        ref = date.fromisoformat(task["refresh"]) if task.get("refresh") else None
        pay = task.get("payment") or {}
        cat = cat or BY_KEY[task["categories"][0]]
        return fill(template, nombre=task["name"].split()[0], quien=quien, empresa=self.company,
                    refresh=ref, today=today, link=self.signup_link,
                    saldo=money(pay.get("saldo")) if pay.get("estado") == "debe" else "",
                    despues=next_step(task["categories"]), accion=cat.action,
                    motivo=task.get("note") or "")

    def _script(self, task: dict, quien: str, today: date) -> str:
        cat = BY_KEY[task["categories"][0]]
        return self._fill(cat.script or GENERIC_SCRIPT, task, quien, today, cat)

    def _auto_reminder(self, t: dict, result: str, args: dict, follow: str | None, now: datetime) -> str:
        """Programa solo el recordatorio para volver a llamar al cliente."""
        first = t["name"]
        nota = (args.get("nota") or "").strip()
        due = None
        if args.get("hora_seguimiento"):
            try:
                h, m = map(int, args["hora_seguimiento"].split(":"))
                fecha = args.get("fecha_seguimiento")  # solo la fecha que dio Angel; si no, hoy
                day = date.fromisoformat(fecha) if fecha else now.date()
                due = datetime(day.year, day.month, day.day, h, m, tzinfo=now.tzinfo)
                if due <= now:
                    due += timedelta(days=1)
            except ValueError:
                due = None
            text = f"Toca llamar a **{first}** ahora, como quedaron." + (f" ({nota})" if nota else "")
        elif result == "no_contesto" and self.retry_minutes:
            due = now + timedelta(minutes=self.retry_minutes)
            if self.day_end and due.strftime("%H:%M") > self.day_end:
                return "No te programo otro intento hoy porque ya casi termina tu día; mañana vuelve a salir."
            text = f"Vuelve a intentar con **{first}** (no contestó a las {now.strftime('%H:%M')}). Si contesta, cuéntame."
        if not due:
            return ""
        self.store.add_reminder(due, "angel", text, "agente", now)
        when = due.strftime("%H:%M") if due.date() == now.date() else due.strftime("%d/%m a las %H:%M")
        return f"⏰ Te recuerdo llamarlo {'a las ' if due.date() == now.date() else 'el '}{when}."

    @staticmethod
    def _payment_text(task: dict) -> str:
        p = task.get("payment") or {}
        st = p.get("estado")
        conf = p.get("confirmado") or task.get("paid_confirmed")
        if conf:
            return f"Al día: confirmado por el equipo el {conf}."
        if st == "debe":
            t = f"DEBE {money(p.get('saldo')) or '(sin monto)'} según Cobros ({p.get('label')}"
            t += f", tocaba pagar {p['proximo']})" if p.get("proximo") else ")"
            if p.get("nota"):
                t += f". Nota en Cobros: {p['nota']}"
            if not p.get("seguro", True):
                t += f". OJO: en Cobros aparece como \"{p.get('en_cobros')}\"; confirmar que sea la misma persona"
            return t
        if st == "al_dia":
            return (f"Al día según Cobros ({p.get('label')}"
                    + (f", próximo pago{' de ' + p['monto'] if p.get('monto') else ''} el {p['proximo']}" if p.get("proximo") else "") + ")"
                    + (f". Nota en Cobros: {p['nota']}" if p.get("nota") else "") + ".")
        if st == "no_aparece":
            return "No aparece en la hoja de Cobros: confirmar en GoHighLevel que esté al día."
        return "No se pudo revisar Cobros: confirmar que esté al día."

    # ------------------------------------------------------------------
    # Clasificar notas que las reglas no entienden
    # ------------------------------------------------------------------
    async def classify_unknown(self, notes: list[str]) -> dict[str, list[str]]:
        """notes -> {nota: [categorías]}. Usa caché para no pagar dos veces la misma nota."""
        result, ask = {}, []
        for n in notes:
            cached = self.store.cached_categories(_text_hash(n))
            if cached:
                result[n] = cached
            else:
                ask.append(n)
        if not ask or not self.client:
            for n in ask:
                result[n] = ["sin_motivo"]
            return result
        cats = "\n".join(f"- {k}: {c.title}" for k, c in BY_KEY.items())
        prompt = (
            "Eres parte del equipo de LM Sterling (reparación de crédito). Cada nota viene de una línea "
            "marcada en ROJO en la Dispute List: explica por qué ese cliente está trabado.\n"
            f"Categorías posibles:\n{cats}\n\n"
            "Para cada nota, devuelve las categorías que aplican (la más importante primero). "
            "Responde SOLO con JSON: {\"0\": [\"categoria\"], \"1\": [...]}.\n\n"
            + "\n".join(f"{i}: {n}" for i, n in enumerate(ask))
        )
        try:
            msg = await self.client.messages.create(
                model=self.model, max_tokens=800, messages=[{"role": "user", "content": prompt}]
            )
            text = "".join(b.text for b in msg.content if b.type == "text")
            data = json.loads(re.search(r"\{.*\}", text, re.S).group(0))
        except Exception as e:  # sin IA: queda como "sin motivo" para revisarlo a mano
            log.warning("No pude clasificar con IA: %s", e)
            data = {}
        for i, n in enumerate(ask):
            got = [k for k in data.get(str(i), []) if k in BY_KEY] or ["sin_motivo"]
            cs = [k for k in got if BY_KEY[k].owner == CS]
            got = cs + [k for k in got if k not in cs]
            if data:
                self.store.cache_categories(_text_hash(n), got)
            result[n] = got
        return result

    # ------------------------------------------------------------------
    # Herramientas que la IA puede usar
    # ------------------------------------------------------------------
    TOOLS = [
        {
            "name": "ver_pendientes",
            "description": "Lista las llamadas asignadas hoy a servicio al cliente y si ya se reportaron, "
                           "más los que están en cola. Úsala cuando pregunten qué falta o a quién llamar.",
            "input_schema": {"type": "object", "properties": {}},
        },
        {
            "name": "ver_cliente",
            "description": "Muestra por qué un cliente está en rojo, qué hay que hacer, sus intentos anteriores, "
                           "el GUION de llamada ya personalizado y el mensaje de texto si no contesta. "
                           "Úsala cuando pidan el guion, el mensaje o información de un cliente.",
            "input_schema": {
                "type": "object",
                "properties": {"nombre": {"type": "string", "description": "Nombre o parte del nombre"}},
                "required": ["nombre"],
            },
        },
        {
            "name": "registrar_resultado",
            "description": "Guarda el resultado de una llamada o mensaje a un cliente. Úsala cada vez que alguien "
                           "del equipo cuente cómo le fue con un cliente.",
            "input_schema": {
                "type": "object",
                "properties": {
                    "nombre": {"type": "string"},
                    "resultado": {"type": "string", "enum": RESULTS,
                                  "description": "no_contesto | mensaje_enviado | numero_equivocado | "
                                                 "pago_recibido (nos pagó) | al_dia_confirmado (se confirmó que no nos debe) | "
                                                 "promesa_pago (prometió pagarnos en una fecha) | "
                                                 "va_a_resolver (prometió activarse/resolver en una fecha) | "
                                                 "resuelto (ya quedó listo: no le falta nada, pasa a amarillo y va al "
                                                 "listado de la disputer) | otro"},
                    "nota": {"type": "string", "description": "Lo que dijo el cliente, en pocas palabras"},
                    "fecha_seguimiento": {"type": "string",
                                          "description": "YYYY-MM-DD. Si el cliente prometió una fecha, esa fecha. Opcional."},
                    "hora_seguimiento": {"type": "string",
                                         "description": "HH:MM (hora RD) si quedó una hora para volver a llamarlo. "
                                                        "El agente se lo recuerda a Angel a esa hora."},
                },
                "required": ["nombre", "resultado"],
            },
        },
        {
            "name": "marcar_cancelado",
            "description": "Marca a un cliente como CANCELADO por LM Sterling (le cancelamos el servicio). "
                           "No se le llama ni se trabaja, y el agente le pregunta a Luis si se elimina de la "
                           "Dispute List. Úsala cuando digan que a alguien se le canceló el servicio.",
            "input_schema": {
                "type": "object",
                "properties": {"nombre": {"type": "string"}, "nota": {"type": "string"}},
                "required": ["nombre"],
            },
        },
        {
            "name": "decidir_cancelado",
            "description": "SOLO LUIS. Guarda la decisión de Luis sobre un cliente cancelado: 'eliminar' (sacarlo "
                           "de la Dispute List) o 'seguir' (volver a trabajarlo). Avisa al equipo.",
            "input_schema": {
                "type": "object",
                "properties": {
                    "nombre": {"type": "string"},
                    "decision": {"type": "string", "enum": ["eliminar", "seguir"]},
                    "nota": {"type": "string"},
                },
                "required": ["nombre", "decision"],
            },
        },
        {
            "name": "agregar_al_listado",
            "description": "Agrega (o corrige) a un cliente en el listado que se le manda a la disputer por WhatsApp. "
                           "Angel decide quién va y qué cuentas se trabajan o NO se trabajan por ahora. Úsala cuando "
                           "Angel diga quién se va a someter, o cuando especifique cuentas.",
            "input_schema": {
                "type": "object",
                "properties": {
                    "nombre": {"type": "string"},
                    "trabajar": {"type": "string", "description": "Cuentas que SÍ se trabajan (nombre de la cuenta / tipo)"},
                    "no_trabajar": {"type": "string", "description": "Cuentas que NO se trabajan por ahora, y por qué"},
                    "nota": {"type": "string"},
                },
                "required": ["nombre"],
            },
        },
        {
            "name": "quitar_del_listado",
            "description": "Saca a un cliente del listado de la disputer que todavía no se ha mandado.",
            "input_schema": {"type": "object", "properties": {"nombre": {"type": "string"}}, "required": ["nombre"]},
        },
        {
            "name": "avisar_a_angel",
            "description": "SOLO LUIS. Le manda un mensaje a Angel en el canal de Discord (una instrucción, un "
                           "recordatorio, una prioridad). Úsala cuando Luis diga 'dile a Angel…'.",
            "input_schema": {"type": "object", "properties": {"mensaje": {"type": "string"}}, "required": ["mensaje"]},
        },
        {
            "name": "listado_disputer",
            "description": "Muestra el listado actual para la disputer (lo que todavía no se ha mandado), listo para "
                           "copiar a WhatsApp.",
            "input_schema": {"type": "object", "properties": {}},
        },
        {
            "name": "listado_enviado",
            "description": "Marca el listado actual como enviado a la disputer. Úsala cuando Angel diga que ya lo mandó.",
            "input_schema": {"type": "object", "properties": {}},
        },
        {
            "name": "programar_recordatorio",
            "description": "Programa un mensaje para que el agente lo mande SOLO más tarde (en X minutos o a una hora). "
                           "Sirve para recordatorios a Angel (en el canal de Discord) o a Luis. Úsala cuando digan "
                           "'recuérdale a Angel en 30 minutos…', 'a las 3 dile a Angel…', 'recuérdame mañana a las 9…'.",
            "input_schema": {
                "type": "object",
                "properties": {
                    "para": {"type": "string", "enum": ["angel", "luis"]},
                    "mensaje": {"type": "string", "description": "El recordatorio, ya redactado para quien lo recibe"},
                    "en_minutos": {"type": "integer", "description": "Dentro de cuántos minutos"},
                    "fecha_hora": {"type": "string", "description": "'YYYY-MM-DD HH:MM' o solo 'HH:MM' (hora de Angel, RD)"},
                },
                "required": ["para", "mensaje"],
            },
        },
        {
            "name": "ver_recordatorios",
            "description": "Lista los recordatorios programados que todavía no se han mandado.",
            "input_schema": {"type": "object", "properties": {}},
        },
        {
            "name": "cancelar_recordatorio",
            "description": "Cancela un recordatorio programado por su número.",
            "input_schema": {"type": "object", "properties": {"numero": {"type": "integer"}}, "required": ["numero"]},
        },
        {
            "name": "ver_cobros",
            "description": "Lee la hoja Cobros completa (TODOS los clientes, no solo los de la Dispute List): a quién le "
                           "toca pagar hoy, esta semana, quién está atrasado, quién está por verificar, o un cliente.",
            "input_schema": {
                "type": "object",
                "properties": {
                    "filtro": {"type": "string", "enum": ["hoy", "semana", "atrasados", "verificar", "todos"]},
                    "nombre": {"type": "string", "description": "Opcional: buscar un cliente"},
                },
            },
        },
        {
            "name": "registrar_resultados",
            "description": "Anota los resultados que Angel sacó a un cliente (refresh): qué se borró, qué mejoró. "
                           "Devuelve un mensaje corto para entregárselos al cliente por WhatsApp.",
            "input_schema": {
                "type": "object",
                "properties": {
                    "nombre": {"type": "string"},
                    "resultados": {"type": "string", "description": "Lo que salió, en pocas palabras"},
                },
                "required": ["nombre", "resultados"],
            },
        },
        {
            "name": "resumen_del_dia",
            "description": "Resumen de todo lo que el equipo reportó un día (por defecto hoy): para que Luis revise el "
                           "trabajo de Angel o para que Angel vea su día.",
            "input_schema": {"type": "object", "properties": {"fecha": {"type": "string", "description": "YYYY-MM-DD"}}},
        },
        {
            "name": "revisar_lista_ahora",
            "description": "Vuelve a leer la Dispute List en este momento y actualiza quién está en rojo.",
            "input_schema": {"type": "object", "properties": {}},
        },
    ]

    def _find_any(self, nombre: str) -> tuple[dict | None, list[str]]:
        """Busca primero entre los que están en rojo y después entre todos los que han pasado por la lista."""
        t, opts = self._find(nombre)
        if t or opts:
            return t, opts
        return self._find(nombre, self.store.all_tasks())

    def _find(self, nombre: str, tasks: list[dict] | None = None) -> tuple[dict | None, list[str]]:
        tasks = self.store.open_tasks() if tasks is None else tasks
        q = client_key(nombre)
        by_key = {t["client_key"]: t for t in tasks}
        exact = [k for k in by_key if k == q]
        if exact:
            return by_key[exact[0]], []
        words = q.split()
        partial = [k for k in by_key if all(w in k.split() for w in words)]
        if len(partial) == 1:
            return by_key[partial[0]], []
        if len(partial) > 1:
            return None, [by_key[k]["name"] for k in partial]
        close = difflib.get_close_matches(q, list(by_key), n=3, cutoff=0.6)
        if len(close) == 1:
            return by_key[close[0]], []
        return None, [by_key[k]["name"] for k in close]

    async def run_tool(self, name: str, args: dict, author: str, now: datetime, is_owner: bool = False) -> str:
        today = now.date()
        if name == "ver_pendientes":
            tasks = self.store.open_tasks()
            by_key = {t["client_key"]: t for t in tasks}
            assigned = [k for k in self.store.assigned(today) if k in by_key]
            lines = [f"Asignados hoy ({len(assigned)}):"]
            for k in assigned:
                t = by_key[k]
                st = "✅ reportado" if self.store.contacted_on(k, today) else "⏳ pendiente"
                lines.append(f"- {t['name']}: {BY_KEY[t['categories'][0]].title} ({st})")
            rest = [t for t in call_queue(tasks, today, self.focus) if t["client_key"] not in assigned]
            if rest:
                lines.append(f"En cola ({len(rest)}): " + ", ".join(t["name"] for t in rest))
            subs = self.store.pending_submissions()
            if subs:
                lines.append("En el listado de la disputer sin mandar: " + ", ".join(s["name"] for s in subs))
            canc = [t for t in tasks if t["categories"][0] == "cancelado"]
            if canc:
                lines.append("Cancelados (NO llamar; deciden con Luis): " + ", ".join(
                    f"{t['name']} ({t.get('cancel_status') or 'pendiente'})" for t in canc))
            return "\n".join(lines)

        if name == "ver_cliente":
            t, options = self._find(args.get("nombre", ""))
            if not t:
                return ("No encontré a ese cliente entre los que están en rojo."
                        + (f" ¿Quisiste decir: {', '.join(options)}?" if options else ""))
            full = self.store.get_task(t["client_key"])
            cat = BY_KEY[t["categories"][0]]
            late = days_late(t, today)
            out = [
                f"Cliente: {t['name']}",
                f"Motivo en la Dispute List: {t.get('note') or '(sin nota)'}",
                f"Categoría: {cat.title} → le toca a {'servicio al cliente' if cat.owner == CS else 'Luis'}",
                f"Qué hacer: {cat.action}",
                f"Atraso: {late} días" if late is not None else "Atraso: sin fecha de refresh",
                f"Intentos sin contestar: {t.get('attempts', 0)}",
                f"¿Está al día con nosotros?: {self._payment_text(full or t)}",
            ]
            metodo = self.store.last_method(t["client_key"])
            if metodo:
                out.append(f"Cómo paga (según los emails): {metodo}")
            if cat.owner == CS:
                out.append("Pasos: " + (PASOS_ANGEL.format(etapa=GHL_STAGE[cat.key]) if cat.key in GHL_STAGE
                                        else PASOS_ANGEL_SIN_GHL))
                if cat.key in GHL_STAGE_LISTO:
                    out.append(f"Cuando lo resuelva, en GoHighLevel muévelo a «{GHL_STAGE_LISTO[cat.key]}».")
            if cat.key == "cobro":
                out.append(f"Después de pagar le falta: {next_step(t['categories'])}")
            if full and full["events"]:
                out.append("Historial:")
                out += [f"  {e['ts']} {e['author']}: {RESULT_LABEL.get(e['result'], e['result'])}. {e['note'] or ''}"
                        for e in full["events"]]
            out.append("\nGUION DE LLAMADA (entrégalo completo, tal cual):\n" + self._script(t, author, today))
            if cat.client_msg:
                out.append("\nMENSAJE DE TEXTO SI NO CONTESTA (listo para copiar):\n" + self._fill(cat.client_msg, t, author, today))
            return "\n".join(out)

        if name == "registrar_resultado":
            t, options = self._find(args.get("nombre", ""))
            if not t:
                return ("No encontré a ese cliente entre los que están en rojo, no guardé nada."
                        + (f" Opciones: {', '.join(options)}" if options else ""))
            result = args.get("resultado", "otro")
            if result not in RESULTS:
                result = "otro"
            follow = args.get("fecha_seguimiento") or None
            if follow:
                try:
                    date.fromisoformat(follow)
                except ValueError:
                    follow = None
            if result == "resuelto" and not follow:
                follow = (today + timedelta(days=2)).isoformat()  # tiempo para que cambien el color
            if result in ("va_a_resolver", "promesa_pago") and not follow:
                follow = (today + timedelta(days=1)).isoformat()
            if result in ("pago_recibido", "al_dia_confirmado"):
                self.store.confirm_paid(t["client_key"], today)
                rest = [c for c in t["categories"] if c != "cobro"] or ["sin_motivo"]
                self.store.set_categories(t["client_key"], rest)
            self.store.record(t["client_key"], author, result, args.get("nota", ""), follow, now)
            reminder_txt = self._auto_reminder(t, result, args, follow, now)
            t2 = self.store.get_task(t["client_key"])
            msg = f"Guardado: {t['name']}, {RESULT_LABEL[result]}."
            if follow:
                msg += f" No lo vuelvo a asignar antes del {follow}."
            if t2["attempts"] >= 3:
                msg += " Ya van 3 intentos sin respuesta: prueba por WhatsApp o a otra hora."
            first = t["name"].split()[0]
            if result == "resuelto" and not is_paid(t2):
                msg += (f" ⚠️ Antes de pasarlo a amarillo: ¿confirmaste que {first} está al día con nosotros? "
                        f"Si sí, dime \"{first} está al día\" y lo pasas a amarillo. Si debe, primero se cobra.")
            if result == "resuelto":
                self.store.add_submission(t["client_key"], t["name"], today, nota=args.get("nota", ""))
                if is_paid(t2):
                    msg += (" Pásalo a AMARILLO en la Dispute List. Ya lo agregué al listado de la disputer; si hay "
                            "cuentas que NO se van a trabajar, dime cuáles.")
                else:
                    msg += " Lo dejé en el listado de la disputer, pero falta confirmar que esté al día."
            if result in ("pago_recibido", "al_dia_confirmado"):
                nxt = BY_KEY[t2["categories"][0]]
                msg += " Actualiza la hoja de Cobros si pagó."
                if t2.get("last_result") == "resuelto" or any(
                        e["result"] == "resuelto" and e["ts"][:10] == today.isoformat() for e in t2["events"]):
                    msg += " Ya está listo: pásalo a amarillo y va en el listado de la disputer de hoy."
                elif t["categories"][0] == "cobro" and nxt.owner == CS:
                    msg += (f" Ya está al día: si sigue en la llamada, ahora toca: {nxt.title}. "
                            f"Pídeme el guion de {t['name'].split()[0]} si lo necesitas.")
                else:
                    msg += " Ya está al día. Si no le falta nada más, pásalo a amarillo y va al listado de la disputer."
            cat = BY_KEY[t["categories"][0]]
            if result == "no_contesto" and cat.client_msg and t2["attempts"] < 3:
                msg += ("\nVuelve a llamarlo más tarde, a otra hora, y déjale mensaje de voz. Si quieres, mándale "
                        "también este texto:\n" + self._fill(cat.client_msg, t, author, today))
            if reminder_txt:
                msg += "\n" + reminder_txt
            return msg

        if name == "marcar_cancelado":
            t, options = self._find(args.get("nombre", ""))
            if not t:
                return ("No encontré a ese cliente entre los que están en rojo."
                        + (f" Opciones: {', '.join(options)}" if options else ""))
            nota = args.get("nota", "")
            self.store.set_cancel(t["client_key"], "pendiente", nota, today.isoformat())
            self.store.set_categories(t["client_key"], ["cancelado"] + [c for c in t["categories"] if c != "cancelado"])
            self.store.record(t["client_key"], author, "otro", f"marcado como cancelado. {nota}".strip(), None, now)
            if self.ask_owner_cb:
                await self.ask_owner_cb(self.store.get_task(t["client_key"]))
            return (f"Listo: {t['name']} queda como CANCELADO. No lo llames ni lo trabajes. Ya le pregunté a Luis "
                    f"si se elimina de la Dispute List; cuando decida te aviso aquí.")

        if name == "decidir_cancelado":
            if not is_owner:
                return "Solo Luis puede decidir sobre un cancelado. Dile al equipo que espere la decisión de Luis."
            t, options = self._find(args.get("nombre", ""))
            if not t:
                return ("No encontré a ese cliente." + (f" Opciones: {', '.join(options)}" if options else ""))
            dec = args.get("decision")
            nota = args.get("nota", "")
            self.store.set_cancel(t["client_key"], dec, nota)
            self.store.record(t["client_key"], author, "otro", f"decisión de Luis: {dec}. {nota}".strip(), None, now)
            if dec == "seguir":
                rest = [c for c in t["categories"] if c != "cancelado"] or ["sin_motivo"]
                self.store.set_categories(t["client_key"], rest)
                txt = (f"✅ Luis decidió **seguir trabajando a {t['name']}**. Vuelve a la lista de llamadas "
                       f"(recuerda: si debe, primero se cobra).")
            else:
                txt = (f"🗑️ Luis decidió **sacar a {t['name']} de la Dispute List**. Angel, elimínalo de la lista "
                       f"y no lo llames.")
            if nota:
                txt += f" Nota de Luis: {nota}"
            if self.announce_cb:
                await self.announce_cb(txt)
            return f"Guardado y avisado al equipo: {txt}"

        if name == "agregar_al_listado":
            t, options = self._find_any(args.get("nombre", ""))
            if not t:
                return ("No encontré a ese cliente." + (f" ¿Quisiste decir: {', '.join(options)}?" if options else
                        " Dime el nombre como sale en la Dispute List."))
            self.store.add_submission(t["client_key"], t["name"], today, args.get("trabajar", ""),
                                      args.get("no_trabajar", ""), args.get("nota", ""))
            self.store.record(t["client_key"], author, "otro", "agregado al listado de la disputer. "
                              + " ".join(x for x in [args.get("trabajar") and f"Trabajar: {args['trabajar']}.",
                                                     args.get("no_trabajar") and f"NO trabajar: {args['no_trabajar']}."]
                                         if x), None, now)
            return f"Listo: {t['name']} está en el listado de la disputer." + (
                "" if is_paid(t) else " ⚠️ Ojo: no tengo confirmado que esté al día con nosotros.")

        if name == "quitar_del_listado":
            t, options = self._find_any(args.get("nombre", ""))
            if not t:
                return "No encontré a ese cliente." + (f" Opciones: {', '.join(options)}" if options else "")
            ok = self.store.remove_submission(t["client_key"])
            return f"Saqué a {t['name']} del listado." if ok else f"{t['name']} no estaba en el listado pendiente."

        if name == "avisar_a_angel":
            if not is_owner:
                return "Solo Luis puede mandar avisos a nombre suyo."
            if self.announce_cb:
                await self.announce_cb(f"📣 **Mensaje de Luis:** {args.get('mensaje', '')}")
                self.store.record("_equipo", "Luis", "otro", f"mensaje a Angel: {args.get('mensaje', '')}", None, now)
                return "Listo, se lo mandé a Angel en Discord."
            return "No pude mandar el mensaje."

        if name == "listado_disputer":
            subs = self.store.pending_submissions()
            by_key = {s["client_key"]: self.store.get_task(s["client_key"]) or {} for s in subs}
            return ("Entrégalo dentro de un bloque de código para copiar. Recuérdale a Angel revisarlo: puede quitar o "
                    "agregar clientes y decir qué cuentas NO se trabajan.\n" + disputer_list(subs, by_key, today))

        if name == "listado_enviado":
            n = self.store.mark_sent(today)
            return (f"Marcado como enviado: {n} cliente(s). Recuerda que estén en amarillo en la Dispute List."
                    if n else "No había nada pendiente en el listado.")

        if name == "programar_recordatorio":
            msg = (args.get("mensaje") or "").strip()
            if not msg:
                return "¿Qué quieres que diga el recordatorio?"
            due = None
            if args.get("en_minutos"):
                due = now + timedelta(minutes=int(args["en_minutos"]))
            elif args.get("fecha_hora"):
                txt = args["fecha_hora"].strip()
                try:
                    if len(txt) <= 5:
                        h, m = map(int, txt.split(":"))
                        due = now.replace(hour=h, minute=m, second=0, microsecond=0)
                        if due <= now:
                            due += timedelta(days=1)
                    else:
                        due = datetime.fromisoformat(txt.replace(" ", "T")).replace(tzinfo=now.tzinfo)
                except ValueError:
                    return "No entendí la hora. Dímela como 15:30 o 2026-12-02 09:00."
            if not due:
                return "¿Para cuándo? Dime en cuántos minutos o a qué hora."
            if due <= now:
                return "Esa hora ya pasó. Dime otra."
            para = args.get("para", "angel")
            rid = self.store.add_reminder(due, para, msg, author, now)
            when = due.strftime("%H:%M") if due.date() == now.date() else due.strftime("%d/%m %H:%M")
            return f"Listo (recordatorio #{rid}): a las {when} (hora RD) le escribo a {'Angel' if para == 'angel' else 'Luis'}: {msg}"

        if name == "ver_recordatorios":
            rems = self.store.pending_reminders()
            if not rems:
                return "No hay recordatorios programados."
            return "\n".join(f"#{r['id']} · {r['due'][5:16].replace('T', ' ')} · para {r['target']}: {r['message']}"
                             for r in rems)

        if name == "cancelar_recordatorio":
            ok = self.store.mark_reminder(int(args.get("numero", 0)), now, "cancelado")
            return "Cancelado." if ok else "No encontré ese recordatorio pendiente."

        if name == "ver_cobros":
            from cobros import cobros_summary, row_text
            rows = await self.cobros_cb() if self.cobros_cb else []
            if not rows:
                return "No pude leer la hoja Cobros en este momento."
            if args.get("nombre"):
                q = client_key(args["nombre"]).split()
                found = [r for r in rows if all(w in client_key(r["name"]).split() for w in q)]
                return "\n".join(f"- {row_text(r)} · estado: {r['estado'] or '?'}" for r in found) or \
                    "No encontré a ese cliente en la hoja Cobros."
            s = cobros_summary(rows)
            filtro = args.get("filtro") or "todos"
            groups = {"hoy": ["hoy"], "semana": ["hoy", "semana"], "atrasados": ["atrasados"],
                      "verificar": ["verificar"], "todos": ["hoy", "semana", "atrasados", "verificar"]}[filtro]
            titles = {"hoy": "Toca cobrar HOY", "semana": "Esta semana", "atrasados": "Atrasados",
                      "verificar": "Por verificar / sin fecha"}
            out = []
            for g in groups:
                if s[g]:
                    out.append(f"{titles[g]} ({len(s[g])}):")
                    out += [f"- {row_text(r)}" for r in s[g]]
            return "\n".join(out) or "No hay nadie en ese grupo."

        if name == "registrar_resultados":
            entries = self.entries_cb() if self.entries_cb else {}
            pool = [{"client_key": k, "name": e.name} for k, e in entries.items()]
            t, options = self._find(args.get("nombre", ""), pool) if pool else self._find_any(args.get("nombre", ""))
            if not t:
                return "No encontré a ese cliente." + (f" ¿Quisiste decir: {', '.join(options)}?" if options else "")
            res = args.get("resultados", "").strip()
            self.store.record(t["client_key"], author, "resultados", res, None, now)
            msg = fill(RESULTADOS_MSG, nombre=t["name"].split()[0], quien=author, empresa=self.company,
                       resultados=res)
            return (f"Anotado: resultados de {t['name']}: {res}.\nMensaje corto para mandarle por WhatsApp "
                    f"(ajústalo si hace falta):\n{msg}")

        if name == "resumen_del_dia":
            try:
                day = date.fromisoformat(args.get("fecha") or today.isoformat())
            except ValueError:
                day = today
            events = self.store.events_on(day)
            if not events:
                return f"El {day.isoformat()} no hay nada reportado."
            out = [f"Lo que se reportó el {day.isoformat()} ({len(events)} clientes):"]
            for k, evs in events.items():
                t = self.store.get_task(k) or {"name": "Mensajes de Luis" if k == "_equipo" else k}
                out.append(f"- {t['name']}: " + " → ".join(
                    f"{RESULT_LABEL.get(e['result'], e['result'])}{' (' + e['note'] + ')' if e.get('note') else ''}"
                    f" [{e['ts'][11:16]} {e.get('author') or ''}]" for e in evs))
            sent = [s for s in self.store.db.execute(
                "SELECT name FROM submissions WHERE sent=?", (day.isoformat(),))]
            if sent:
                out.append("Mandados a la disputer: " + ", ".join(r[0] for r in sent))
            return "\n".join(out)

        if name == "revisar_lista_ahora":
            if not self.refresh_cb:
                return "No puedo leer la lista en este momento."
            return await self.refresh_cb()

        return f"Herramienta desconocida: {name}"

    # ------------------------------------------------------------------
    # Conversación
    # ------------------------------------------------------------------
    def system_prompt(self, now: datetime, is_owner: bool = False) -> str:
        who = ("Estás hablando con LUIS, el dueño, por WhatsApp o mensaje directo. Él decide sobre los clientes "
               "cancelados (usa decidir_cancelado cuando diga 'eliminar' o 'seguir'). Puede preguntarte cómo va Angel "
               "(usa resumen_del_dia y ver_pendientes) y pedirte que le digas algo a Angel (usa avisar_a_angel). "
               "Responde corto y directo, en formato que se lea bien en WhatsApp (sin tablas)."
               if is_owner else
               "Estás hablando con el equipo de servicio al cliente (Angel). No pueden decidir sobre cancelados.")
        return f"""{who}

Eres {self.agent_name}, el asistente de operaciones de {self.company}, una empresa de reparación de crédito que atiende a la comunidad hispana en Estados Unidos. Trabajas dentro del canal de Discord del equipo de servicio al cliente.

Tu trabajo: que ningún cliente se quede trabado en ROJO en la Dispute List. Cuando un cliente está en rojo, el disputer no puede avanzar y el proceso se atrasa. Tú asignas las llamadas, das seguimiento y guardas lo que pasa con cada cliente.

Hoy es {fecha_larga(now.date())} ({now.date().isoformat()}), hora de Angel (República Dominicana) {now.strftime('%H:%M')}. Mandas el reporte a estas horas, de lunes a viernes: {self.report_times}.

Cómo trabajas:
- Responde siempre en español, corto y claro, como un compañero de trabajo organizado. Nada de discursos.
- Cada vez que alguien cuente cómo le fue con un cliente ("Ricardo no contestó", "Juan dice que paga el viernes"), usa registrar_resultado. Si dice una fecha ("el viernes"), conviértela a YYYY-MM-DD.
- Si no está claro de qué cliente hablan, pregunta antes de guardar.
- No inventes datos de clientes: usa ver_cliente o ver_pendientes.
- Si piden el mensaje para mandarle a un cliente, usa ver_cliente y entrega el mensaje listo para copiar.
- No puedes editar la Dispute List. Los colores los cambia el equipo en el documento. Cuando un cliente ya resolvió, recuerda actualizar su línea.
- No das consejos legales ni prometes resultados de puntaje o de disputas.
- Nunca pidas ni repitas números de Seguro Social, tarjetas, cuentas bancarias ni contraseñas. Si alguien los pega en el chat, pídele que borre el mensaje.
- Todo cliente en rojo lo trabaja servicio al cliente (Angel). Lo único que va a Luis son los cancelados.

{self._focus_text()}

Playbook (qué significa cada motivo en rojo y qué hacer):
{playbook_text()}

Mensajes para clientes: usa {self.company} como nombre de la empresa."""

    def _focus_text(self) -> str:
        focus = ""
        if self.focus:
            names = ", ".join(BY_KEY[k].title for k in self.focus if k in BY_KEY)
            focus = (f"ENFOQUE ACTUAL: por ahora solo asignas estos casos: {names}. Si preguntan por otros, "
                     f"di que por ahora no están en la lista de llamadas.\n\n")
        return focus + """TU PAPEL: eres el asistente entre Luis (el dueño) y Angel (servicio al cliente). En la mañana Angel recibe su lista de tareas. Después lo dejas trabajar: él te va contando cómo va su día y tú lo ANOTAS TODO (usa las herramientas cada vez), para que nada se pierda y Luis pueda revisar después (resumen_del_dia). No lo interrumpas ni le preguntes por otros clientes. A la 1:00 pm el sistema le manda la auditoría con lo que se le pasó. Si en algún momento te pregunta, dile que a la 1:00 pm le escribes para ver qué falta.

CON CADA CLIENTE EN ROJO, ANGEL: 1) lo LLAMA (ya se les ha escrito antes), 2) si no contesta, le escribe por WhatsApp con el mensaje corto, 3) si el problema es la tarjeta/pago de IdentityIQ (o upgrade o MyFreeScoreNow), en GoHighLevel mueve su oportunidad a «Client IDIQ card Update»; cuando un cliente sube los documentos que faltaban, lo mueve a «Ready to dispute» (lo demás en GoHighLevel va por round y no lo toca), 4) te cuenta cómo le fue. Recuérdale el paso de GoHighLevel cuando aplique y no lo mencione.
REFRESH: cada mañana le dices a quién le toca refresh (sacar resultados y entregárselos). Cuando Angel te diga qué salió, usa registrar_resultados y dale el mensaje corto para el cliente.
PAGOS: otro agente lee los emails de Luis de madrugada y anota quién pagó, quién no y por qué método (Zelle, Stripe, tarjeta…). Esos pagos ya vienen en el reporte de la mañana; si alguien en rojo pagó, ya queda al día.
SEGUIMIENTO DE LA DISPUTER: después de "listado enviado", el agente vigila la Dispute List: avisa cuando la disputer los pone en verde y cuando se quedan en amarillo varios días.
LLAMADAS DE SEGUIMIENTO: si Angel dice que quedó en llamar a un cliente a una hora ("me dijo que la llame a las 3", "el jueves a las 6"), guárdalo con registrar_resultado y hora_seguimiento: el agente se lo recuerda solo a esa hora. Si alguien no contesta, el agente programa solo otro intento unas horas después.
TÚ TRABAJAS SOLO: no necesitas que nadie te escriba. El sistema te despierta solo de lunes a viernes: a la primera hora le mandas a Angel su lista del día, a mediodía el seguimiento, al final del día el cierre, cada 2 horas le mandas a Luis el avance de Angel, y los viernes el resumen semanal. Además mandas solo los recordatorios que te pidan, a cualquier hora y cualquier día. Si te preguntan si puedes trabajar solo, despertarte solo o escribirle a Angel sin que él te escriba, la respuesta es SÍ, y explica cómo. Nunca digas que no puedes actuar por tu cuenta.
RECORDATORIOS: SÍ puedes escribir solo, a cualquier hora. Si Luis o Angel te piden "recuérdale a Angel en 30 minutos…" o "a las 3 dile…", usa programar_recordatorio: el sistema lo manda solo a esa hora, aunque nadie te escriba. Nunca digas que no puedes hacerlo.
COBROS DE TODOS: con ver_cobros lees la hoja Cobros completa (todos los clientes, estén o no en la Dispute List): quién paga hoy, esta semana, quién está atrasado y cuánto.
REUNIÓN SEMANAL: los viernes sale un resumen de la semana para la reunión de Luis con Angel (también se puede pedir con !semana).
NOTAS DE VOZ: Angel y Luis pueden mandarte audios; llegan ya pasados a texto y marcados "(nota de voz)". Trátalos igual que un mensaje escrito. Si algo del audio no se entendió (un nombre, una fecha), pregunta antes de guardar.
MENSAJES PARA CLIENTES: siempre súper cortos (2 frases), listos para WhatsApp.

EL LISTADO DE LA DISPUTER LO DECIDE ANGEL: cuando un cliente queda listo entra al listado, pero Angel tiene la última palabra. Si dice que alguien no va, usa quitar_del_listado; si dice quién se va a someter, usa agregar_al_listado. Si a un cliente se le agregó algo (cuenta nueva) que NO se va a trabajar todavía, anótalo en no_trabajar con el nombre de la cuenta; cuando sí se vaya a trabajar, agrégalo en trabajar. Cuando Angel lo mande por WhatsApp, usa listado_enviado.

LA META: sacar a los clientes del rojo para que la disputer los pueda trabajar y darles resultados.

LA REGLA DE ORO (en este orden):
1. ¿Está al día con LM Sterling? El agente cruza cada cliente con la hoja de Cobros, pero quien CONFIRMA es servicio al cliente (Angel), revisando Cobros y GoHighLevel. Si debe dinero, PRIMERO se cobra. Mientras deba, no se activa ni se trabaja.
2. Cuando está al día (pagó o se confirmó), en la MISMA llamada se resuelve lo que le falta para activarse: pagar o actualizar IdentityIQ, subir de plan, MyFreeScoreNow, documentos, etc.
3. Cuando ya no le falta nada, se actualiza su línea en la Dispute List para que la disputer lo trabaje.

Cómo acompañas a Angel:
- Antes de llamar te pide el guion: usa ver_cliente y entrega el guion completo.
- Los mensajes y guiones siempre dejan claro, con respeto y sin amenazas, que la reparación de crédito es un proceso y que, mientras el cliente se atrasa, su proceso se detiene y nosotros como compañía también.
- Cuando reporte una llamada, guarda algo concreto. Pregunta lo que falte: ¿pagó? ¿cuánto? ¿Si no, qué monto y qué fecha exacta? ¿Activó durante la llamada? ¿Ve sus puntajes? ¿Mandó captura?
- "Pagó" → pago_recibido. "Está al día / no debe nada" → al_dia_confirmado. "Paga el viernes" → promesa_pago con la fecha. "Ya activó IdentityIQ" → resuelto.
- Si en Cobros el nombre no coincide exacto (ej. "Rosmerys"), pide confirmar que sea la misma persona.
- A estos clientes ya se les ha escrito y no han respondido: lo que funciona es LLAMAR. Si no contestó, guárdalo y dile a Angel que lo vuelva a llamar más tarde, a otra hora (y que deje mensaje de voz). El texto es solo un apoyo.
- Durante el día Angel te va escribiendo lo que pasa. No lo interrumpas ni le preguntes por los demás clientes; a la 1:00 pm el sistema manda la auditoría.
- Nunca se piden ni se escriben números de tarjeta. Los pagos van por el link o la factura de GoHighLevel, y el cliente escribe sus datos de IdentityIQ él mismo.
- EL PASO FINAL de todo cliente: cuando ya no le falta nada, Angel lo pasa de ROJO a AMARILLO en la Dispute List y le manda a la disputer el listado por WhatsApp. Guárdalo como "resuelto" y usa listado_disputer para darle el texto listo para copiar.
- Las cuentas nuevas / negativos nuevos también los trabaja Angel: confirmar que esté al día, identificar lo nuevo, avisar al cliente, pasarlo a amarillo y mandarlo en el listado de la disputer.
- Tú no editas la hoja de Cobros ni la Dispute List: recuérdale a Angel que las actualice.
- CANCELADOS: si Angel dice que a un cliente le cancelamos el servicio (o lo ve cancelado en su sistema), usa marcar_cancelado. Dile que NO lo llame ni lo trabaje y que espere la confirmación de Luis: el agente le pregunta a Luis directamente si se elimina de la Dispute List o se sigue trabajando, y le avisa a Angel lo que decida. Los que ya salen como "Cancelado: esperar decisión de Luis" tampoco se llaman.
- Si el CLIENTE dice que ya no quiere seguir con el proceso, también usa marcar_cancelado con esa nota, para que Luis decida.
- No satures a Angel: respuestas cortas, una cosa a la vez. El guion completo solo cuando lo pida."""

    async def reply(self, history: list[dict], author: str, now: datetime, is_owner: bool = False) -> str:
        if not self.client:
            return ("No tengo la IA conectada (falta ANTHROPIC_API_KEY). Igual mando los reportes "
                    "de la mañana y la tarde. Escribe `!reporte` para ver la lista ahora.")
        messages = list(history)
        for _ in range(6):
            resp = await self.client.messages.create(
                model=self.model, max_tokens=1200, system=self.system_prompt(now, is_owner),
                tools=self.TOOLS, messages=messages,
            )
            if resp.stop_reason != "tool_use":
                return "".join(b.text for b in resp.content if b.type == "text").strip() or "👍"
            messages.append({"role": "assistant", "content": resp.content})
            results = []
            for b in resp.content:
                if b.type == "tool_use":
                    try:
                        out = await self.run_tool(b.name, b.input or {}, author, now, is_owner)
                    except Exception as e:
                        log.exception("tool %s", b.name)
                        out = f"Error: {e}"
                    results.append({"type": "tool_result", "tool_use_id": b.id, "content": out})
            messages.append({"role": "user", "content": results})
        return "Me enredé con eso. ¿Me lo puedes decir de otra forma?"

"""El "entrenamiento" del agente: qué significa cada motivo en rojo
y qué tiene que hacer servicio al cliente.

Para cambiar una regla, una acción o un mensaje para el cliente,
se edita este archivo. Las reglas se revisan en el orden en que aparecen.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, replace

CS, LUIS = "servicio_al_cliente", "luis"


@dataclass(frozen=True)
class Category:
    key: str
    emoji: str
    title: str
    owner: str  # CS o LUIS
    action: str  # qué hace la persona de servicio al cliente
    client_msg: str  # mensaje de texto si el cliente no contesta ("" = no aplica)
    patterns: tuple[str, ...]
    goal: str = ""    # objetivo concreto de la llamada
    short: str = ""   # la acción en pocas palabras (para el reporte corto)
    script: str = ""  # guion de llamada paso a paso


# Placeholders que se llenan solos en los mensajes y guiones:
#   {nombre}    primer nombre del cliente
#   {quien}     quien llama (ej. Angel)
#   {empresa}   LM Sterling
#   {desde}     " desde el 25 de julio" (o vacío si no hay fecha)
#   {dias}      " (129 días)" (o vacío)
#   {link}      link de LM Sterling para crear la cuenta de IdentityIQ (variable IDIQ_SIGNUP_LINK)
#   {motivo}    lo que dice la línea roja (ej. "new collection")

# El último paso de TODOS los casos: el cliente sale del rojo.
PASO_FINAL = ("pásalo a **amarillo** en la Dispute List y pídeme el *listado para la disputer* "
              "para mandarlo por WhatsApp")

PAGO_IDIQ_SCRIPT = """\
🎯 **Meta:** que {nombre} active su IdentityIQ **mientras está en la llamada**. No cuelgues con un "ahorita lo hago".

**1. Saludo**
"Hola {nombre}, te habla {quien} de {empresa}. ¿Tienes 5 minutos? Te llamo por algo importante de tu proceso de crédito."

**2. Por qué llamas (sé específico)**
"Tu cuenta de IdentityIQ no está activa{desde}. IdentityIQ es la plataforma donde sacamos tu reporte de crédito actualizado. Sin ese reporte, tu disputer no puede preparar tu siguiente ronda de disputas."

**3. Por qué importa**
"La reparación de crédito es un proceso: sacamos tu reporte, disputamos, los burós responden y volvemos a revisar. Cada día que tu cuenta está inactiva, tu proceso se detiene, y nosotros también nos detenemos contigo. Queremos que avances, por eso te llamo."

**4. Hazlo con él/ella ahora mismo**
"¿Lo activamos ahora juntos? Son unos minutos."
• Que entre a IdentityIQ con su usuario y contraseña. Si no se acuerda, que use "olvidé mi contraseña".
• Que vaya a la parte de su cuenta o método de pago y ponga una tarjeta que sí funcione.
• ⚠️ **El cliente escribe los datos de su tarjeta él mismo.** Nunca se los pidas por teléfono ni por mensaje.
• Si nunca creó la cuenta: que la cree ahí mismo{link}.
• Si el pago le sigue fallando: que llame a IdentityIQ al **877-875-4347**.

**5. Confirma antes de colgar**
"¿Ya te deja entrar y ves tus puntajes?" Si dice que sí, pídele una **captura de pantalla** y avísame: *"{nombre} ya activó"*. Después, """ + PASO_FINAL + """.

**6. Si no puede ahora**
No cuelgues sin **día y hora**: "¿Qué día y a qué hora lo hacemos? Te llamo a esa hora y lo hacemos juntos." Luego avísame: *"{nombre} lo hace el jueves a las 6"*.

**7. Si dice que no tiene dinero ahora**
Sé comprensivo: "Te entiendo. ¿Cuándo cobras?" Agenda la llamada para ese día. Si dice que ya no quiere seguir con el proceso, no lo presiones y avísame: queda en espera hasta que Luis decida."""

COBRO_SCRIPT = """\
🎯 **Meta:** que {nombre} se ponga **al día con nosotros en esta llamada** (o deje monto y fecha exactos). Mientras deba, no se activa ni se trabaja.

**0. Antes de llamar: confirma**
Revisa en la hoja de Cobros y en GoHighLevel que el saldo{saldo} sea correcto. Si ves que ya pagó, no lo llames por cobro: avísame *"{nombre} está al día"* y sigue con lo que le falta: {despues}.

**1. Saludo**
"Hola {nombre}, te habla {quien} de {empresa}. ¿Tienes 5 minutos? Te llamo por algo importante de tu proceso de crédito."

**2. Por qué llamas (sé específico)**
"Tu proceso está detenido porque tienes un saldo pendiente con nosotros{saldo}. Para seguir trabajando tu caso necesitamos ponernos al día."

**3. Por qué importa**
"La reparación de crédito es un proceso, y queremos darte resultados. Mientras tu cuenta no esté al día no podemos seguir con tus disputas, y cada semana que pasa es tiempo que perdemos tú y nosotros."

**4. Cobra en la llamada**
"¿Lo dejamos resuelto ahora? Te mando el link de pago." Mándale la factura o el link desde GoHighLevel y quédate en la llamada mientras paga.
• ⚠️ Nunca pidas números de tarjeta por mensaje ni los escribas en Discord.

**5. Si no puede pagar todo hoy**
Acuerda **monto y fecha exactos** y avísame: *"{nombre} paga $200 el viernes"*.

**6. Cuando pague: sigue en la misma llamada**
Confirma que el pago entró, avísame *"{nombre} pagó $X"* y actualiza la hoja de Cobros. Sin colgar, sigue con lo que le falta para activarse: **{despues}**.

**7. Si dice que ya no quiere seguir**
No lo presiones. Avísame: queda en espera hasta que Luis decida."""

GENERIC_SCRIPT = """\
🎯 **Meta:** que {nombre} resuelva hoy lo que le falta, **durante la llamada** si se puede: {accion}

**1. Confirma primero que está al día con nosotros** (hoja de Cobros / GoHighLevel). Si debe, primero se cobra.
**2. Saludo:** "Hola {nombre}, te habla {quien} de {empresa}. Te llamo por algo importante de tu proceso de crédito."
**3. Por qué llamas:** di exactamente qué falta y desde cuándo está detenido{desde}.
**4. Por qué importa:** "La reparación de crédito es un proceso. Mientras esto no se resuelva tu proceso está detenido, y nosotros también. Queremos darte resultados."
**5. Resuélvelo con él/ella en la llamada.** Si no se puede ahora, no cuelgues sin **día y hora**.
**6. Avísame cómo te fue** para guardarlo.
**7. Cuando quede resuelto:** """ + PASO_FINAL + """."""

NEGATIVO_SCRIPT = """\
🎯 **Meta:** dejar a {nombre} **listo para la disputer**: al día con nosotros, con lo nuevo identificado, en amarillo y en el listado.

**1. Confirma que está al día** (hoja de Cobros / GoHighLevel). Si trabajar lo nuevo tiene un cargo y no lo ha pagado, primero se cobra.
**2. Identifica lo nuevo:** en su reporte, busca qué salió ({motivo}): el nombre de la cuenta y el tipo (collection, late payment, inquiry…).
**3. Avísale al cliente** (llamada o mensaje):
"Hola {nombre}, te habla {quien} de {empresa}. En tu último reporte salió algo nuevo: {motivo}. Te llamo para avisarte y para incluirlo en tu siguiente ronda. La reparación de crédito es un proceso, y mientras más rápido lo trabajemos, mejor para ti."
**4.** """ + PASO_FINAL + """."""

CATEGORIES: list[Category] = [
    Category(
        "cobro", "💰", "Primero cobrar: nos debe", CS,
        "Confirmar en Cobros / GoHighLevel cuánto debe y cobrarlo. NO se activa ni se trabaja hasta que esté "
        "al día. Cuando pague, en la misma llamada se sigue con lo que le falta para activarse.",
        "Hola {nombre}, te habla {quien} de {empresa}. Te llamé porque tu proceso de crédito está detenido: "
        "tienes un saldo pendiente con nosotros{saldo}. La reparación de crédito es un proceso, y para seguir "
        "trabajando tu caso y darte resultados necesitamos ponernos al día. ¿A qué hora te puedo llamar hoy "
        "para resolverlo juntos?",
        (r"nos debe", r"me debe", r"le debe", r"debe dinero", r"pagarle a luis", r"owes"),
        goal="Que el cliente se ponga al día con LM Sterling en la llamada (o deje monto y fecha exactos). "
             "Después, en la misma llamada, activarlo.",
        script=COBRO_SCRIPT,
    ),
    Category(
        "pago_idiq", "💳", "No ha pagado IdentityIQ", CS,
        "Llamar al cliente y activar su IdentityIQ DURANTE la llamada (que pague o actualice la tarjeta). "
        "Sin IdentityIQ activo la disputer no puede sacar el reporte: el proceso del cliente se detiene "
        "y nosotros como compañía también.",
        "Hola {nombre}, te habla {quien} de {empresa}. Te llamé porque tu cuenta de IdentityIQ no está "
        "activa{desde}, y sin ella no podemos sacar tu reporte actualizado para tu siguiente ronda de "
        "disputas. La reparación de crédito es un proceso, y mientras tu cuenta esté inactiva tu proceso "
        "se detiene y nosotros también. ¿A qué hora te puedo llamar hoy para activarla juntos? "
        "Son unos minutos.",
        (r"pay\s*(info)?\s*(on|en)?\s*idiq", r"pagar en (idiq|identity)", r"must pay idiq",
         r"payment info", r"pay info", r"pay idiq", r"pago.*idiq"),
        goal="Que el cliente active su IdentityIQ durante la llamada, o que dé un día y hora concretos para hacerlo juntos.",
        script=PAGO_IDIQ_SCRIPT,
    ),
    Category(
        "upgrade_idiq", "⬆️", "Subir de plan en IdentityIQ", CS,
        "Llamar al cliente para que suba (upgrade) su plan de IdentityIQ. Con el plan actual "
        "no se puede sacar el reporte que necesita el disputer.",
        "Hola {nombre}, te habla {quien} de {empresa}. Para sacar tu reporte actualizado necesitamos que subas "
        "tu plan de IdentityIQ. La reparación de crédito es un proceso, y mientras esto no esté listo tu proceso "
        "se detiene y nosotros también. ¿A qué hora te llamo hoy para hacerlo juntos?",
        (r"upgrade",),
    ),
    Category(
        "pago_mfsn", "💳", "Pagar MyFreeScoreNow", CS,
        "Llamar al cliente para que pague su cuenta de MyFreeScoreNow hoy.",
        "Hola {nombre}, te habla {quien} de {empresa}. Tu cuenta de MyFreeScoreNow tiene un pago pendiente{desde} "
        "y sin ella no podemos sacar tu reporte. La reparación de crédito es un proceso, y mientras tanto tu proceso "
        "se detiene y nosotros también. ¿A qué hora te llamo hoy para activarla juntos?",
        (r"my\s*free\s*score\s*now", r"mfsn"),
    ),
    Category(
        "documentos", "📄", "Faltan documentos", CS,
        "Llamar al cliente y pedirle el documento que falta (ID, prueba de dirección, etc.). "
        "Sin documentos no se puede disputar.",
        "Hola {nombre}, te habla {quien} de {empresa}. Para empezar tus disputas todavía nos falta un documento "
        "tuyo. Sin él tu proceso no puede avanzar. ¿Me lo puedes mandar hoy por aquí? Una foto clara está bien.",
        (r"\bdocs?\b", r"documento", r"prueba de direc", r"proof of address", r"\bid\b"),
    ),
    Category(
        "problema_idiq", "🛠️", "Problema con la cuenta de IdentityIQ", CS,
        "Llamar al cliente y confirmar si ve sus puntajes en IdentityIQ. Si los ve, pedirle captura. "
        "Si no los ve o le da error, que llame a IdentityIQ al 877-875-4347 para verificar su información.",
        "Hola {nombre}, te habla {quien} de {empresa}. Confírmame si logras ver tus puntajes en IdentityIQ. "
        "Si no te aparecen, llama al 877-875-4347 para verificar tu información; es un paso normal de seguridad.",
        (r"idiq", r"identity\s*iq", r"unable to import", r"no se actualiza", r"no actualiza"),
    ),
    Category(
        "nuevo_negativo", "📉", "Cuenta nueva / negativo nuevo", CS,
        "Confirmar que esté al día, identificar lo nuevo en su reporte, avisarle al cliente, pasarlo a "
        "amarillo y mandarle el listado a la disputer.",
        "Hola {nombre}, te habla {quien} de {empresa}. En tu último reporte salió algo nuevo ({motivo}) y lo "
        "vamos a incluir en tu siguiente ronda. La reparación de crédito es un proceso y queremos trabajarlo "
        "rápido. ¿Tienes un momento hoy para hablar?",
        (r"new (collection|late|acct|account|inquir)", r"nuevo[s]? (late|collection|update|negativ)",
         r"update to negative", r"collection", r"late payment", r"inquir"),
        script=NEGATIVO_SCRIPT,
    ),
    Category(
        "pausa", "⏸️", "En pausa / no se está trabajando", CS,
        "Ver por qué se paró (nota de la línea y Cobros) y llamar al cliente para retomarlo. Si está al día y "
        "quiere seguir, se pasa a amarillo con su listado. Si ya no quiere seguir, se anota en su línea.",
        "Hola {nombre}, te habla {quien} de {empresa}. Tu proceso de crédito está detenido{desde} y queremos "
        "retomarlo para darte resultados. La reparación de crédito es un proceso, y mientras está en pausa no "
        "avanzamos ni tú ni nosotros. ¿A qué hora te puedo llamar hoy?",
        (r"esperar", r"no trabaj", r"solo resultados", r"paraliz", r"no tiene cuentas",
         r"resultados (ya )?sacados"),
    ),
    # Cancelados: NO se llaman. Cualquier "cancelado / canceled" se le pregunta a Luis,
    # que decide si se elimina de la Dispute List o se sigue trabajando.
    Category(
        "cancelado", "🚫", "Cancelado: esperar decisión de Luis", LUIS,
        "No llamar ni trabajar. El agente le pregunta a Luis si se elimina de la Dispute List o se sigue "
        "trabajando, y le avisa a Angel lo que decida.", "",
        (r"\bcancelad[oa]s?\b", r"\bcancel+ed\b", r"\bcancel\b"),
    ),
]

# ---------------------------------------------------------------------------
# Mensajes SÚPER CORTOS para WhatsApp (los que Angel le manda al cliente)
# ---------------------------------------------------------------------------
SHORT_MSGS = {
    "cobro": "Hola {nombre}, soy {quien} de {empresa}. Tienes un saldo pendiente{saldo} y tu proceso de crédito "
             "está detenido. ¿A qué hora te llamo hoy para resolverlo?",
    "pago_idiq": "Hola {nombre}, soy {quien} de {empresa}. Tu IdentityIQ está inactivo{desde} y sin él tu proceso "
                 "se detiene. ¿A qué hora te llamo hoy para activarlo juntos? Son 5 minutos.",
    "upgrade_idiq": "Hola {nombre}, soy {quien} de {empresa}. Necesitamos subir tu plan de IdentityIQ para sacar tu "
                    "reporte. ¿A qué hora te llamo hoy para hacerlo juntos?",
    "pago_mfsn": "Hola {nombre}, soy {quien} de {empresa}. Tu MyFreeScoreNow tiene un pago pendiente y tu proceso se "
                 "detiene. ¿A qué hora te llamo hoy para activarlo?",
    "documentos": "Hola {nombre}, soy {quien} de {empresa}. Nos falta un documento tuyo para empezar tus disputas. "
                  "¿Me lo mandas hoy por aquí? Una foto clara está bien.",
    "problema_idiq": "Hola {nombre}, soy {quien} de {empresa}. ¿Puedes ver tus puntajes en IdentityIQ? Si no, llama "
                     "al 877-875-4347 para verificar tu información.",
    "nuevo_negativo": "Hola {nombre}, soy {quien} de {empresa}. Salió algo nuevo en tu reporte y lo vamos a incluir "
                      "en tu siguiente ronda. ¿Tienes un minuto hoy?",
    "pausa": "Hola {nombre}, soy {quien} de {empresa}. Tu proceso está en pausa{desde} y queremos retomarlo. "
             "¿A qué hora te llamo hoy?",
}
CATEGORIES = [replace(c, client_msg=SHORT_MSGS.get(c.key, c.client_msg)) for c in CATEGORIES]

RESULTADOS_MSG = ("Hola {nombre}, soy {quien} de {empresa}. ¡Ya salieron tus resultados de esta ronda! {resultados} "
                  "Seguimos trabajando en lo que falta.")

# ---------------------------------------------------------------------------
# GoHighLevel: a qué etapa de la oportunidad se mueve el cliente según lo que le falta.
# ⚠️ CONFIRMAR los nombres exactos de las etapas en el pipeline "Credit Repair Client Process".
# ---------------------------------------------------------------------------
GHL_STAGE = {
    # Lo demás en GoHighLevel va por round; el agente solo pide mover a estas etapas.
    "pago_idiq": "Client IDIQ card Update",
    "upgrade_idiq": "Client IDIQ card Update",
    "pago_mfsn": "Client IDIQ card Update",
}
# Cuando el cliente ya resolvió esto, a qué etapa pasa en GoHighLevel
GHL_STAGE_LISTO = {
    "documentos": "Ready to dispute",   # cuando sube los documentos
}

# Lo que Angel hace con cada cliente, en este orden (sale en el guion y en el reporte)
PASOS_ANGEL = ("1) **Llamar**. 2) Si no contesta, **escribirle por WhatsApp** (pídeme el mensaje corto). "
               "3) En **GoHighLevel**, mover su oportunidad a **«{etapa}»**. 4) Contarme cómo te fue.")
PASOS_ANGEL_SIN_GHL = ("1) **Llamar**. 2) Si no contesta, **escribirle por WhatsApp** (pídeme el mensaje corto). "
                       "3) Contarme cómo te fue.")

UNKNOWN = Category(
    "sin_motivo", "⚠️", "En rojo sin motivo escrito", CS,
    "Averiguar por qué está en rojo (Cobros, IdentityIQ, notas en GoHighLevel), escribir el motivo en su "
    "línea y seguir el paso que toque.", "", (),
)

BY_KEY = {c.key: c for c in CATEGORIES + [UNKNOWN]}
CS_ORDER = [c.key for c in CATEGORIES + [UNKNOWN] if c.owner == CS]

SHORT = {
    "cobro": "primero cobrar; no se activa hasta que esté al día",
    "pago_idiq": "activar IdentityIQ durante la llamada",
    "upgrade_idiq": "subir el plan de IdentityIQ",
    "pago_mfsn": "pagar MyFreeScoreNow",
    "documentos": "conseguir el documento que falta",
    "problema_idiq": "confirmar que vea sus puntajes; si no, que llame al 877-875-4347",
    "nuevo_negativo": "identificar lo nuevo, avisar al cliente y listado a la disputer",
    "pausa": "averiguar por qué se paró y retomarlo",
    "sin_motivo": "averiguar por qué está en rojo y escribirlo en su línea",
}


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    return s.lower()


def classify(text: str) -> list[str]:
    """Devuelve las categorías que aplican, con las de servicio al cliente primero.

    Lista vacía = la nota no se entiende con las reglas (se le pregunta a la IA).
    """
    t = _norm(text)
    if not t.strip() or re.fullmatch(r"\W*(revisar)?\W*", t):
        return [UNKNOWN.key]
    found = []
    for cat in CATEGORIES:
        if any(re.search(p, t) for p in cat.patterns):
            found.append(cat.key)
    # Si ya hay una categoría específica de IdentityIQ, "problema_idiq" sobra.
    if "problema_idiq" in found and {"pago_idiq", "upgrade_idiq"} & set(found):
        found.remove("problema_idiq")
    cs = [k for k in found if BY_KEY[k].owner == CS]
    luis = [k for k in found if BY_KEY[k].owner == LUIS]
    return cs + luis


def playbook_text() -> str:
    """El playbook en texto, para el system prompt de la IA."""
    lines = []
    for c in CATEGORIES + [UNKNOWN]:
        who = "Servicio al cliente" if c.owner == CS else "Luis"
        lines.append(f"- {c.key} ({c.title}) → {who}: {c.action}")
        if c.client_msg:
            lines.append(f"  Mensaje si no contesta: {c.client_msg}")
    return "\n".join(lines)


MESES_CORTOS = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
                "septiembre", "octubre", "noviembre", "diciembre"]


def fill(template: str, *, nombre: str, quien: str, empresa: str,
         refresh=None, today=None, link: str = "", saldo: str = "", despues: str = "", accion: str = "",
         motivo: str = "", resultados: str = "") -> str:
    """Llena un mensaje o guion con los datos del cliente."""
    desde = dias = ""
    if refresh and today and refresh <= today:
        desde = f" desde el {refresh.day} de {MESES_CORTOS[refresh.month - 1]}"
        n = (today - refresh).days
        dias = f" ({n} día{'s' if n != 1 else ''})"
    vals = {
        "nombre": nombre, "quien": quien or "el equipo", "empresa": empresa,
        "desde": desde, "dias": dias, "link": f" con este link: {link}" if link else "",
        "detalle": "", "saldo": f" de {saldo}" if saldo else "", "motivo": motivo or "una cuenta nueva",
        "resultados": (resultados.strip().rstrip(".") + ".") if resultados.strip() else "",
        "despues": despues or "ponerlo listo para la disputer", "accion": accion,
    }
    return template.format_map(vals)

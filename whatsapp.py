"""WhatsApp SOLO para Luis (por Twilio).

- Luis le escribe al agente por WhatsApp y el agente le contesta ahí mismo.
- El agente le manda a Luis por WhatsApp lo que necesita saber: cancelados, resumen semanal, etc.
- Angel sigue hablando con el agente por Discord.

Solo se aceptan mensajes del número de Luis (LUIS_WHATSAPP) y con firma válida de Twilio.

Ojo con la regla de WhatsApp: el agente solo puede escribirle "por su cuenta" a Luis si Luis le
escribió en las últimas 24 horas. Fuera de esa ventana WhatsApp pide una plantilla aprobada.
Por eso, si un mensaje no sale por WhatsApp, el agente se lo manda también por Discord.
"""
from __future__ import annotations

import asyncio
import logging
import os
import re

log = logging.getLogger("whatsapp")


def to_whatsapp(text: str) -> str:
    """Convierte el formato de Discord al de WhatsApp."""
    text = re.sub(r"\*\*(.+?)\*\*", r"*\1*", text)       # negrita
    text = re.sub(r"(?<!\w)__(.+?)__(?!\w)", r"_\1_", text)
    text = re.sub(r"<@&?\d+>", "", text)                  # menciones de Discord
    text = text.replace("```", "")
    return text.strip()


class WhatsApp:
    def __init__(self):
        self.sid = os.environ.get("TWILIO_ACCOUNT_SID", "")
        self.token = os.environ.get("TWILIO_AUTH_TOKEN", "")
        self.from_ = os.environ.get("TWILIO_WHATSAPP_FROM", "")  # ej. whatsapp:+14155238886
        self.luis = os.environ.get("LUIS_WHATSAPP", "")          # ej. whatsapp:+13125551234
        self.public_url = os.environ.get("PUBLIC_URL", "").rstrip("/")
        self.enabled = all([self.sid, self.token, self.from_, self.luis])
        self._client = None

    @property
    def client(self):
        if self._client is None:
            from twilio.rest import Client
            self._client = Client(self.sid, self.token)
        return self._client

    async def send(self, text: str) -> bool:
        """Le manda un mensaje a Luis. Devuelve False si no salió."""
        if not self.enabled:
            return False
        body = to_whatsapp(text)
        try:
            for i in range(0, len(body), 1500):
                await asyncio.to_thread(
                    self.client.messages.create, from_=self.from_, to=self.luis, body=body[i:i + 1500])
            return True
        except Exception as e:  # p. ej. fuera de la ventana de 24 horas
            log.warning("No pude mandar WhatsApp a Luis: %s", e)
            return False

    async def download(self, url: str) -> bytes:
        """Descarga un audio que Luis mandó por WhatsApp (Twilio pide usuario y clave)."""
        import aiohttp
        auth = aiohttp.BasicAuth(self.sid, self.token)
        async with aiohttp.ClientSession() as s:
            async with s.get(url, auth=auth, timeout=aiohttp.ClientTimeout(total=60)) as r:
                r.raise_for_status()
                return await r.read()

    def is_valid(self, url: str, params: dict, signature: str) -> bool:
        from twilio.request_validator import RequestValidator
        return RequestValidator(self.token).validate(url, params, signature or "")

    def is_luis(self, sender: str) -> bool:
        norm = lambda s: re.sub(r"[^\d]", "", s or "")  # noqa: E731
        return bool(self.luis) and norm(sender) == norm(self.luis)

    async def start_webhook(self, on_message):
        """Abre el endpoint /whatsapp para los mensajes que Luis le manda al agente."""
        from aiohttp import web

        async def handle(request: web.Request):
            params = dict(await request.post())
            url = (self.public_url + "/whatsapp") if self.public_url else str(request.url)
            if not self.is_valid(url, params, request.headers.get("X-Twilio-Signature", "")):
                log.warning("WhatsApp: firma inválida, ignorado")
                return web.Response(status=403)
            if not self.is_luis(params.get("From", "")):
                log.warning("WhatsApp: mensaje de un número que no es el de Luis, ignorado")
                return web.Response(text="<Response/>", content_type="text/xml")
            body = (params.get("Body") or "").strip()
            audio = None
            for i in range(int(params.get("NumMedia") or 0)):
                ctype = params.get(f"MediaContentType{i}", "")
                if ctype.startswith("audio/"):
                    audio = (params.get(f"MediaUrl{i}", ""), ctype)
                    break
            if body or audio:
                # Responder rápido a Twilio y contestar después (la IA y el audio pueden tardar)
                asyncio.create_task(on_message(body, audio))
            return web.Response(text="<Response/>", content_type="text/xml")

        async def health(_):
            return web.Response(text="ok")

        app = web.Application()
        app.router.add_post("/whatsapp", handle)
        app.router.add_get("/", health)
        runner = web.AppRunner(app)
        await runner.setup()
        port = int(os.environ.get("PORT", "8080"))
        await web.TCPSite(runner, "0.0.0.0", port).start()
        log.info("WhatsApp escuchando en el puerto %s (/whatsapp)", port)

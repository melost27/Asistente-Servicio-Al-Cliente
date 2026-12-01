"""Notas de voz → texto (OpenAI Whisper).

El agente pasa a texto los audios que le mandan Angel (Discord) o Luis (Discord o WhatsApp)
y después los trata igual que un mensaje escrito.

Necesita la variable OPENAI_API_KEY. Sin ella, el agente avisa que todavía no puede escuchar audios.
"""
from __future__ import annotations

import logging
import os

import aiohttp

log = logging.getLogger("transcribe")

API_URL = "https://api.openai.com/v1/audio/transcriptions"


def enabled() -> bool:
    return bool(os.environ.get("OPENAI_API_KEY"))


def is_audio(filename: str, content_type: str | None) -> bool:
    ct = (content_type or "").lower()
    name = (filename or "").lower()
    return ct.startswith("audio/") or name.endswith((".ogg", ".oga", ".mp3", ".m4a", ".wav", ".webm", ".opus", ".amr"))


async def transcribe(data: bytes, filename: str = "audio.ogg", content_type: str = "audio/ogg") -> str:
    """Devuelve el texto del audio (en español). Lanza una excepción si falla."""
    key = os.environ.get("OPENAI_API_KEY", "")
    if not key:
        raise RuntimeError("falta OPENAI_API_KEY")
    form = aiohttp.FormData()
    form.add_field("model", os.environ.get("TRANSCRIBE_MODEL", "whisper-1"))
    form.add_field("language", "es")
    form.add_field("file", data, filename=filename or "audio.ogg", content_type=content_type or "audio/ogg")
    async with aiohttp.ClientSession() as s:
        async with s.post(API_URL, data=form, headers={"Authorization": f"Bearer {key}"},
                          timeout=aiohttp.ClientTimeout(total=120)) as r:
            body = await r.json(content_type=None)
            if r.status != 200:
                raise RuntimeError(f"transcripción falló ({r.status}): {body}")
            return (body.get("text") or "").strip()

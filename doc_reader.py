"""Lee la DISPUTE LIST (Google Doc) con sus colores de resaltado.

Cada línea del documento se convierte en un `Entry`:
  numero, nombre, fecha de refresh, nota, color (verde/amarillo/rojo)
  y el texto que está resaltado en ROJO (el motivo del bloqueo).

Solo lee el documento. Nunca lo modifica.
"""
from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date

GREEN, YELLOW, RED, NONE = "verde", "amarillo", "rojo", ""

_REFERENCE = {
    GREEN: (0.0, 1.0, 0.0),
    YELLOW: (1.0, 1.0, 0.0),
    RED: (1.0, 0.0, 0.0),
}


def color_name(rgb: dict | None) -> str:
    """Convierte el color de resaltado de Google Docs en verde/amarillo/rojo."""
    if not rgb:
        return NONE
    r, g, b = rgb.get("red", 0.0), rgb.get("green", 0.0), rgb.get("blue", 0.0)
    if r > 0.9 and g > 0.9 and b > 0.9:  # blanco
        return NONE
    best, dist = NONE, 9.0
    for name, (rr, gg, bb) in _REFERENCE.items():
        d = (r - rr) ** 2 + (g - gg) ** 2 + (b - bb) ** 2
        if d < dist:
            best, dist = name, d
    return best if dist < 0.35 else NONE


@dataclass
class Entry:
    number: str
    name: str
    raw: str
    note: str
    red_text: str
    status: str  # verde / amarillo / rojo
    refresh: date | None = None
    colors: set = field(default_factory=set)

    @property
    def key(self) -> str:
        return client_key(self.name)

    def days_late(self, today: date) -> int | None:
        if not self.refresh or self.refresh > today:
            return None
        return (today - self.refresh).days


def client_key(name: str) -> str:
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", re.sub(r"[^a-z ]", " ", s.lower())).strip()


_PARTICLES = {"de", "la", "los", "las", "del", "y"}


def pretty_name(name: str) -> str:
    words = name.split()
    out = []
    for i, w in enumerate(words):
        lw = w.lower()
        out.append(lw if (i and lw in _PARTICLES) else lw[:1].upper() + lw[1:])
    return " ".join(out)


# ---------------------------------------------------------------------------
# Google Docs JSON -> líneas con color por carácter
# ---------------------------------------------------------------------------

def _iter_paragraphs(content: list):
    for el in content or []:
        if "paragraph" in el:
            yield el["paragraph"]
        elif "table" in el:
            for row in el["table"].get("tableRows", []):
                for cell in row.get("tableCells", []):
                    yield from _iter_paragraphs(cell.get("content", []))


def doc_to_lines(doc: dict) -> list[list[tuple[str, str]]]:
    """Devuelve una lista de líneas; cada línea es [(texto, color), ...]."""
    lines: list[list[tuple[str, str]]] = []
    for para in _iter_paragraphs(doc.get("body", {}).get("content", [])):
        current: list[tuple[str, str]] = []
        for el in para.get("elements", []):
            run = el.get("textRun")
            if not run:
                continue
            style = run.get("textStyle", {})
            rgb = style.get("backgroundColor", {}).get("color", {}).get("rgbColor")
            col = color_name(rgb) if "backgroundColor" in style else NONE
            # saltos de línea suaves (\x0b) o normales dentro del párrafo
            parts = re.split(r"[\x0b\n]", run.get("content", ""))
            for i, part in enumerate(parts):
                if i > 0:
                    lines.append(current)
                    current = []
                if part:
                    current.append((part, col))
        lines.append(current)
    return [l for l in lines if "".join(t for t, _ in l).strip()]


_GLUED = re.compile(r"(\d{1,2}/\d{1,2}/20\d\d)(\d{1,3}\s*[-.]\s*[A-Za-zÁÉÍÓÚÑáéíóúñ])")


def _split_glued(line: list[tuple[str, str]]) -> list[list[tuple[str, str]]]:
    """Separa entradas pegadas sin salto: '...12/21/2026144- Lisbany ...'."""
    chars = [(c, col) for text, col in line for c in text]
    text = "".join(c for c, _ in chars)
    cuts = [m.start(2) for m in _GLUED.finditer(text)]
    if not cuts:
        return [line]
    out, start = [], 0
    for cut in cuts + [len(chars)]:
        seg = chars[start:cut]
        merged: list[tuple[str, str]] = []
        for c, col in seg:
            if merged and merged[-1][1] == col:
                merged[-1] = (merged[-1][0] + c, col)
            else:
                merged.append((c, col))
        out.append(merged)
        start = cut
    return out


_NUM = re.compile(r"^\s*(\d{1,3})\s*[-.]?\s*(.*)$", re.S)
_DATE = re.compile(r"(\d{1,2})/(\d{1,2})/(\d{2,5})")
_NAME_END = re.compile(r"\s*-\s+|\s+-\s*|\s*\brefresh\b|\s+\d{1,2}/\d|\s*\(|\s{3,}", re.I)


def _parse_date(m: re.Match | None) -> date | None:
    if not m:
        return None
    mm, dd, yy = int(m.group(1)), int(m.group(2)), m.group(3)
    year = int(yy[:4]) if len(yy) >= 4 else 2000 + int(yy[-2:])
    try:
        return date(year, mm, dd)
    except ValueError:
        return None


def parse_line(line: list[tuple[str, str]]) -> Entry | None:
    raw = re.sub(r"\s+", " ", "".join(t for t, _ in line)).strip()
    m = _NUM.match(raw)
    if not m:
        return None  # encabezados (READY / PENDING / ERRORS ...)
    number, rest = m.group(1), m.group(2).strip()
    name = _NAME_END.split(rest, maxsplit=1)[0].strip(" -.")
    name = re.sub(r"\s+", " ", name)
    if not re.search(r"[A-Za-zÁÉÍÓÚÑáéíóúñ]{2,}", name):
        return None  # número sin cliente ("1-", "84")

    after = rest[len(name):] if rest.startswith(name) else rest
    dmatch = _DATE.search(after)
    note = after
    if dmatch:
        note = after[: dmatch.start()] + " " + after[dmatch.end():]
    note = re.sub(r"\brefresh\b", " ", note, flags=re.I)
    note = re.sub(r"\s+", " ", note).strip(" -–.")

    colors = {col for t, col in line if t.strip() and col}
    status = RED if RED in colors else YELLOW if YELLOW in colors else GREEN if GREEN in colors else NONE
    red_text = re.sub(r"\s+", " ", "".join(t for t, col in line if col == RED)).strip(" -")
    if status == RED and colors == {RED}:
        red_text = note  # toda la línea en rojo: el motivo es la nota
    return Entry(
        number=number,
        name=pretty_name(name),
        raw=raw,
        note=note,
        red_text=red_text,
        status=status,
        refresh=_parse_date(dmatch),
        colors=colors,
    )


def parse_document(doc: dict) -> list[Entry]:
    entries = []
    for line in doc_to_lines(doc):
        for seg in _split_glued(line):
            e = parse_line(seg)
            if e:
                entries.append(e)
    return entries


# ---------------------------------------------------------------------------
# Lectura desde Google
# ---------------------------------------------------------------------------

def fetch_document(doc_id: str, service_account_json: str) -> dict:
    from google.oauth2 import service_account
    from googleapiclient.discovery import build

    info = json.loads(service_account_json)
    creds = service_account.Credentials.from_service_account_info(
        info, scopes=["https://www.googleapis.com/auth/documents.readonly"]
    )
    docs = build("docs", "v1", credentials=creds, cache_discovery=False)
    return docs.documents().get(documentId=doc_id).execute()

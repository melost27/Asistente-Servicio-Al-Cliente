"""Memoria del agente (SQLite en /data): tareas, intentos de llamada y seguimiento."""
from __future__ import annotations

import json
import os
import sqlite3
from datetime import date, datetime

SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks (
    client_key   TEXT PRIMARY KEY,
    name         TEXT NOT NULL,
    categories   TEXT NOT NULL,        -- JSON list
    note         TEXT,
    refresh      TEXT,
    first_seen   TEXT NOT NULL,
    last_seen    TEXT NOT NULL,
    open         INTEGER NOT NULL DEFAULT 1,
    attempts     INTEGER NOT NULL DEFAULT 0,
    last_result  TEXT,
    last_contact TEXT,
    follow_up    TEXT,                 -- YYYY-MM-DD: no volver a asignar antes de esta fecha
    resolved_at  TEXT,
    payment      TEXT,                 -- JSON: estado de pago según la hoja Cobros
    paid_confirmed TEXT,               -- YYYY-MM-DD: Angel confirmó que está al día / pagó
    cancel_status TEXT,                -- NULL | pendiente | eliminar | seguir  (decisión de Luis)
    cancel_note   TEXT,
    cancel_asked  TEXT                 -- YYYY-MM-DD: cuándo se le preguntó a Luis
);
CREATE TABLE IF NOT EXISTS events (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    client_key TEXT NOT NULL,
    ts         TEXT NOT NULL,
    author     TEXT,
    result     TEXT,
    note       TEXT
);
CREATE TABLE IF NOT EXISTS assignments (
    day        TEXT NOT NULL,
    client_key TEXT NOT NULL,
    PRIMARY KEY (day, client_key)
);
CREATE TABLE IF NOT EXISTS runs (
    kind TEXT NOT NULL,
    day  TEXT NOT NULL,
    PRIMARY KEY (kind, day)
);
CREATE TABLE IF NOT EXISTS submissions (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    client_key  TEXT NOT NULL,
    name        TEXT NOT NULL,
    added       TEXT NOT NULL,
    trabajar    TEXT,               -- cuentas que SÍ se trabajan
    no_trabajar TEXT,               -- cuentas que NO se trabajan por ahora
    nota        TEXT,
    sent        TEXT                -- YYYY-MM-DD cuando Angel lo mandó a la disputer
);
CREATE TABLE IF NOT EXISTS payments (
    hash       TEXT PRIMARY KEY,     -- para no procesar dos veces el mismo pago
    day        TEXT NOT NULL,        -- cuándo lo vio el agente
    fecha      TEXT,                 -- fecha del pago según el email
    name       TEXT,
    client_key TEXT,
    monto      TEXT,
    metodo     TEXT,                 -- Zelle, Stripe, tarjeta...
    estado     TEXT,                 -- pagado / fallido
    nota       TEXT
);
CREATE TABLE IF NOT EXISTS daily_stats (
    day  TEXT PRIMARY KEY,
    red  INTEGER
);
CREATE TABLE IF NOT EXISTS luis_chat (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    ts      TEXT NOT NULL,
    role    TEXT NOT NULL,       -- user (Luis) / assistant (el agente)
    content TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS reminders (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    due     TEXT NOT NULL,       -- fecha y hora (ISO, con zona horaria)
    target  TEXT NOT NULL,       -- angel / luis
    message TEXT NOT NULL,
    author  TEXT,
    created TEXT,
    sent    TEXT
);
CREATE TABLE IF NOT EXISTS ai_cache (
    text_hash TEXT PRIMARY KEY,
    categories TEXT NOT NULL
);
"""


class Store:
    def __init__(self, path: str | None = None):
        path = path or os.path.join(os.environ.get("DATA_DIR", "/data"), "dispute_agent.db")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        # columnas nuevas (para bases creadas con una versión anterior)
        for table, col in (("tasks", "payment TEXT"), ("tasks", "paid_confirmed TEXT"),
                           ("tasks", "cancel_status TEXT"), ("tasks", "cancel_note TEXT"),
                           ("tasks", "cancel_asked TEXT"), ("submissions", "done TEXT"),
                           ("submissions", "last_status TEXT")):
            try:
                self.db.execute(f"ALTER TABLE {table} ADD COLUMN {col}")
            except sqlite3.OperationalError:
                pass
        self.db.commit()

    # ---------------------------------------------------------------- tareas
    def sync(self, red_items: list[dict], today: date) -> dict:
        """Actualiza las tareas con lo que está en rojo hoy en el documento.

        red_items: [{key, name, categories, note, refresh}]
        Devuelve {"new": [...], "resolved": [...]} con nombres.
        """
        now = today.isoformat()
        first_run = self.db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0] == 0
        seen = set()
        new = []
        for it in red_items:
            seen.add(it["key"])
            row = self.db.execute("SELECT open FROM tasks WHERE client_key=?", (it["key"],)).fetchone()
            cats = json.dumps(it["categories"])
            pay = json.dumps(it.get("payment") or {})
            if row is None:
                self.db.execute(
                    "INSERT INTO tasks (client_key,name,categories,note,refresh,first_seen,last_seen,payment) "
                    "VALUES (?,?,?,?,?,?,?,?)",
                    (it["key"], it["name"], cats, it["note"], it["refresh"], now, now, pay),
                )
                new.append(it["name"])
            else:
                reopened = row["open"] == 0
                self.db.execute(
                    "UPDATE tasks SET name=?,categories=?,note=?,refresh=?,last_seen=?,payment=?,open=1,"
                    "resolved_at=NULL" + (",attempts=0,follow_up=NULL,last_result=NULL" if reopened else "")
                    + " WHERE client_key=?",
                    (it["name"], cats, it["note"], it["refresh"], now, pay, it["key"]),
                )
                if reopened:
                    new.append(it["name"])
        resolved = []
        resolved_cats = {}
        for row in self.db.execute("SELECT client_key,name,categories FROM tasks WHERE open=1").fetchall():
            if row["client_key"] not in seen:
                self.db.execute(
                    "UPDATE tasks SET open=0,resolved_at=? WHERE client_key=?", (now, row["client_key"])
                )
                resolved.append(row["name"])
                resolved_cats[row["name"]] = json.loads(row["categories"])
        self.db.commit()
        if first_run:  # la primera vez todo es "nuevo": no tiene sentido avisarlo
            new = []
        return {"new": new, "resolved": resolved, "resolved_cats": resolved_cats}

    def open_tasks(self) -> list[dict]:
        rows = self.db.execute("SELECT * FROM tasks WHERE open=1").fetchall()
        return [self._row(r) for r in rows]

    @staticmethod
    def _row(r) -> dict:
        d = dict(r)
        d["categories"] = json.loads(d["categories"])
        d["payment"] = json.loads(d["payment"]) if d.get("payment") else {}
        return d

    def get_task(self, key: str) -> dict | None:
        r = self.db.execute("SELECT * FROM tasks WHERE client_key=?", (key,)).fetchone()
        if not r:
            return None
        d = self._row(r)
        d["events"] = [
            dict(e) for e in self.db.execute(
                "SELECT ts,author,result,note FROM events WHERE client_key=? ORDER BY id DESC LIMIT 10", (key,)
            )
        ]
        return d

    def record(self, key: str, author: str, result: str, note: str, follow_up: str | None, when: datetime):
        counts_as_attempt = result in {"no_contesto", "mensaje_enviado", "numero_equivocado"}
        self.db.execute(
            "INSERT INTO events (client_key,ts,author,result,note) VALUES (?,?,?,?,?)",
            (key, when.isoformat(timespec="minutes"), author, result, note),
        )
        self.db.execute(
            "UPDATE tasks SET last_result=?, last_contact=?, follow_up=?, attempts=attempts+? WHERE client_key=?",
            (result, when.date().isoformat(), follow_up, 1 if counts_as_attempt else 0, key),
        )
        self.db.commit()

    def confirm_paid(self, key: str, day: date):
        self.db.execute("UPDATE tasks SET paid_confirmed=? WHERE client_key=?", (day.isoformat(), key))
        self.db.commit()

    def set_categories(self, key: str, cats: list[str]):
        self.db.execute("UPDATE tasks SET categories=? WHERE client_key=?", (json.dumps(cats), key))
        self.db.commit()

    def set_cancel(self, key: str, status: str, note: str = "", asked: str | None = None):
        self.db.execute(
            "UPDATE tasks SET cancel_status=?, cancel_note=COALESCE(NULLIF(?,''),cancel_note),"
            " cancel_asked=COALESCE(?,cancel_asked) WHERE client_key=?",
            (status, note, asked, key),
        )
        self.db.commit()

    def cancel_states(self) -> dict[str, str]:
        return {r[0]: r[1] for r in self.db.execute(
            "SELECT client_key, cancel_status FROM tasks WHERE cancel_status IS NOT NULL")}

    def resolved_since(self, day: date) -> int:
        return self.db.execute(
            "SELECT COUNT(*) FROM tasks WHERE open=0 AND resolved_at>=?", (day.isoformat(),)).fetchone()[0]

    def paid_confirmed(self, key: str) -> str | None:
        r = self.db.execute("SELECT paid_confirmed FROM tasks WHERE client_key=?", (key,)).fetchone()
        return r[0] if r else None

    # ------------------------------------------------------------ asignación
    def assign(self, day: date, keys: list[str]):
        self.db.executemany(
            "INSERT OR IGNORE INTO assignments (day,client_key) VALUES (?,?)",
            [(day.isoformat(), k) for k in keys],
        )
        self.db.commit()

    def assigned(self, day: date) -> list[str]:
        return [r[0] for r in self.db.execute(
            "SELECT client_key FROM assignments WHERE day=?", (day.isoformat(),)
        )]

    def contacted_on(self, key: str, day: date) -> bool:
        r = self.db.execute(
            "SELECT 1 FROM events WHERE client_key=? AND substr(ts,1,10)=?", (key, day.isoformat())
        ).fetchone()
        return r is not None

    def events_on(self, day: date) -> dict[str, list[dict]]:
        """Todo lo que el equipo reportó hoy, por cliente (en orden)."""
        out: dict[str, list[dict]] = {}
        for r in self.db.execute(
            "SELECT client_key, ts, author, result, note FROM events WHERE substr(ts,1,10)=? ORDER BY id",
            (day.isoformat(),),
        ):
            out.setdefault(r[0], []).append(dict(r))
        return out

    # ------------------------------------------------- listado para la disputer
    def add_submission(self, key: str, name: str, day: date, trabajar: str = "", no_trabajar: str = "",
                       nota: str = "") -> None:
        row = self.db.execute("SELECT id FROM submissions WHERE client_key=? AND sent IS NULL", (key,)).fetchone()
        if row:
            self.db.execute(
                "UPDATE submissions SET trabajar=COALESCE(NULLIF(?,''),trabajar), "
                "no_trabajar=COALESCE(NULLIF(?,''),no_trabajar), nota=COALESCE(NULLIF(?,''),nota) WHERE id=?",
                (trabajar, no_trabajar, nota, row[0]))
        else:
            self.db.execute(
                "INSERT INTO submissions (client_key,name,added,trabajar,no_trabajar,nota) VALUES (?,?,?,?,?,?)",
                (key, name, day.isoformat(), trabajar, no_trabajar, nota))
        self.db.commit()

    def remove_submission(self, key: str) -> bool:
        cur = self.db.execute("DELETE FROM submissions WHERE client_key=? AND sent IS NULL", (key,))
        self.db.commit()
        return cur.rowcount > 0

    def pending_submissions(self) -> list[dict]:
        return [dict(r) for r in self.db.execute("SELECT * FROM submissions WHERE sent IS NULL ORDER BY id")]

    def mark_sent(self, day: date) -> int:
        cur = self.db.execute("UPDATE submissions SET sent=? WHERE sent IS NULL", (day.isoformat(),))
        self.db.commit()
        return cur.rowcount

    def sent_waiting(self) -> list[dict]:
        """Mandados a la disputer que todavía no pasan a verde."""
        return [dict(r) for r in self.db.execute(
            "SELECT * FROM submissions WHERE sent IS NOT NULL AND done IS NULL ORDER BY sent")]

    def update_sent_status(self, sub_id: int, status: str, day: date):
        done = day.isoformat() if status == "verde" else None
        self.db.execute("UPDATE submissions SET last_status=?, done=COALESCE(?,done) WHERE id=?",
                        (status, done, sub_id))
        self.db.commit()

    # ------------------------------------------------------------------ pagos
    def add_payment(self, p: dict, day: date) -> bool:
        """Guarda un pago reportado por el agente de emails. False si ya se había visto."""
        try:
            self.db.execute(
                "INSERT INTO payments (hash,day,fecha,name,client_key,monto,metodo,estado,nota) VALUES (?,?,?,?,?,?,?,?,?)",
                (p["hash"], day.isoformat(), p.get("fecha"), p.get("name"), p.get("client_key"), p.get("monto"),
                 p.get("metodo"), p.get("estado"), p.get("nota")))
            self.db.commit()
            return True
        except sqlite3.IntegrityError:
            return False

    def payments_on(self, day: date) -> list[dict]:
        return [dict(r) for r in self.db.execute("SELECT * FROM payments WHERE day=? ORDER BY rowid", (day.isoformat(),))]

    def payments_between(self, start: date, end: date) -> list[dict]:
        return [dict(r) for r in self.db.execute(
            "SELECT * FROM payments WHERE day>=? AND day<=?", (start.isoformat(), end.isoformat()))]

    def last_method(self, key: str) -> str | None:
        r = self.db.execute("SELECT metodo FROM payments WHERE client_key=? AND metodo<>'' ORDER BY rowid DESC LIMIT 1",
                            (key,)).fetchone()
        return r[0] if r else None

    # ----------------------------------------------------------- estadísticas
    def save_stat(self, day: date, red: int):
        self.db.execute("INSERT OR REPLACE INTO daily_stats VALUES (?,?)", (day.isoformat(), red))
        self.db.commit()

    def stat_on_or_after(self, day: date) -> int | None:
        r = self.db.execute("SELECT red FROM daily_stats WHERE day>=? ORDER BY day LIMIT 1", (day.isoformat(),)).fetchone()
        return r[0] if r else None

    def events_between(self, start: date, end: date) -> list[dict]:
        return [dict(r) for r in self.db.execute(
            "SELECT client_key, ts, author, result, note FROM events WHERE substr(ts,1,10)>=? AND substr(ts,1,10)<=?",
            (start.isoformat(), end.isoformat()))]

    def sent_between(self, start: date, end: date) -> list[dict]:
        return [dict(r) for r in self.db.execute(
            "SELECT * FROM submissions WHERE sent>=? AND sent<=?", (start.isoformat(), end.isoformat()))]

    def add_chat(self, role: str, content: str, when: datetime):
        self.db.execute("INSERT INTO luis_chat (ts,role,content) VALUES (?,?,?)",
                        (when.isoformat(timespec="minutes"), role, content))
        self.db.commit()

    def recent_chat(self, n: int = 16) -> list[dict]:
        rows = self.db.execute("SELECT role, content FROM luis_chat ORDER BY id DESC LIMIT ?", (n,)).fetchall()
        return [dict(r) for r in reversed(rows)]

    def assignments_between(self, start: date, end: date) -> list[tuple[str, str]]:
        return [(r[0], r[1]) for r in self.db.execute(
            "SELECT day, client_key FROM assignments WHERE day>=? AND day<=?", (start.isoformat(), end.isoformat()))]

    # ------------------------------------------------------------ recordatorios
    def add_reminder(self, due: datetime, target: str, message: str, author: str, now: datetime) -> int:
        cur = self.db.execute(
            "INSERT INTO reminders (due,target,message,author,created) VALUES (?,?,?,?,?)",
            (due.isoformat(timespec="minutes"), target, message, author, now.isoformat(timespec="minutes")))
        self.db.commit()
        return cur.lastrowid

    def due_reminders(self, now: datetime) -> list[dict]:
        rows = [dict(r) for r in self.db.execute("SELECT * FROM reminders WHERE sent IS NULL ORDER BY due")]
        return [r for r in rows if datetime.fromisoformat(r["due"]) <= now]

    def pending_reminders(self) -> list[dict]:
        return [dict(r) for r in self.db.execute("SELECT * FROM reminders WHERE sent IS NULL ORDER BY due")]

    def mark_reminder(self, rid: int, now: datetime, status: str = "") -> bool:
        cur = self.db.execute("UPDATE reminders SET sent=? WHERE id=? AND sent IS NULL",
                              (status or now.isoformat(timespec="minutes"), rid))
        self.db.commit()
        return cur.rowcount > 0

    def all_tasks(self) -> list[dict]:
        return [self._row(r) for r in self.db.execute("SELECT * FROM tasks")]

    def ready_on(self, day: date) -> list[tuple[str, str]]:
        """Clientes que Angel marcó como listos hoy: [(client_key, nota)]."""
        rows = self.db.execute(
            "SELECT client_key, note FROM events WHERE result='resuelto' AND substr(ts,1,10)=? ORDER BY id",
            (day.isoformat(),),
        ).fetchall()
        seen, out = set(), []
        for k, n in rows:
            if k not in seen:
                seen.add(k)
                out.append((k, n or ""))
        return out

    def resolved_on(self, day: date, focus: set | None = None) -> list[str]:
        rows = self.db.execute(
            "SELECT name,categories FROM tasks WHERE open=0 AND resolved_at=?", (day.isoformat(),)
        ).fetchall()
        return [r[0] for r in rows if not focus or json.loads(r[1])[0] in focus]

    # ------------------------------------------------------------------ runs
    def ran(self, kind: str, day: date) -> bool:
        return self.db.execute("SELECT 1 FROM runs WHERE kind=? AND day=?", (kind, day.isoformat())).fetchone() is not None

    def mark_ran(self, kind: str, day: date):
        self.db.execute("INSERT OR IGNORE INTO runs (kind,day) VALUES (?,?)", (kind, day.isoformat()))
        self.db.commit()

    # -------------------------------------------------------------- IA cache
    def cached_categories(self, h: str) -> list[str] | None:
        r = self.db.execute("SELECT categories FROM ai_cache WHERE text_hash=?", (h,)).fetchone()
        return json.loads(r[0]) if r else None

    def cache_categories(self, h: str, cats: list[str]):
        self.db.execute("INSERT OR REPLACE INTO ai_cache VALUES (?,?)", (h, json.dumps(cats)))
        self.db.commit()

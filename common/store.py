"""Database-per-service store with transactional outbox, idempotency table and append-only audit log.
Documents are JSON rows in `docs`; a UNIQUE (coll, uniq) index gives race-free constraints (e.g. no double booking).
SQLite by default (DATA_DIR), PostgreSQL via DATABASE_URL (Azure)."""
import contextlib, datetime, json, os, uuid
from sqlalchemy import create_engine, event, text
from sqlalchemy.exc import IntegrityError, OperationalError
from common.config import env
from common.errors import AppError
from common.logging import correlation_id, log, patient_ref
from common import telemetry

DDL = [
    "CREATE TABLE IF NOT EXISTS docs (coll TEXT NOT NULL, id TEXT NOT NULL, uniq TEXT, data TEXT NOT NULL, created TEXT, PRIMARY KEY (coll, id))",
    "CREATE UNIQUE INDEX IF NOT EXISTS ux_docs ON docs (coll, uniq)",
    "CREATE TABLE IF NOT EXISTS outbox (event_id TEXT PRIMARY KEY, event_type TEXT, payload TEXT, status TEXT, created TEXT)",
    "CREATE TABLE IF NOT EXISTS processed (event_id TEXT PRIMARY KEY, at TEXT)",
    "CREATE TABLE IF NOT EXISTS audit (id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, actor TEXT, role TEXT, action TEXT, resource TEXT, purpose TEXT, correlation_id TEXT)",
]
_KEEP = object()
now = lambda: datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
new_id = lambda prefix: f"{prefix}-{uuid.uuid4().hex[:8]}"


class Store:
    def __init__(self, service: str):
        self.service = service
        url = env("DATABASE_URL")
        if url:
            url = url.replace("{service}", service)
        else:
            d = env("DATA_DIR", "./.data"); os.makedirs(d, exist_ok=True)
            url = f"sqlite:///{d}/{service}.db"
        kw = {"connect_args": {"check_same_thread": False, "timeout": 30}} if url.startswith("sqlite") else {"pool_pre_ping": True, "pool_size": 2, "max_overflow": 3}
        self.engine = create_engine(url, **kw)
        self.sqlite = url.startswith("sqlite")
        if self.sqlite:
            @event.listens_for(self.engine, "connect")
            def _p(c, _):
                c.execute("PRAGMA journal_mode=WAL"); c.execute("PRAGMA busy_timeout=30000")
        self.on_commit = None
        with self.engine.begin() as c:
            for ddl in DDL:
                c.execute(text(ddl if self.sqlite else ddl.replace("INTEGER PRIMARY KEY AUTOINCREMENT", "SERIAL PRIMARY KEY")))

    # ---- transactions ----
    @contextlib.contextmanager
    def begin(self):
        tx = Tx(self)
        try:
            with self.engine.begin() as conn:
                tx.conn = conn
                yield tx
        except IntegrityError:
            raise AppError("DB_CONFLICT", "conflicting write")
        except OperationalError:
            raise AppError("DB_ERROR", "database unavailable")
        if tx.emitted and self.on_commit:
            self.on_commit()

    def ping(self) -> None:
        with self.engine.connect() as c:
            c.execute(text("SELECT 1"))

    # ---- convenience single-operation wrappers ----
    def insert(self, coll, id, data, uniq=None):
        with self.begin() as t:
            return t.insert(coll, id, data, uniq)

    def update(self, coll, id, data, uniq=_KEEP):
        with self.begin() as t:
            return t.update(coll, id, data, uniq)

    def get(self, coll, id):
        with self.begin() as t:
            return t.get(coll, id)

    def find(self, coll, **eq):
        with self.begin() as t:
            return t.find(coll, **eq)

    def audit(self, actor, role, action, resource, purpose=""):
        with self.begin() as t:
            t.audit(actor, role, action, resource, purpose)

    def audit_rows(self):
        with self.engine.connect() as c:
            return [dict(r._mapping) for r in c.execute(text("SELECT * FROM audit ORDER BY id"))]

    def pending_outbox(self, limit=50):
        with self.engine.connect() as c:
            return [dict(r._mapping) for r in c.execute(
                text("SELECT event_id, event_type, payload FROM outbox WHERE status='pending' ORDER BY created LIMIT :n"), {"n": limit})]

    def claim_outbox(self, event_id: str) -> bool:
        with self.engine.begin() as c:
            r = c.execute(text("UPDATE outbox SET status='sending' WHERE event_id=:e AND status='pending'"), {"e": event_id})
            return r.rowcount == 1

    def finish_outbox(self, event_id: str, ok: bool):
        with self.engine.begin() as c:
            c.execute(text("UPDATE outbox SET status=:s WHERE event_id=:e"), {"s": "sent" if ok else "pending", "e": event_id})


class Tx:
    def __init__(self, store: Store):
        self.store, self.conn, self.emitted = store, None, False

    def _row(self, r):
        return json.loads(r[0]) if r else None

    def insert(self, coll, id, data, uniq=None):
        data = {**data, "id": id}
        self.conn.execute(text("INSERT INTO docs (coll,id,uniq,data,created) VALUES (:c,:i,:u,:d,:t)"),
                          {"c": coll, "i": id, "u": uniq, "d": json.dumps(data), "t": now()})
        return data

    def update(self, coll, id, data, uniq=_KEEP):
        data = {**data, "id": id}
        if uniq is _KEEP:
            self.conn.execute(text("UPDATE docs SET data=:d WHERE coll=:c AND id=:i"), {"c": coll, "i": id, "d": json.dumps(data)})
        else:
            self.conn.execute(text("UPDATE docs SET data=:d, uniq=:u WHERE coll=:c AND id=:i"),
                              {"c": coll, "i": id, "d": json.dumps(data), "u": uniq})
        return data

    def get(self, coll, id):
        return self._row(self.conn.execute(text("SELECT data FROM docs WHERE coll=:c AND id=:i"), {"c": coll, "i": id}).fetchone())

    def find(self, coll, **eq):
        rows = self.conn.execute(text("SELECT data FROM docs WHERE coll=:c ORDER BY created, id"), {"c": coll}).fetchall()
        out = [json.loads(r[0]) for r in rows]
        return [d for d in out if all(d.get(k) == v for k, v in eq.items())]

    def audit(self, actor, role, action, resource, purpose=""):
        self.conn.execute(text("INSERT INTO audit (ts,actor,role,action,resource,purpose,correlation_id) VALUES (:t,:a,:r,:x,:s,:p,:c)"),
                          {"t": now(), "a": actor, "r": role, "x": action, "s": resource, "p": purpose, "c": correlation_id.get()})
        log("audit." + action, audit=True, user_role=role, operation=resource)

    def emit(self, event_type: str, data: dict, patient_id: str | None = None):
        env_ = {"event_id": uuid.uuid4().hex, "event_type": event_type, "event_version": 1, "occurred_at": now(),
                "producer": self.store.service, "correlation_id": correlation_id.get(), "traceparent": telemetry.traceparent(),
                "patient_ref": patient_ref(patient_id), "data": data}
        self.conn.execute(text("INSERT INTO outbox (event_id,event_type,payload,status,created) VALUES (:e,:t,:p,'pending',:c)"),
                          {"e": env_["event_id"], "t": event_type, "p": json.dumps(env_), "c": now()})
        self.emitted = True
        return env_

    def seen(self, event_id: str) -> bool:
        return self.conn.execute(text("SELECT 1 FROM processed WHERE event_id=:e"), {"e": event_id}).fetchone() is not None

    def mark(self, event_id: str):
        self.conn.execute(text("INSERT INTO processed (event_id, at) VALUES (:e,:t)"), {"e": event_id, "t": now()})

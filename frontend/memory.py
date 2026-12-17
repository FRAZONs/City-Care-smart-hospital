"""Agent memory (persistent, per signed-in user). Two kinds, both stored in SQLite under DATA_DIR:
  turns  - the last few exchanges per feature, used as short-term conversational context
  facts  - durable preferences and last-seen entities (last department/doctor booked, last patient discussed)
Nothing secret is stored (no tokens, no passwords). Users can read and erase their own memory (GDPR-style control)."""
import os, sqlite3, threading, time, json

_DB = os.path.join(os.environ.get("DATA_DIR", ".data-ui"), "agent_memory.db")
_lock = threading.Lock()
MAX_TURNS = 40


def _c():
    os.makedirs(os.path.dirname(_DB), exist_ok=True)
    c = sqlite3.connect(_DB, timeout=10); c.row_factory = sqlite3.Row
    c.execute("CREATE TABLE IF NOT EXISTS turns (id INTEGER PRIMARY KEY AUTOINCREMENT, user TEXT, feature TEXT, ts REAL, said TEXT, reply TEXT)")
    c.execute("CREATE TABLE IF NOT EXISTS facts (user TEXT, key TEXT, value TEXT, ts REAL, PRIMARY KEY (user, key))")
    return c


def remember(user, feature, said, reply):
    with _lock, _c() as c:
        c.execute("INSERT INTO turns (user, feature, ts, said, reply) VALUES (?,?,?,?,?)", (user, feature, time.time(), said[:300], (reply or "")[:300]))
        c.execute("DELETE FROM turns WHERE user=? AND feature=? AND id NOT IN (SELECT id FROM turns WHERE user=? AND feature=? ORDER BY id DESC LIMIT ?)", (user, feature, user, feature, MAX_TURNS))


def recent(user, feature, n=3):
    with _lock, _c() as c:
        rows = c.execute("SELECT said, reply FROM turns WHERE user=? AND feature=? ORDER BY id DESC LIMIT ?", (user, feature, n)).fetchall()
    return [dict(r) for r in reversed(rows)]


def set_fact(user, key, value):
    with _lock, _c() as c:
        c.execute("INSERT INTO facts (user, key, value, ts) VALUES (?,?,?,?) ON CONFLICT(user, key) DO UPDATE SET value=excluded.value, ts=excluded.ts", (user, key, json.dumps(value), time.time()))


def facts(user):
    with _lock, _c() as c:
        rows = c.execute("SELECT key, value FROM facts WHERE user=?", (user,)).fetchall()
    return {r["key"]: json.loads(r["value"]) for r in rows}


def view(user):
    with _lock, _c() as c:
        n = c.execute("SELECT COUNT(*) FROM turns WHERE user=?", (user,)).fetchone()[0]
    return {"facts": facts(user), "turns_remembered": n, "recent": recent(user, "concierge", 3) + recent(user, "staff", 3)}


def forget(user):
    with _lock, _c() as c:
        c.execute("DELETE FROM turns WHERE user=?", (user,)); c.execute("DELETE FROM facts WHERE user=?", (user,))

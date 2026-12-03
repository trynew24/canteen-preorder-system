"""Database helpers: PostgreSQL (via DATABASE_URL) with local SQLite fallback."""
import os
import re
import sqlite3
from datetime import date, datetime, timedelta

from flask import current_app, g
from werkzeug.security import generate_password_hash

DEMO_PASSWORDS = {"kitchen": "kitchen123", "desk": "desk123", "admin": "admin123"}


def now_iso():
    return datetime.now().isoformat(timespec="seconds")


def today_iso():
    return date.today().isoformat()


def database_url():
    """Return normalized PostgreSQL URL if DATABASE_URL is set, else None."""
    url = (os.environ.get("DATABASE_URL") or "").strip()
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    return url or None


def is_postgres():
    return bool(database_url())


class _DualRow:
    """Row wrapper supporting both dict-key access (row['col']) and positional access (row[0])."""

    def __init__(self, mapping):
        self._map = dict(mapping)
        self._vals = tuple(self._map.values())

    def __getitem__(self, key):
        if isinstance(key, int):
            return self._vals[key]
        return self._map[key]

    def keys(self):
        return self._map.keys()

    def __iter__(self):
        return iter(self._vals)

    def __len__(self):
        return len(self._vals)


def _translate_pg_sql(sql):
    """Translate SQLite-style SQL (? placeholders, BEGIN IMMEDIATE, INSERT OR IGNORE) to PostgreSQL."""
    s = sql.strip()
    if s.upper() == "BEGIN IMMEDIATE":
        return "BEGIN"
    s = re.sub(r"\bINSERT\s+OR\s+IGNORE\s+INTO\b", "INSERT INTO", s, flags=re.IGNORECASE)
    if re.search(r"^\s*INSERT\s+INTO\b", s, flags=re.IGNORECASE) and "ON CONFLICT" not in s.upper():
        if "INSERT OR IGNORE" in sql.upper():
            s = s.rstrip(";") + " ON CONFLICT DO NOTHING"
    s = re.sub(r"\bCOLLATE\s+NOCASE\b", "", s, flags=re.IGNORECASE)
    # Replace ? placeholders outside single-quoted literals
    out = []
    in_str = False
    i = 0
    while i < len(s):
        ch = s[i]
        if ch == "'":
            out.append(ch)
            if in_str and i + 1 < len(s) and s[i + 1] == "'":
                out.append("'")
                i += 2
                continue
            in_str = not in_str
        elif ch == "?" and not in_str:
            out.append("%s")
        else:
            out.append(ch)
        i += 1
    return "".join(out)


class _PgCursor:
    def __init__(self, cur):
        self._cur = cur
        self.rowcount = cur.rowcount
        self.lastrowid = None

    def fetchone(self):
        row = self._cur.fetchone()
        return _DualRow(row) if row is not None else None

    def fetchall(self):
        return [_DualRow(r) for r in self._cur.fetchall()]

    def __iter__(self):
        for r in self._cur:
            yield _DualRow(r)


class _PgConn:
    """Thin psycopg2 wrapper matching sqlite3.Connection's execute/executemany interface."""

    is_pg = True

    def __init__(self, raw):
        self._raw = raw
        self._raw.autocommit = True

    def execute(self, sql, params=()):
        import psycopg2.extras
        cur = self._raw.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        pg_sql = _translate_pg_sql(sql)
        cur.execute(pg_sql, tuple(params) if params else None)
        return _PgCursor(cur)

    def executemany(self, sql, seq):
        import psycopg2.extras
        cur = self._raw.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        pg_sql = _translate_pg_sql(sql)
        cur.executemany(pg_sql, [tuple(p) for p in seq])
        return _PgCursor(cur)

    def executescript(self, sql):
        cur = self._raw.cursor()
        cur.execute(sql)

    def close(self):
        self._raw.close()


def insert_returning_id(con, sql, params, id_col="id"):
    """Execute an INSERT and return the generated primary key on both PostgreSQL and SQLite."""
    if getattr(con, "is_pg", False):
        cur = con.execute(sql.rstrip(";") + f" RETURNING {id_col}", params)
        return cur.fetchone()[0]
    cur = con.execute(sql, params)
    return cur.lastrowid


def get_db():
    if "db" not in g:
        url = database_url()
        if url:
            import psycopg2
            raw = psycopg2.connect(url)
            g.db = _PgConn(raw)
        else:
            # isolation_level=None -> autocommit; write routes open BEGIN IMMEDIATE themselves
            con = sqlite3.connect(current_app.config["DATABASE"], isolation_level=None, timeout=10)
            con.row_factory = sqlite3.Row
            con.execute("PRAGMA foreign_keys = ON")
            con.execute("PRAGMA journal_mode = WAL")
            con.execute("PRAGMA synchronous = FULL")
            g.db = con
    return g.db


def close_db(_exc=None):
    con = g.pop("db", None)
    if con is not None:
        con.close()


def _pg_schema_from_file(path):
    with open(path, encoding="utf-8") as fh:
        lines = []
        for line in fh:
            if line.strip().upper().startswith("PRAGMA "):
                continue
            lines.append(line)
    sql = "".join(lines)
    sql = re.sub(r"\bINTEGER\s+PRIMARY\s+KEY\s+AUTOINCREMENT\b", "SERIAL PRIMARY KEY", sql, flags=re.IGNORECASE)
    sql = re.sub(r"\bCOLLATE\s+NOCASE\b", "", sql, flags=re.IGNORECASE)
    return sql


def init_db(seed=True):
    con = get_db()
    schema = os.path.join(os.path.dirname(__file__), "schema.sql")
    if getattr(con, "is_pg", False):
        con.executescript(_pg_schema_from_file(schema))
    else:
        with open(schema, encoding="utf-8") as fh:
            con.executescript(fh.read())
    if seed:
        seed_db(con)


def ensure_schema():
    """Initialize schema + seed data if the target database is empty."""
    if is_postgres():
        con = get_db()
        row = con.execute("SELECT to_regclass('public.users')").fetchone()
        if row is None or row[0] is None:
            init_db()
    else:
        if not os.path.exists(current_app.config["DATABASE"]):
            init_db()


def generate_afternoon_slots(start_hhmm="12:20", end_hhmm="13:00", step_mins=10):
    """Return list of (start_time, end_time) tuples in HH:MM within distribution hours."""
    cur = datetime.strptime(start_hhmm, "%H:%M")
    end = datetime.strptime(end_hhmm, "%H:%M")
    slots = []
    while cur + timedelta(minutes=step_mins) <= end:
        nxt = cur + timedelta(minutes=step_mins)
        slots.append((cur.strftime("%H:%M"), nxt.strftime("%H:%M")))
        cur = nxt
    return slots


def seed_db(con):
    now = now_iso()
    today = today_iso()

    con.execute(
        "INSERT INTO canteen_settings (id, order_start, order_end, kitchen_open, afternoon_start, afternoon_end, slot_minutes, default_max_orders, enforce_cutoff)"
        " VALUES (1, '09:00', '12:00', '10:30', '12:20', '13:00', 10, 15, 1)"
    )

    users = (
        [(f"USR-{200 + i}", f"Kitchen Staff {i}", "kitchen", f"kitchen{i}", DEMO_PASSWORDS["kitchen"], None, 0) for i in range(1, 11)]
        + [(f"USR-{400 + i}", f"Collecting Desk {i}", "desk", f"desk{i}", DEMO_PASSWORDS["desk"], None, 0) for i in range(1, 21)]
        + [("USR-301", "Canteen Admin", "admin", "admin", DEMO_PASSWORDS["admin"], None, 0)]
    )
    con.executemany(
        "INSERT INTO users (user_id,name,role,login_id,password_hash,campus_email,wallet_balance,is_blocked,created_at)"
        " VALUES (?,?,?,?,?,?,?,0,?)",
        [(a, b, c, d, generate_password_hash(e), f, g_, now) for a, b, c, d, e, f, g_ in users],
    )

    menu = [
        ("Mini Meals Combo", "Meals", 85, 6, 28, 1, 1, "Sambar rice, curd rice, poriyal, papad & sweet"),
        ("Ghee Masala Dosa", "Tiffin", 60, 5, 24, 1, 1, "Crispy roast dosa with potato masala & 2 chutneys"),
        ("Chicken Biryani Bowl", "Meals", 120, 4, 6, 1, 0, "Seeraga samba biryani with onion raita & salna"),
        ("Paneer Frankie Roll", "Snacks", 75, 5, 18, 1, 1, "Spiced paneer tikka wrapped in toasted chapati"),
        ("Veg Puff & Samosa Duo", "Snacks", 40, 2, 35, 1, 1, "Warm bakery puff + crispy samosa with mint dip"),
        ("Chole Bhature Plate", "Tiffin", 80, 7, 16, 1, 1, "2 fluffy bhaturas with chickpea curry & pickle"),
        ("Filter Coffee", "Beverages", 25, 2, 50, 1, 1, "Traditional South Indian filter coffee"),
        ("Cold Milo Shake", "Beverages", 45, 3, 0, 1, 1, "Chilled chocolate malt shake (300 ml)"),
        ("Egg Fried Rice", "Meals", 90, 6, 20, 1, 0, "Wok-tossed rice with egg, spring onion & pepper"),
    ]
    con.executemany(
        "INSERT INTO menu_items (dish_name,category,price,prep_mins,stock_qty,is_available,veg,description)"
        " VALUES (?,?,?,?,?,?,?,?)", menu)

    slot_pairs = generate_afternoon_slots("12:20", "13:00", 10)
    con.executemany(
        "INSERT INTO time_slots (slot_date, start_time, end_time, max_orders, is_active) VALUES (?,?,?,?,1)",
        [(today, s, e, 15) for s, e in slot_pairs],
    )

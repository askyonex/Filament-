"""SQLite-Datenbank: Spulen, Drucker, Drucke, Projekte, Einstellungen."""
import json
import os
import sqlite3
import threading
import time

DATA_DIR = os.environ.get("DATA_DIR", os.path.join(os.path.dirname(__file__), "..", "data"))
os.makedirs(DATA_DIR, exist_ok=True)
DB_PATH = os.path.join(DATA_DIR, "station.db")

_lock = threading.RLock()
_conn = sqlite3.connect(DB_PATH, check_same_thread=False)
_conn.row_factory = sqlite3.Row
_conn.execute("PRAGMA journal_mode=WAL")
_conn.execute("PRAGMA foreign_keys=ON")

SCHEMA = """
CREATE TABLE IF NOT EXISTS spools(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  brand TEXT NOT NULL DEFAULT '', material TEXT NOT NULL DEFAULT 'PLA',
  color_name TEXT NOT NULL DEFAULT '', color_hex TEXT NOT NULL DEFAULT '#888888',
  net_g REAL NOT NULL DEFAULT 1000, tare_g REAL NOT NULL DEFAULT 250,
  remaining_g REAL NOT NULL DEFAULT 1000, price REAL, location TEXT DEFAULT '',
  ean TEXT DEFAULT '', uid TEXT DEFAULT '', sealed INTEGER NOT NULL DEFAULT 1,
  opened_at REAL, dried_at REAL, weighed_at REAL, notes TEXT DEFAULT '',
  archived INTEGER NOT NULL DEFAULT 0, created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS history(
  id INTEGER PRIMARY KEY AUTOINCREMENT, spool_id INTEGER NOT NULL REFERENCES spools(id) ON DELETE CASCADE,
  ts REAL NOT NULL, kind TEXT NOT NULL, delta_g REAL NOT NULL DEFAULT 0, remaining_g REAL, note TEXT DEFAULT '', print_id INTEGER
);
CREATE TABLE IF NOT EXISTS printers(
  id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, ip TEXT NOT NULL DEFAULT '',
  serial TEXT NOT NULL DEFAULT '', access_code TEXT NOT NULL DEFAULT '', model TEXT DEFAULT 'P1S', demo INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS slots(
  printer_id INTEGER NOT NULL REFERENCES printers(id) ON DELETE CASCADE, ams INTEGER NOT NULL, slot INTEGER NOT NULL,
  spool_id INTEGER REFERENCES spools(id) ON DELETE SET NULL, PRIMARY KEY(printer_id, ams, slot)
);
CREATE TABLE IF NOT EXISTS projects(
  id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, work_hours REAL NOT NULL DEFAULT 0,
  hourly_rate REAL NOT NULL DEFAULT 0, markup_pct REAL NOT NULL DEFAULT 0, created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS prints(
  id INTEGER PRIMARY KEY AUTOINCREMENT, printer_id INTEGER REFERENCES printers(id) ON DELETE SET NULL,
  name TEXT NOT NULL, started_at REAL NOT NULL, ended_at REAL, status TEXT NOT NULL DEFAULT 'running',
  progress REAL DEFAULT 0, scrap INTEGER NOT NULL DEFAULT 0, note TEXT DEFAULT '',
  project_id INTEGER REFERENCES projects(id) ON DELETE SET NULL, tray_snapshot TEXT DEFAULT '[]',
  trays_seen TEXT DEFAULT '[]', finalized INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS usage(
  id INTEGER PRIMARY KEY AUTOINCREMENT, print_id INTEGER NOT NULL REFERENCES prints(id) ON DELETE CASCADE,
  idx INTEGER NOT NULL DEFAULT 0, material TEXT DEFAULT '', color_hex TEXT DEFAULT '',
  grams REAL NOT NULL DEFAULT 0, waste_g REAL NOT NULL DEFAULT 0,
  spool_id INTEGER REFERENCES spools(id) ON DELETE SET NULL, booked INTEGER NOT NULL DEFAULT 0, cost REAL NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS catalog_brands(
  slug TEXT PRIMARY KEY, name TEXT NOT NULL, display TEXT NOT NULL, updated_at REAL, items INTEGER NOT NULL DEFAULT 0, error TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS catalog_items(
  id INTEGER PRIMARY KEY AUTOINCREMENT, slug TEXT NOT NULL, brand TEXT NOT NULL, material TEXT NOT NULL,
  color_name TEXT NOT NULL, color_hex TEXT NOT NULL, net_g REAL NOT NULL DEFAULT 1000, tare_g REAL, gtin TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_cat_brand ON catalog_items(brand, material);
CREATE INDEX IF NOT EXISTS idx_cat_gtin ON catalog_items(gtin);
"""
with _lock:
    _conn.executescript(SCHEMA)
    for _col in ("usage_error TEXT DEFAULT ''", "gcode_file TEXT DEFAULT ''", "usage_source TEXT DEFAULT ''"):
        try:
            _conn.execute("ALTER TABLE prints ADD COLUMN " + _col)
        except Exception:
            pass  # Spalte existiert schon
    _conn.commit()

DEFAULT_SETTINGS = {
    "currency": "€", "power_price_kwh": 0.35, "printer_watts": 110, "machine_cost_h": 0.15,
    "low_stock_g": 100, "auto_book": True, "catalog_seeded": False, "idle_workshop_min": 3, "scale_offset_g": 0,
    "cam_on_print": True,
    "night": {},
}


def q(sql, args=()):
    with _lock:
        return [dict(r) for r in _conn.execute(sql, args).fetchall()]


def one(sql, args=()):
    rows = q(sql, args)
    return rows[0] if rows else None


def run(sql, args=()):
    with _lock:
        cur = _conn.execute(sql, args)
        _conn.commit()
        return cur.lastrowid


def many(statements):
    """Mehrere Schreibvorgänge atomar."""
    with _lock:
        try:
            for sql, args in statements:
                _conn.execute(sql, args)
            _conn.commit()
        except Exception:
            _conn.rollback()
            raise


def get_settings():
    out = dict(DEFAULT_SETTINGS)
    for r in q("SELECT key,value FROM settings"):
        try:
            out[r["key"]] = json.loads(r["value"])
        except Exception:
            pass
    return out


def set_settings(d):
    for k, v in d.items():
        if k in DEFAULT_SETTINGS:
            run("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (k, json.dumps(v)))
    return get_settings()


def backup_to(path):
    with _lock:
        dst = sqlite3.connect(path)
        _conn.backup(dst)
        dst.close()


def now():
    return time.time()

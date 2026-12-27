"""Import von Herstellern, Materialien und Farben aus der Open Filament Database (MIT-Lizenz).

Quelle: https://api.openfilamentdatabase.org/  (je Marke eine JSON-Datei, täglich neu gebaut)
Der Pi lädt nur die Marken, die du auswählst. Bambu Lab bleibt fest im eingebauten Katalog.
Alles, was du von Hand eintippst, bleibt unberührt.
"""
import gzip
import json
import os
import threading
import time
import urllib.request

from . import db

BASE = os.environ.get("CATALOG_BASE_URL", "https://api.openfilamentdatabase.org").rstrip("/")
MAX_BYTES = 40 * 1024 * 1024
REFRESH_DAYS = 7
BUNDLE = os.path.join(os.path.dirname(__file__), "catalog_data.json.gz")

# Standard-Marken: Slug in der Datenbank -> Anzeigename (passend zum eingebauten Katalog, damit nichts doppelt erscheint)
DEFAULT_BRANDS = {"sunlu": "Sunlu", "geeetech": "Geeetech", "esun_3d": "eSun"}

_index_cache = {"ts": 0, "data": None}
_lock = threading.Lock()


def _get_json(url, timeout=90):
    req = urllib.request.Request(url, headers={"User-Agent": "filament-station/0.4"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("Datei unerwartet groß")
    return json.loads(raw)


def available_brands():
    """Alle Marken der Datenbank (Name + Slug), 1 Stunde zwischengespeichert."""
    if _index_cache["data"] and time.time() - _index_cache["ts"] < 3600:
        return _index_cache["data"]
    idx = _get_json(f"{BASE}/json/brands/index.json", timeout=30)
    out = sorted(({"slug": b["slug"], "name": b["name"], "path": b.get("path") or f"brands/{b['slug']}.json"}
                  for b in idx.get("brands", [])), key=lambda b: b["name"].lower())
    _index_cache.update(ts=time.time(), data=out)
    return out


def _find_list(data, key, needle=None):
    """Liste unter `key`; falls anders benannt, die erste Liste, deren Einträge das Feld `needle` haben."""
    v = data.get(key)
    if isinstance(v, list):
        return v
    if needle:
        for val in data.values():
            if isinstance(val, list) and val and isinstance(val[0], dict) and needle in val[0]:
                return val
    return []


def _hex(v):
    h = v.get("color_hex") or ""
    if not h and v.get("color_hexes"):
        h = v["color_hexes"][0]
    h = (h or "").strip()
    if h and not h.startswith("#"):
        h = "#" + h
    return h[:7] if len(h) >= 7 else "#888888"


def parse_brand(data, display):
    """Brand-JSON -> Liste von Zeilen (Marke, Material, Farbe, Netto, Leergewicht, GTIN)."""
    filaments = {f["id"]: f for f in _find_list(data, "filaments")}
    sizes = {}
    for sz in _find_list(data, "sizes", "filament_weight"):
        sizes.setdefault(sz.get("variant_id"), []).append(sz)
    rows = []
    for v in _find_list(data, "variants"):
        if v.get("discontinued"):
            continue
        f = filaments.get(v.get("filament_id"))
        if not f or f.get("discontinued"):
            continue
        fname, mat = (f.get("name") or "").strip(), (f.get("material") or "").strip()
        material = fname if (not mat or mat.lower() in fname.lower()) else f"{mat} {fname}".strip()
        if not material:
            continue
        opts = [s for s in sizes.get(v.get("id"), [])
                if not s.get("discontinued") and abs(float(s.get("diameter") or 1.75) - 1.75) < 0.05
                and s.get("container_material") != "refill" and not s.get("spool_refill")]
        if not opts and sizes.get(v.get("id")):
            continue  # es gibt nur 2,85 mm oder Nachfüllrollen
        if not opts:
            opts = [{"filament_weight": 1000}]  # keine Größe hinterlegt: 1 kg angenommen
        for s in opts:
            rows.append((display, material, (v.get("name") or "").strip() or "Farbe", _hex(v),
                         float(s.get("filament_weight") or 1000), s.get("empty_spool_weight"),
                         str(s.get("gtin") or s.get("ean") or "")))
    return rows


def import_brand(slug, name=None):
    """Lädt eine Marke und ersetzt deren bisherige Einträge. Gibt die Anzahl der Zeilen zurück."""
    with _lock:
        known = db.one("SELECT * FROM catalog_brands WHERE slug=?", (slug,))
        path = f"brands/{slug}.json"
        display = (known or {}).get("display") or DEFAULT_BRANDS.get(slug)
        try:
            if not display or not name:
                for b in available_brands():
                    if b["slug"] == slug:
                        display, name, path = display or b["name"], name or b["name"], b["path"]
            data = _get_json(f"{BASE}/json/{path}")
            display = display or (data.get("brand") or {}).get("name") or slug
            name = name or (data.get("brand") or {}).get("name") or display
            rows = parse_brand(data, display)
            if not rows:
                raise ValueError("Keine Farben in der Datei gefunden")
        except Exception as e:
            msg = f"{type(e).__name__}: {e}"[:200]
            db.run("INSERT INTO catalog_brands(slug,name,display,updated_at,items,error) VALUES(?,?,?,?,?,?) "
                   "ON CONFLICT(slug) DO UPDATE SET error=excluded.error",
                   (slug, name or slug, display or slug, (known or {}).get("updated_at"), (known or {}).get("items", 0), msg))
            raise
        stmts = [("DELETE FROM catalog_items WHERE slug=?", (slug,))]
        stmts += [("INSERT INTO catalog_items(slug,brand,material,color_name,color_hex,net_g,tare_g,gtin) VALUES(?,?,?,?,?,?,?,?)",
                   (slug, *r)) for r in rows]
        stmts.append(("INSERT INTO catalog_brands(slug,name,display,updated_at,items,error) VALUES(?,?,?,?,?,'') "
                      "ON CONFLICT(slug) DO UPDATE SET name=excluded.name, display=excluded.display, "
                      "updated_at=excluded.updated_at, items=excluded.items, error=''", (slug, name, display, time.time(), len(rows))))
        db.many(stmts)
        return len(rows)


def remove_brand(slug):
    db.many([("DELETE FROM catalog_items WHERE slug=?", (slug,)), ("DELETE FROM catalog_brands WHERE slug=?", (slug,))])


def bundle():
    """Fest mitgelieferter Katalog (ohne Internet nutzbar)."""
    try:
        with gzip.open(BUNDLE, "rt", encoding="utf-8") as fh:
            return json.load(fh)
    except FileNotFoundError:
        return {"built": 0, "brands": {}}


def seed_bundled():
    data = bundle()
    for slug, b in data["brands"].items():
        known = db.one("SELECT updated_at,items FROM catalog_brands WHERE slug=?", (slug,))
        if known and known["items"] and (known["updated_at"] or 0) >= data["built"]:
            continue
        stmts = [("DELETE FROM catalog_items WHERE slug=?", (slug,))]
        stmts += [("INSERT INTO catalog_items(slug,brand,material,color_name,color_hex,net_g,tare_g,gtin) VALUES(?,?,?,?,?,?,?,?)",
                   (slug, b["display"], *r)) for r in b["rows"]]
        stmts.append(("INSERT OR REPLACE INTO catalog_brands(slug,name,display,updated_at,items,error) VALUES(?,?,?,?,?,'')",
                      (slug, b["name"], b["display"], data["built"], len(b["rows"]))))
        db.many(stmts)


def refresh_all(only_old=False):
    """Aktualisiert alle gewählten Marken. Gibt {slug: Anzahl oder Fehlertext} zurück."""
    out = {}
    fixed = bundle()["brands"]
    for b in db.q("SELECT * FROM catalog_brands"):
        if b["slug"] in fixed:
            continue
        if only_old and b["updated_at"] and not b["error"] and time.time() - b["updated_at"] < REFRESH_DAYS * 86400:
            continue
        try:
            out[b["slug"]] = import_brand(b["slug"], b["name"])
        except Exception as e:
            out[b["slug"]] = f"Fehler: {e}"
    return out


# ------------------------------------------------------------------ Ausgabe für die Oberfläche
def catalog_extension():
    """Importierte Daten als {brand: {material: [ {name, hex, sizes:[{net_g,tare_g,gtin}] } ]}}."""
    out = {}
    for r in db.q("SELECT brand,material,color_name,color_hex,net_g,tare_g,gtin FROM catalog_items ORDER BY brand,material,color_name"):
        mats = out.setdefault(r["brand"], {})
        colors = mats.setdefault(r["material"], {})
        c = colors.setdefault((r["color_name"], r["color_hex"]), {"name": r["color_name"], "hex": r["color_hex"], "sizes": []})
        old = next((z for z in c["sizes"] if z["net_g"] == r["net_g"]), None)
        if old:  # gleiche Größe (z. B. Nachfüllrolle) nur einmal anzeigen
            old["tare_g"] = old["tare_g"] or r["tare_g"]
            old["gtin"] = old["gtin"] or r["gtin"]
        else:
            c["sizes"].append({"net_g": r["net_g"], "tare_g": r["tare_g"], "gtin": r["gtin"]})
    return {b: {m: list(cols.values()) for m, cols in mats.items()} for b, mats in out.items()}

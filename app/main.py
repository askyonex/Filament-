"""Filament-Station: Server mit Weboberfläche (FastAPI)."""
import asyncio
import hashlib
import hmac
import json
import os
import re
import subprocess
import tempfile
import threading
import time
from datetime import datetime

from fastapi import Body, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from . import catalog, catalog_import, db, labels
from . import night
from .printers import SimPrinter, book_print, fetch_camera_frames, manager, unbook_print
from .scale import hub

VERSION = "0.9.0"
STATIC = os.path.join(os.path.dirname(__file__), "static")
PIN = os.environ.get("ACCESS_PIN", "")
BRIDGE_TOKEN = os.environ.get("BRIDGE_TOKEN", "")
COOKIE = "fs_auth"

app = FastAPI(title="Filament-Station", version=VERSION)


def _sig():
    return hmac.new(PIN.encode(), b"filament-station", hashlib.sha256).hexdigest()


@app.middleware("http")
async def guard(request: Request, call_next):
    path = request.url.path
    if PIN:
        open_path = path in ("/login",) or path.startswith("/static/login")
        bridge_ok = path == "/api/scale" and request.method == "POST" and BRIDGE_TOKEN \
            and hmac.compare_digest(request.headers.get("x-bridge-token", ""), BRIDGE_TOKEN)
        cookie_ok = hmac.compare_digest(request.cookies.get(COOKIE, ""), _sig())
        if not (open_path or bridge_ok or cookie_ok):
            if path.startswith("/api"):
                return JSONResponse({"detail": "Anmeldung nötig"}, status_code=401)
            return RedirectResponse("/login")
    elif BRIDGE_TOKEN and path == "/api/scale" and request.method == "POST":
        if not hmac.compare_digest(request.headers.get("x-bridge-token", ""), BRIDGE_TOKEN):
            return JSONResponse({"detail": "Token falsch"}, status_code=403)
    return await call_next(request)


LOGIN_HTML = """<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>Anmelden</title><body style="font-family:system-ui;background:#0f1218;color:#e8ecf3;display:grid;place-items:center;height:100vh;margin:0">
<form method=post style="display:grid;gap:12px;width:260px"><h2 style="margin:0">Filament-Station</h2>
<input name=pin type=password placeholder="PIN" autofocus style="padding:14px;border-radius:10px;border:1px solid #333;background:#181d27;color:#fff;font-size:18px">
<button style="padding:14px;border-radius:10px;border:0;background:#2a59d6;color:#fff;font-size:16px">Anmelden</button>%s</form>"""


@app.get("/login", response_class=HTMLResponse)
def login_form():
    return LOGIN_HTML % ""


@app.post("/login")
async def login(request: Request):
    form = await request.form()
    if PIN and hmac.compare_digest(str(form.get("pin", "")), PIN):
        r = RedirectResponse("/", status_code=303)
        r.set_cookie(COOKIE, _sig(), max_age=86400 * 365, httponly=True, samesite="lax")
        return r
    return HTMLResponse(LOGIN_HTML % "<p style='color:#f66'>PIN falsch</p>", status_code=401)


# ------------------------------------------------------------------------------------------------ Start / Status
@app.on_event("startup")
def startup():
    if os.environ.get("DEMO") == "1" and not db.q("SELECT 1 FROM printers LIMIT 1"):
        db.run("INSERT INTO printers(name,model,demo) VALUES('Demo-P1S','P1S',1)")
    manager.load_all()
    if os.environ.get("SCALE_LOCAL") == "1":
        threading.Thread(target=_local_scale_loop, daemon=True).start()
    catalog_import.seed_bundled()
    night.start()


def _local_scale_loop():
    """Waage steckt direkt am Pi (SCALE_LOCAL=1): Server liest sie selbst, wie sonst die Brücke."""
    import sys
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "bridge"))
    from dymo_reader import DymoReader
    r = DymoReader()
    while True:
        w, stable, dev = r.read()
        hub.update(w, stable, dev, "Pi (lokal)", r.note if dev == "off" else "")
        time.sleep(0.05)


@app.get("/api/status")
def status():
    return {"version": VERSION, "scale": hub.snapshot(), "time": time.time(), "pin": bool(PIN)}


@app.get("/", response_class=HTMLResponse)
def index():
    html = open(os.path.join(STATIC, "index.html"), encoding="utf-8").read().replace("__V__", f"{VERSION}-{_build()}")
    return HTMLResponse(html, headers={"Cache-Control": "no-cache"})


# ------------------------------------------------------------------------------------------------ Waage
@app.get("/api/scale")
def scale_get():
    s = hub.snapshot()
    off = db.get_settings().get("scale_offset_g", 0) or 0
    if s["weight_g"] is not None:
        s["weight_g"] = round(s["weight_g"] + off, 1)
    return s


@app.post("/api/scale")
def scale_post(body: dict = Body(...)):
    hub.update(body.get("weight_g"), body.get("stable", False), body.get("device", "on"), body.get("source", "Brücke"))
    return {"ok": True}


@app.get("/api/scale/stream")
async def scale_stream(request: Request):
    async def gen():
        last_v, last_json, last_send = -1, "", 0.0
        while True:
            if await request.is_disconnected():
                return
            s = scale_get()
            j = json.dumps({k: s[k] for k in ("state", "weight_g", "stable", "source")})
            if j != last_json or time.time() - last_send > 3:
                last_json, last_send = j, time.time()
                yield f"data: {j}\n\n"
            await asyncio.sleep(0.2)
    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.get("/api/suggest")
def suggest(weight: float):
    """Welche Spule liegt auf der Waage? Vergleicht das Gewicht mit Rest + Leergewicht jeder Spule."""
    out = []
    for s in db.q("SELECT * FROM spools WHERE archived=0"):
        expected = s["remaining_g"] + s["tare_g"]
        diff = weight - expected
        # verbraucht ist möglich (Gewicht kleiner), deutlich mehr als erwartet eher nicht
        if -max(120, s["net_g"] * 0.25) <= diff <= 25 and weight >= s["tare_g"] - 25:
            out.append({**s, "expected_g": round(expected, 1), "diff_g": round(diff, 1)})
    out.sort(key=lambda x: abs(x["diff_g"]))
    return out[:6]


# ------------------------------------------------------------------------------------------------ Update
def _build():
    try:
        with open(os.path.join(os.path.dirname(__file__), "..", "BUILD")) as f:
            return int(f.read().strip())
    except (OSError, ValueError):
        return 0


@app.get("/api/update")
def update_status():
    out = {"build": _build(), "message": "Noch nicht nach Updates gesucht.", "time": None}
    try:
        with open(os.path.join(db.DATA_DIR, "update-status.json"), encoding="utf-8") as f:
            d = json.load(f)
        out.update(message=d["message"], time=d["time"])
    except (OSError, ValueError, KeyError):
        pass
    return out


@app.post("/api/update")
def update_request():
    # systemd (filament-update.path) sieht die Datei und startet das Update als root
    with open(os.path.join(db.DATA_DIR, "update-request"), "w") as f:
        f.write("1")
    return {"ok": True}


# ------------------------------------------------------------------------------------------------ Netzwerk (nur am Display)
RUN_DIR = os.environ.get("FS_RUN", "/run/filament-station")


def _on_device(request: Request):
    # Nur der Browser am Pi selbst. Über das Netz (auch über Caddy/HTTPS) ist nichts änderbar.
    return bool(request.client) and request.client.host in ("127.0.0.1", "::1") and "x-forwarded-for" not in request.headers


def _cmd(*args):
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=20).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def _fields(line):
    return [f.replace("\\:", ":").replace("\\\\", "\\") for f in re.split(r"(?<!\\):", line)]


@app.get("/api/net")
def net_status(request: Request):
    if not _on_device(request):
        return {"local": False}
    nets, current = {}, ""
    for line in _cmd("nmcli", "-t", "-f", "IN-USE,SIGNAL,SSID", "device", "wifi", "list").splitlines():
        f = _fields(line)
        if len(f) < 3 or not f[2]:
            continue
        nets[f[2]] = max(nets.get(f[2], 0), int(f[1] or 0))
        if f[0] == "*":
            current = f[2]
    result = {}
    try:
        with open(os.path.join(RUN_DIR, "netz-status.json"), encoding="utf-8") as fh:
            result = json.load(fh)
    except (OSError, ValueError):
        pass
    return {"local": True, "wifi": current, "networks": sorted(nets, key=lambda n: -nets[n]),
            "ip": " ".join(a for a in _cmd("hostname", "-I").split() if "." in a),
            "ssh": _cmd("systemctl", "is-active", "ssh").strip() == "active",
            "message": result.get("message", ""), "time": result.get("time"),
            "busy": os.path.exists(os.path.join(RUN_DIR, "netz-request"))}


@app.post("/api/net")
def net_change(request: Request, body: dict = Body(...)):
    if not _on_device(request):
        raise HTTPException(403, "Nur direkt am Display der Station möglich")
    action = body.get("action")
    ssid, pw = str(body.get("ssid") or ""), str(body.get("password") or "")
    if any(ord(c) < 32 or ord(c) == 127 for c in ssid + pw):
        raise HTTPException(400, "Unerlaubte Zeichen")
    if action == "wifi":
        if not ssid or len(ssid.encode()) > 32:
            raise HTTPException(400, "Bitte ein WLAN wählen")
        if pw and not 8 <= len(pw) <= 63:
            raise HTTPException(400, "Das WLAN-Passwort hat 8 bis 63 Zeichen")
    elif action == "ssh_on":
        if len(pw) < 8:
            raise HTTPException(400, "Das SSH-Passwort braucht mindestens 8 Zeichen")
    elif action != "ssh_off":
        raise HTTPException(400, "Unbekannte Aktion")
    # Nur im Arbeitsspeicher (tmpfs); der root-Helfer liest die Datei und löscht sie sofort
    os.makedirs(RUN_DIR, exist_ok=True)
    tmp = os.path.join(RUN_DIR, "netz-neu")
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as fh:
        json.dump({"action": action, "ssid": ssid, "password": pw}, fh)
    os.replace(tmp, os.path.join(RUN_DIR, "netz-request"))
    return {"ok": True}


# ------------------------------------------------------------------------------------------------ Katalog
@app.get("/api/catalog")
def get_catalog():
    cat = catalog.as_json()
    imported = catalog_import.catalog_extension()
    # Bambu Lab: eingebaute Arten behalten und ergänzen. Andere Marken: Katalog ersetzt die eingebauten Einträge.
    tare_default = {b: next(iter(mats.values()))["tare_g"] for b, mats in cat["brands"].items()}
    for b in imported:
        if b != "Bambu Lab":
            cat["brands"].pop(b, None)
    colors_by = {}
    for b, mats in imported.items():
        for m, cols in mats.items():
            sizes = [s for c in cols for s in c["sizes"]]
            nets = [s["net_g"] for s in sizes]
            net = 1000 if 1000 in nets else max(set(nets), key=nets.count)
            tares = [s["tare_g"] for s in sizes if s["net_g"] == net and s["tare_g"]]
            cat["brands"].setdefault(b, {})[m] = {"net_g": net, "tare_g": round(sum(tares) / len(tares)) if tares else tare_default.get(b, 250)}
        colors_by[b] = mats
    cat["colors_by"] = colors_by
    # Arten ohne hinterlegte Farben trotzdem anbieten
    for info in catalog_import.bundle()["brands"].values():
        for m in info["materials"]:
            cat["brands"].setdefault(info["display"], {}).setdefault(m, {"net_g": 1000, "tare_g": tare_default.get(info["display"], 250)})
    # eigene, schon verwendete Kombinationen ergänzen
    for r in db.q("SELECT DISTINCT brand,material,net_g,tare_g FROM spools"):
        cat["brands"].setdefault(r["brand"], {}).setdefault(r["material"], {"net_g": r["net_g"], "tare_g": r["tare_g"]})
    seen = {c["hex"].lower() for c in cat["colors"]}
    for r in db.q("SELECT DISTINCT color_name,color_hex FROM spools WHERE color_name!=''"):
        if r["color_hex"].lower() not in seen:
            cat["colors"].append({"name": r["color_name"], "hex": r["color_hex"]})
            seen.add(r["color_hex"].lower())
    # Reihenfolge: die drei Hauptmarken oben, dann alphabetisch, "Eigenes" zuletzt
    top = ["Bambu Lab", "Sunlu", "Geeetech"]
    order = sorted(cat["brands"], key=lambda b: (top.index(b) if b in top else (4 if b == "Eigenes" else 3), b.lower()))
    cat["brands"] = {b: dict(sorted(cat["brands"][b].items(), key=lambda kv: kv[0].lower())) for b in order}
    cat["fixed"] = list(catalog_import.bundle()["brands"])
    return cat


@app.get("/api/catalog/brands")
def catalog_brands():
    return db.q("SELECT slug,name,display,updated_at,items,error FROM catalog_brands ORDER BY display")


@app.get("/api/catalog/available")
def catalog_available():
    try:
        have = {b["slug"] for b in db.q("SELECT slug FROM catalog_brands")}
        return [b for b in catalog_import.available_brands() if b["slug"] not in have]
    except Exception as e:
        raise HTTPException(502, f"Katalog nicht erreichbar: {e}")


@app.post("/api/catalog/brands")
def catalog_add(body: dict = Body(...)):
    try:
        n = catalog_import.import_brand(body["slug"], body.get("name"))
    except Exception as e:
        raise HTTPException(502, f"Import fehlgeschlagen: {e}")
    return {"items": n}


@app.post("/api/catalog/refresh")
def catalog_refresh(body: dict = Body(default={})):
    if body.get("slug"):
        try:
            return {body["slug"]: catalog_import.import_brand(body["slug"])}
        except Exception as e:
            raise HTTPException(502, f"Import fehlgeschlagen: {e}")
    return catalog_import.refresh_all()


@app.delete("/api/catalog/brands/{slug}")
def catalog_remove(slug: str):
    catalog_import.remove_brand(slug)
    return {"ok": True}


# ------------------------------------------------------------------------------------------------ Spulen
SPOOL_FIELDS = ("brand", "material", "color_name", "color_hex", "net_g", "tare_g", "remaining_g", "price", "location",
                "ean", "uid", "sealed", "opened_at", "dried_at", "notes")


def spool_view(s):
    s = dict(s)
    s["pct"] = round(100 * s["remaining_g"] / s["net_g"]) if s["net_g"] else 0
    s["open_days"] = round((db.now() - s["opened_at"]) / 86400) if s.get("opened_at") and not s.get("sealed") else None
    lim = catalog.open_limit_days(s["material"])
    ref = max(s.get("dried_at") or 0, s.get("opened_at") or 0)
    s["too_long_open"] = bool(lim and not s["sealed"] and ref and (db.now() - ref) / 86400 > lim)
    slot = db.one("SELECT s.printer_id,s.ams,s.slot,p.name FROM slots s JOIN printers p ON p.id=s.printer_id WHERE s.spool_id=?", (s["id"],))
    s["in_printer"] = slot
    return s


@app.get("/api/spools")
def spools(archived: int = 0):
    return [spool_view(s) for s in db.q("SELECT * FROM spools WHERE archived=? ORDER BY id DESC", (archived,))]


@app.post("/api/spools")
def spool_create(body: dict = Body(...)):
    count = max(1, min(50, int(body.get("count", 1))))
    ids = []
    sealed = 1 if body.get("sealed", True) else 0
    net = float(body.get("net_g") or 1000)
    tare = float(body.get("tare_g") or 250)
    rem = net if sealed else float(body.get("remaining_g") if body.get("remaining_g") is not None else net)
    for _ in range(count):
        ids.append(db.run("""INSERT INTO spools(brand,material,color_name,color_hex,net_g,tare_g,remaining_g,price,location,ean,
                             sealed,opened_at,weighed_at,notes,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                          (body.get("brand", ""), body.get("material", "PLA"), body.get("color_name", ""),
                           body.get("color_hex", "#888888"), net, tare, rem,
                           body.get("price") if body.get("price") not in ("", None) else None, body.get("location", ""),
                           body.get("ean", ""), sealed, None if sealed else db.now(),
                           db.now() if body.get("from_scale") else None, body.get("notes", ""), db.now())))
        db.run("INSERT INTO history(spool_id,ts,kind,delta_g,remaining_g,note) VALUES(?,?,?,?,?,?)",
               (ids[-1], db.now(), "new", 0, rem, "Angelegt" + (" (angebrochen)" if not sealed else "")))
    return {"ids": ids}


@app.get("/api/spools/{sid}")
def spool_get(sid: int):
    s = db.one("SELECT * FROM spools WHERE id=?", (sid,))
    if not s:
        raise HTTPException(404, "Spule nicht gefunden")
    v = spool_view(s)
    v["history"] = db.q("SELECT * FROM history WHERE spool_id=? ORDER BY ts DESC LIMIT 100", (sid,))
    return v


@app.put("/api/spools/{sid}")
def spool_update(sid: int, body: dict = Body(...)):
    old = db.one("SELECT * FROM spools WHERE id=?", (sid,))
    if not old:
        raise HTTPException(404, "Spule nicht gefunden")
    sets, args = [], []
    for k in SPOOL_FIELDS:
        if k in body:
            sets.append(f"{k}=?")
            v = body[k]
            args.append(None if v == "" and k in ("price", "opened_at", "dried_at") else v)
    if "sealed" in body and not body["sealed"] and old["sealed"] and "opened_at" not in body:
        sets.append("opened_at=?")
        args.append(db.now())
    if sets:
        db.run(f"UPDATE spools SET {','.join(sets)} WHERE id=?", (*args, sid))
    if "remaining_g" in body and abs(float(body["remaining_g"]) - old["remaining_g"]) > 0.05:
        db.run("INSERT INTO history(spool_id,ts,kind,delta_g,remaining_g,note) VALUES(?,?,?,?,?,?)",
               (sid, db.now(), "manual", float(body["remaining_g"]) - old["remaining_g"], float(body["remaining_g"]), "Von Hand geändert"))
    return spool_get(sid)


@app.delete("/api/spools/{sid}")
def spool_archive(sid: int, hard: int = 0):
    if hard:
        db.run("DELETE FROM spools WHERE id=?", (sid,))
    else:
        db.run("UPDATE spools SET archived=1 WHERE id=?", (sid,))
        db.run("DELETE FROM slots WHERE spool_id=?", (sid,))
    return {"ok": True}


@app.post("/api/spools/{sid}/restore")
def spool_restore(sid: int):
    db.run("UPDATE spools SET archived=0 WHERE id=?", (sid,))
    return {"ok": True}


@app.post("/api/spools/{sid}/weigh")
def spool_weigh(sid: int, body: dict = Body(...)):
    """Wiegen: Bruttogewicht (Spule + Filament) -> Rest = Gewicht - Leergewicht."""
    s = db.one("SELECT * FROM spools WHERE id=?", (sid,))
    if not s:
        raise HTTPException(404, "Spule nicht gefunden")
    gross = float(body["gross_g"])
    rem = max(0.0, round(gross - s["tare_g"], 1))
    db.many([
        ("UPDATE spools SET remaining_g=?, weighed_at=? WHERE id=?", (rem, db.now(), sid)),
        ("INSERT INTO history(spool_id,ts,kind,delta_g,remaining_g,note) VALUES(?,?,?,?,?,?)",
         (sid, db.now(), "weigh", rem - s["remaining_g"], rem, f"Gewogen: {gross:.1f} g brutto")),
    ])
    return spool_get(sid)


@app.post("/api/spools/{sid}/tare")
def spool_tare(sid: int, body: dict = Body(...)):
    """Leere Spule wiegen: setzt das Leergewicht dieser Spule (und der Rest wird neu berechnet, wenn gewünscht)."""
    s = db.one("SELECT * FROM spools WHERE id=?", (sid,))
    if not s:
        raise HTTPException(404, "Spule nicht gefunden")
    tare = float(body["tare_g"])
    db.run("UPDATE spools SET tare_g=? WHERE id=?", (tare, sid))
    db.run("INSERT INTO history(spool_id,ts,kind,delta_g,remaining_g,note) VALUES(?,?,?,?,?,?)",
           (sid, db.now(), "tare", 0, s["remaining_g"], f"Leergewicht {tare:.1f} g"))
    return spool_get(sid)


@app.post("/api/spools/{sid}/dried")
def spool_dried(sid: int):
    db.run("UPDATE spools SET dried_at=? WHERE id=?", (db.now(), sid))
    return spool_get(sid)


@app.get("/api/spools/{sid}/label.png")
def spool_label(sid: int):
    s = db.one("SELECT * FROM spools WHERE id=?", (sid,))
    if not s:
        raise HTTPException(404)
    return Response(labels.label_png(s), media_type="image/png")


@app.get("/labels", response_class=HTMLResponse)
def labels_page(ids: str = ""):
    """Druckseite: öffnet den Druckdialog des Rechners, der auf einen Etikettendrucker (z. B. Brother QL) zeigen kann."""
    id_list = [int(x) for x in ids.split(",") if x.strip().isdigit()]
    if not id_list:
        id_list = [s["id"] for s in db.q("SELECT id FROM spools WHERE archived=0 ORDER BY id")]
    imgs = "".join(f'<div class=l><img src="/api/spools/{i}/label.png"></div>' for i in id_list)
    return f"""<!doctype html><meta charset=utf-8><title>Etiketten</title>
<style>@page{{size:62mm 24mm;margin:0}}body{{margin:0}}.l{{width:62mm;height:24mm;page-break-after:always;display:flex}}
.l img{{width:100%;height:100%;object-fit:contain}}@media screen{{body{{background:#ddd;padding:10px}}.l{{background:#fff;margin:6px;box-shadow:0 1px 4px #0003}}}}</style>
<body>{imgs}<script>setTimeout(()=>window.print(),600)</script>"""


@app.get("/api/lookup")
def lookup(code: str):
    """Gescannter Code: FS-<Nummer> (unser Etikett) oder EAN."""
    code = code.strip()
    if code.upper().startswith("FS-") and code[3:].isdigit():
        s = db.one("SELECT * FROM spools WHERE id=?", (int(code[3:]),))
        return {"type": "spool", "spool": spool_view(s)} if s else {"type": "unknown"}
    if re.fullmatch(r"[A-Za-z0-9._\-]{4,40}", code):  # EAN oder Herstellercode (auch mit Buchstaben, z. B. 03460712E)
        s = db.one("SELECT * FROM spools WHERE UPPER(ean)=UPPER(?) AND archived=0", (code,))
        if s:
            return {"type": "spool", "spool": spool_view(s)}
        t = db.one("SELECT brand,material,color_name,color_hex,net_g,tare_g,ean FROM spools WHERE UPPER(ean)=UPPER(?) ORDER BY id DESC", (code,))
        if not t:
            c = db.one("SELECT brand,material,color_name,color_hex,net_g,tare_g FROM catalog_items WHERE gtin=? LIMIT 1", (code,))
            t = {**c, "ean": code} if c else None
            if t and t["tare_g"] is None:
                t["tare_g"] = 250
        return {"type": "ean", "template": t, "ean": code}
    return {"type": "unknown"}


# ------------------------------------------------------------------------------------------------ Drucker
def _printer_public(p):
    p = dict(p)
    p["access_code_set"] = bool(p.pop("access_code", ""))
    return p


@app.get("/api/printers")
def printers_list():
    out = []
    for p in db.q("SELECT * FROM printers ORDER BY id"):
        st = manager.status(p["id"])
        slots = db.q("SELECT * FROM slots WHERE printer_id=?", (p["id"],))
        smap = {(s["ams"], s["slot"]): s["spool_id"] for s in slots}
        spool_cache = {}
        trays = []
        for t in st.get("trays", []):
            sid = smap.get((t["ams"], t["slot"]))
            if sid and sid not in spool_cache:
                row = db.one("SELECT * FROM spools WHERE id=?", (sid,))
                spool_cache[sid] = spool_view(row) if row else None
            sp = spool_cache.get(sid)
            warn = None
            from .catalog import base_material
            if not sp and t["type"]:
                warn = "Keine Spule zugeordnet"
            elif sp and t["type"] and base_material(sp["material"]) != base_material(t["type"]):
                warn = f"Drucker meldet {t['type']}, Spule ist {sp['material']}"
            elif sp and sp["remaining_g"] < db.get_settings()["low_stock_g"]:
                warn = "Spule fast leer"
            elif sp and sp["too_long_open"]:
                warn = "Filament zu lange offen, trocknen?"
            trays.append({**t, "spool": sp, "warn": warn})
        s = st.get("state", {})
        out.append({**_printer_public(p), "connected": st["connected"], "error": st.get("error", ""),
                    "gcode_state": s.get("gcode_state", ""), "name_job": s.get("subtask_name", ""),
                    "percent": s.get("mc_percent", 0), "remaining_min": s.get("mc_remaining_time", 0),
                    "layer": s.get("layer_num", 0), "layers": s.get("total_layer_num", 0),
                    "nozzle": s.get("nozzle_temper"), "bed": s.get("bed_temper"),
                    "tray_now": str(s.get("ams", {}).get("tray_now", "255")), "light": st.get("light", False),
                    "humidity": [{"ams": int(u.get("id", 0)), "level": u.get("humidity")} for u in s.get("ams", {}).get("ams", []) or []],
                    "trays": trays})
    return out


@app.post("/api/printers")
def printer_add(body: dict = Body(...)):
    pid = db.run("INSERT INTO printers(name,ip,serial,access_code,model,demo) VALUES(?,?,?,?,?,?)",
                 (body.get("name", "Drucker"), body.get("ip", "").strip(), body.get("serial", "").strip(),
                  body.get("access_code", "").strip(), body.get("model", "P1S"), 1 if body.get("demo") else 0))
    manager.connect(db.one("SELECT * FROM printers WHERE id=?", (pid,)))
    return {"id": pid}


@app.put("/api/printers/{pid}")
def printer_update(pid: int, body: dict = Body(...)):
    for k in ("name", "ip", "serial", "access_code", "model"):
        if k in body and not (k == "access_code" and not body[k]):
            db.run(f"UPDATE printers SET {k}=? WHERE id=?", (str(body[k]).strip(), pid))
    manager.connect(db.one("SELECT * FROM printers WHERE id=?", (pid,)))
    return {"ok": True}


@app.delete("/api/printers/{pid}")
def printer_delete(pid: int):
    manager.disconnect(pid)
    db.run("DELETE FROM printers WHERE id=?", (pid,))
    return {"ok": True}


@app.put("/api/printers/{pid}/slots/{ams}/{slot}")
def slot_assign(pid: int, ams: int, slot: int, body: dict = Body(...)):
    sid = body.get("spool_id")
    if sid is None:
        db.run("DELETE FROM slots WHERE printer_id=? AND ams=? AND slot=?", (pid, ams, slot))
    else:
        db.run("DELETE FROM slots WHERE spool_id=?", (sid,))  # eine Spule steckt nur an einer Stelle
        db.run("INSERT INTO slots(printer_id,ams,slot,spool_id) VALUES(?,?,?,?) ON CONFLICT(printer_id,ams,slot) "
               "DO UPDATE SET spool_id=excluded.spool_id", (pid, ams, slot, sid))
    return {"ok": True}


@app.post("/api/printers/{pid}/light")
def printer_light(pid: int, body: dict = Body(...)):
    c = manager.conns.get(pid)
    if not c:
        raise HTTPException(404, "Drucker nicht verbunden")
    c.set_light(bool(body.get("on")))
    return {"ok": True}


@app.get("/api/printers/{pid}/camera.mjpg")
def printer_camera(pid: int):
    """Live-Bild (P1/A1, TLS-Port 6000). Noch nicht an einem echten Drucker getestet."""
    row = db.one("SELECT * FROM printers WHERE id=?", (pid,))
    if not row or row["demo"]:
        raise HTTPException(404, "Keine Kamera")
    stopped = {"v": False}

    def gen():
        try:
            for img in fetch_camera_frames(row, lambda: stopped["v"]):
                yield b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: " + str(len(img)).encode() + b"\r\n\r\n" + img + b"\r\n"
        except Exception:
            return
        finally:
            stopped["v"] = True
    return StreamingResponse(gen(), media_type="multipart/x-mixed-replace; boundary=frame")


@app.post("/api/demo/print")
def demo_print(body: dict = Body(default={})):
    for pid, c in manager.conns.items():
        if isinstance(c, SimPrinter):
            c.start_demo_print(body.get("name", "Demo-Halterung"), 8)
            return {"ok": True}
    raise HTTPException(404, "Kein Demo-Drucker. Starte mit DEMO=1.")


# ------------------------------------------------------------------------------------------------ Drucke
def print_view(p, with_usage=True):
    st = db.get_settings()
    usage = db.q("SELECT u.*, s.brand, s.material AS s_material, s.color_name, s.color_hex AS s_color, s.price, s.net_g "
                 "FROM usage u LEFT JOIN spools s ON s.id=u.spool_id WHERE u.print_id=? ORDER BY u.idx", (p["id"],))
    dur_h = ((p["ended_at"] or db.now()) - p["started_at"]) / 3600
    mat = 0.0
    for u in usage:
        if u["booked"]:
            mat += u["cost"]
        elif u["price"] and u["net_g"]:
            mat += u["price"] / u["net_g"] * (u["grams"] + (u["waste_g"] or 0))
    power = dur_h * st["printer_watts"] / 1000 * st["power_price_kwh"]
    machine = dur_h * st["machine_cost_h"]
    printer = db.one("SELECT name FROM printers WHERE id=?", (p["printer_id"],)) if p["printer_id"] else None
    proj = db.one("SELECT name FROM projects WHERE id=?", (p["project_id"],)) if p["project_id"] else None
    total_g = sum(u["grams"] + (u["waste_g"] or 0) for u in usage)
    booked = bool(usage) and all(u["booked"] for u in usage)
    pending = any(not u["spool_id"] for u in usage) or any(not u["booked"] for u in usage)
    v = {**{k: p[k] for k in ("id", "printer_id", "name", "started_at", "ended_at", "status", "progress", "scrap", "note", "project_id")},
         "printer": printer["name"] if printer else "", "project": proj["name"] if proj else "",
         "duration_h": round(dur_h, 2), "grams": round(total_g, 1), "cost_material": round(mat, 2),
         "cost_power": round(power, 2), "cost_machine": round(machine, 2),
         "cost_total": round(mat + power + machine, 2), "booked": booked,
         "usage_error": p.get("usage_error") or "", "usage_source": p.get("usage_source") or "", "needs_decision": pending and p["status"] != "running",
         "no_usage": not usage and p["status"] != "running"}
    if with_usage:
        v["usage"] = [{k: u[k] for k in ("id", "idx", "material", "color_hex", "grams", "waste_g", "spool_id", "booked")}
                      | {"spool_label": f"#{u['spool_id']} {u['brand']} {u['s_material']} {u['color_name']}".strip() if u["spool_id"] else ""}
                      for u in usage]
    return v


@app.get("/api/prints")
def prints_list(printer_id: int = 0, limit: int = 200):
    rows = db.q("SELECT * FROM prints " + ("WHERE printer_id=? " if printer_id else "") + "ORDER BY started_at DESC LIMIT ?",
                (printer_id, limit) if printer_id else (limit,))
    return [print_view(p) for p in rows]


@app.get("/api/prints/{prid}")
def print_get(prid: int):
    p = db.one("SELECT * FROM prints WHERE id=?", (prid,))
    if not p:
        raise HTTPException(404)
    return print_view(p)


@app.put("/api/prints/{prid}")
def print_update(prid: int, body: dict = Body(...)):
    for k in ("name", "note", "scrap", "project_id"):
        if k in body:
            db.run(f"UPDATE prints SET {k}=? WHERE id=?", (body[k] if body[k] != "" else None, prid))
    return print_get(prid)


@app.post("/api/prints/{prid}/usage")
def print_set_usage(prid: int, body: dict = Body(...)):
    """Verbrauch von Hand festlegen/ändern: usages = [{id?, spool_id, grams, waste_g}] (nur für nicht gebuchte Zeilen)."""
    for u in body.get("usages", []):
        if u.get("id"):
            row = db.one("SELECT booked FROM usage WHERE id=? AND print_id=?", (u["id"], prid))
            if row and row["booked"]:
                continue
            db.run("UPDATE usage SET spool_id=?, grams=?, waste_g=? WHERE id=?",
                   (u.get("spool_id"), float(u.get("grams", 0)), float(u.get("waste_g", 0)), u["id"]))
        else:
            n = db.one("SELECT COALESCE(MAX(idx),0)+1 AS n FROM usage WHERE print_id=?", (prid,))["n"]
            db.run("INSERT INTO usage(print_id,idx,grams,waste_g,spool_id) VALUES(?,?,?,?,?)",
                   (prid, n, float(u.get("grams", 0)), float(u.get("waste_g", 0)), u.get("spool_id")))
    return print_get(prid)


@app.delete("/api/usage/{uid}")
def usage_delete(uid: int):
    u = db.one("SELECT * FROM usage WHERE id=?", (uid,))
    if u and not u["booked"]:
        db.run("DELETE FROM usage WHERE id=?", (uid,))
    return {"ok": True}


@app.post("/api/prints/{prid}/fetch-usage")
def print_fetch_usage(prid: int):
    ok, msg = manager.refetch_usage(prid)
    return {"ok": ok, "message": msg, "print": print_get(prid)}


@app.post("/api/prints/{prid}/book")
def print_book(prid: int):
    n = book_print(prid)
    return {"booked": n, "print": print_get(prid)}


@app.post("/api/prints/{prid}/unbook")
def print_unbook(prid: int):
    unbook_print(prid)
    return print_get(prid)


@app.delete("/api/prints/{prid}")
def print_delete(prid: int):
    unbook_print(prid)
    db.run("DELETE FROM prints WHERE id=?", (prid,))
    return {"ok": True}


# ------------------------------------------------------------------------------------------------ Projekte
def project_view(pr):
    prints = [print_view(p, False) for p in db.q("SELECT * FROM prints WHERE project_id=?", (pr["id"],))]
    cost = sum(p["cost_total"] for p in prints)
    work = pr["work_hours"] * pr["hourly_rate"]
    price = (cost + work) * (1 + pr["markup_pct"] / 100)
    return {**pr, "prints": len(prints), "print_cost": round(cost, 2), "work_cost": round(work, 2),
            "sell_price": round(price, 2), "grams": round(sum(p["grams"] for p in prints), 1)}


@app.get("/api/projects")
def projects_list():
    return [project_view(p) for p in db.q("SELECT * FROM projects ORDER BY id DESC")]


@app.post("/api/projects")
def project_add(body: dict = Body(...)):
    pid = db.run("INSERT INTO projects(name,work_hours,hourly_rate,markup_pct,created_at) VALUES(?,?,?,?,?)",
                 (body.get("name", "Projekt"), float(body.get("work_hours") or 0), float(body.get("hourly_rate") or 0),
                  float(body.get("markup_pct") or 0), db.now()))
    return {"id": pid}


@app.put("/api/projects/{pid}")
def project_update(pid: int, body: dict = Body(...)):
    for k in ("name", "work_hours", "hourly_rate", "markup_pct"):
        if k in body:
            db.run(f"UPDATE projects SET {k}=? WHERE id=?", (body[k], pid))
    return project_view(db.one("SELECT * FROM projects WHERE id=?", (pid,)))


@app.delete("/api/projects/{pid}")
def project_delete(pid: int):
    db.run("DELETE FROM projects WHERE id=?", (pid,))
    return {"ok": True}


# ------------------------------------------------------------------------------------------------ Auswertung / Nachkaufen
@app.get("/api/stats")
def stats(range: str = "30"):
    since = 0 if range == "all" else db.now() - (365 if range == "365" else 30) * 86400
    prints = [print_view(p, True) for p in db.q("SELECT * FROM prints WHERE started_at>=? AND status!='running' ORDER BY started_at", (since,))]
    by_month, by_mat, by_printer = {}, {}, {}
    scrap_g = waste_g = 0.0
    for p in prints:
        m = datetime.fromtimestamp(p["started_at"]).strftime("%Y-%m")
        by_month[m] = by_month.get(m, 0) + p["cost_total"]
        by_printer[p["printer"] or "?"] = by_printer.get(p["printer"] or "?", 0) + p["cost_total"]
        for u in p["usage"]:
            by_mat[u["material"] or "?"] = by_mat.get(u["material"] or "?", 0) + u["grams"]
            waste_g += u["waste_g"] or 0
            if p["scrap"]:
                scrap_g += u["grams"]
    top = sorted(prints, key=lambda p: -p["cost_total"])[:5]
    return {"prints": len(prints), "grams": round(sum(p["grams"] for p in prints), 1),
            "cost": round(sum(p["cost_total"] for p in prints), 2), "scrap_g": round(scrap_g, 1),
            "waste_g": round(waste_g, 1), "failed": sum(1 for p in prints if p["status"] in ("failed", "cancelled")),
            "by_month": by_month, "by_material": {k: round(v, 1) for k, v in by_mat.items()},
            "by_printer": {k: round(v, 2) for k, v in by_printer.items()},
            "top": [{"name": p["name"], "cost": p["cost_total"], "grams": p["grams"]} for p in top],
            "stock_value": round(sum((s["price"] or 0) / s["net_g"] * s["remaining_g"] for s in db.q("SELECT * FROM spools WHERE archived=0") if s["net_g"]), 2)}


@app.get("/api/shopping")
def shopping():
    """Nachkaufen: unter Mindestbestand oder nach dem Verbrauch bald leer (Verbrauch der letzten 60 Tage)."""
    st = db.get_settings()
    cut = db.now() - 60 * 86400
    use = {}
    for r in db.q("SELECT s.brand,s.material,s.color_name,s.color_hex,SUM(-h.delta_g) AS g FROM history h JOIN spools s ON s.id=h.spool_id "
                  "WHERE h.kind='print' AND h.ts>=? GROUP BY s.brand,s.material,s.color_name,s.color_hex", (cut,)):
        use[(r["brand"], r["material"], r["color_name"], r["color_hex"])] = (r["g"] or 0) / 60.0
    groups = {}
    for s in db.q("SELECT * FROM spools WHERE archived=0"):
        k = (s["brand"], s["material"], s["color_name"], s["color_hex"])
        g = groups.setdefault(k, {"brand": k[0], "material": k[1], "color_name": k[2], "color_hex": k[3], "remaining_g": 0.0,
                                  "spools": 0, "last_price": None})
        g["remaining_g"] += s["remaining_g"]
        g["spools"] += 1
        if s["price"]:
            g["last_price"] = s["price"]
    out = []
    for k, g in groups.items():
        daily = use.get(k, 0)
        g["days_left"] = round(g["remaining_g"] / daily) if daily > 0 else None
        low = g["remaining_g"] < st["low_stock_g"]
        soon = g["days_left"] is not None and g["days_left"] < 21
        if low or soon:
            g["reason"] = "Unter Mindestbestand" if low else f"Reicht noch ca. {g['days_left']} Tage"
            g["remaining_g"] = round(g["remaining_g"])
            out.append(g)
    return sorted(out, key=lambda x: x["remaining_g"])


@app.get("/api/settings")
def settings_get():
    return db.get_settings()


@app.put("/api/settings")
def settings_put(body: dict = Body(...)):
    if "night" in body:
        body["night"] = night.clean(body["night"])
    return db.set_settings(body)


@app.get("/api/night")
def night_get():
    return {"config": night.config(), "dimmed": night.dimmed(), "error": night.error}


@app.post("/api/night/wake")
def night_wake():
    night.wake()
    return {"ok": True}


@app.post("/api/night/test")
def night_test(body: dict = Body(...)):
    night.test(body.get("percent"))
    return {"ok": True, "error": night.error}


@app.get("/api/backup")
def backup():
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    db.backup_to(path)
    return FileResponse(path, filename=f"filament-station-{datetime.now():%Y%m%d}.db", background=None)


import mimetypes
mimetypes.add_type("application/wasm", ".wasm")
app.mount("/static", StaticFiles(directory=STATIC), name="static")

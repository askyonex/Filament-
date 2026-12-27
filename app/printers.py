"""Drucker-Anbindung (Bambu Lab, lokal per MQTT) und Druckerkennung.

Die Station liest die Drucker nur aus. Am Drucker schaltet sie ausschließlich das Innenlicht (auf Klick).
Benötigt wird der Zugangscode (Drucker > Einstellungen > WLAN). LAN-Modus ist nicht nötig.
"""
import copy
import json
import re
import socket
import ssl
import threading
import time

import paho.mqtt.client as mqtt

from . import db, printer_files
from .catalog import base_material


def norm_hex(c):
    """Bambu liefert RRGGBBAA, wir wollen #RRGGBB."""
    c = (c or "").lstrip("#")
    return ("#" + c[:6].upper()) if len(c) >= 6 else ""


def color_dist(a, b):
    try:
        a, b = a.lstrip("#"), b.lstrip("#")
        return sum((int(a[i:i + 2], 16) - int(b[i:i + 2], 16)) ** 2 for i in (0, 2, 4)) ** 0.5
    except Exception:
        return 999


def _merge(dst, src):
    for k, v in src.items():
        if isinstance(v, dict) and isinstance(dst.get(k), dict):
            _merge(dst[k], v)
        else:
            dst[k] = v


# ----------------------------------------------------------------------------------------------------------------
# Verbindung zu einem echten Drucker
# ----------------------------------------------------------------------------------------------------------------
class PrinterConn:
    def __init__(self, row, manager):
        self.row, self.mgr = row, manager
        self.pid = row["id"]
        self.state = {}
        self.connected = False
        self.last_msg = 0.0
        self.error = ""
        self._lock = threading.Lock()
        self._client = None

    def start(self):
        c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"filament-station-{self.pid}")
        c.username_pw_set("bblp", self.row["access_code"])
        c.tls_set(cert_reqs=ssl.CERT_NONE)
        c.tls_insecure_set(True)  # Drucker nutzen selbstsignierte Zertifikate
        c.on_connect = self._on_connect
        c.on_disconnect = self._on_disconnect
        c.on_message = self._on_message
        c.reconnect_delay_set(2, 30)
        self._client = c
        try:
            c.connect_async(self.row["ip"], 8883, keepalive=30)
            c.loop_start()
        except Exception as e:
            self.error = str(e)

    def stop(self):
        try:
            if self._client:
                self._client.loop_stop()
                self._client.disconnect()
        except Exception:
            pass

    def _topic(self, kind):
        return f"device/{self.row['serial']}/{kind}"

    def _on_connect(self, c, u, flags, rc, props=None):
        ok = (getattr(rc, "value", rc) == 0)
        self.connected = ok
        self.error = "" if ok else f"MQTT-Fehler {rc} (Zugangscode prüfen)"
        if ok:
            c.subscribe(self._topic("report"))
            c.publish(self._topic("request"), json.dumps({"pushing": {"sequence_id": "0", "command": "pushall"}}))

    def _on_disconnect(self, c, u, flags, rc, props=None):
        self.connected = False

    def _on_message(self, c, u, msg):
        try:
            data = json.loads(msg.payload)
        except Exception:
            return
        p = data.get("print")
        if not p:
            return
        with self._lock:
            _merge(self.state, p)
            snap = copy.deepcopy(self.state)
        self.last_msg = time.time()
        self.mgr.on_update(self.pid, snap)

    def snapshot(self):
        with self._lock:
            return copy.deepcopy(self.state)

    def set_light(self, on):
        if not self._client:
            return
        for node in ("chamber_light",):
            self._client.publish(self._topic("request"), json.dumps({"system": {
                "sequence_id": "0", "command": "ledctrl", "led_node": node, "led_mode": "on" if on else "off",
                "led_on_time": 500, "led_off_time": 500, "loop_times": 0, "interval_time": 0}}))


# ----------------------------------------------------------------------------------------------------------------
# Demo-Drucker (zum Ausprobieren ohne echten Drucker)
# ----------------------------------------------------------------------------------------------------------------
class SimPrinter:
    def __init__(self, row, manager):
        self.row, self.mgr = row, manager
        self.pid = row["id"]
        self.connected = True
        self.error = ""
        self.last_msg = time.time()
        self.light = False
        self.state = {
            "gcode_state": "IDLE", "mc_percent": 0, "mc_remaining_time": 0, "subtask_name": "",
            "nozzle_temper": 24.0, "bed_temper": 23.0, "layer_num": 0, "total_layer_num": 0,
            "lights_report": [{"node": "chamber_light", "mode": "off"}], "tray_now": "255",
            "ams": {"tray_now": "255", "ams": [{"id": "0", "humidity": "3", "tray": [
                {"id": "0", "tray_type": "PLA", "tray_color": "F72323FF", "remain": -1, "tag_uid": "0000000000000000"},
                {"id": "1", "tray_type": "PLA", "tray_sub_brands": "PLA Matte", "tray_color": "FFFFFFFF", "remain": 96,
                 "tag_uid": "84ED161300000100"},
                {"id": "2", "tray_type": "PETG", "tray_color": "0EE2A0FF", "remain": -1, "tag_uid": "0000000000000000"},
                {"id": "3", "tray_type": "PLA", "tray_color": "F98C36FF", "remain": -1, "tag_uid": "0000000000000000"}]}]},
        }
        self._job = None

    def start(self):
        self.mgr.on_update(self.pid, self.snapshot())

    def stop(self):
        self._job = None

    def snapshot(self):
        return copy.deepcopy(self.state)

    def set_light(self, on):
        self.state["lights_report"] = [{"node": "chamber_light", "mode": "on" if on else "off"}]

    def start_demo_print(self, name="Demo-Halterung", seconds=8, usage=None):
        """Startet einen kurzen Demo-Druck: nach `seconds` Sekunden FINISH. usage = [(tray_id, gramm), ...]."""
        usage = usage or [("1", 24.5), ("0", 8.0)]
        self._job = usage
        self.state["gcode_state"] = "RUNNING"
        self.state["subtask_name"] = name
        self.state["total_layer_num"] = 120

        def go():
            steps = 10
            for i in range(steps):
                if self._job is None:
                    return
                tray = usage[min(i * len(usage) // steps, len(usage) - 1)][0]
                self.state.update(mc_percent=int((i + 1) * 100 / steps), layer_num=int((i + 1) * 12),
                                  mc_remaining_time=max(0, (steps - i - 1)), nozzle_temper=220.0, bed_temper=60.0)
                self.state["ams"]["tray_now"] = tray
                self.state["tray_now"] = tray
                self.mgr.on_update(self.pid, self.snapshot())
                time.sleep(seconds / steps)
            self.state.update(gcode_state="FINISH", mc_percent=100, mc_remaining_time=0, nozzle_temper=30.0, bed_temper=28.0)
            self.state["ams"]["tray_now"] = "255"
            self.state["tray_now"] = "255"
            self.mgr.on_update(self.pid, self.snapshot())
            self.mgr.demo_usage[self.pid] = [(t, g) for t, g in usage]
        threading.Thread(target=go, daemon=True).start()


# ----------------------------------------------------------------------------------------------------------------
# Dateien vom Drucker (FTPS): Verbrauch je Filament aus der Druckdatei
# ----------------------------------------------------------------------------------------------------------------
def fetch_camera_frames(row, stop):
    """JPEG-Einzelbilder der P1/A1-Kamera (TLS-Port 6000). Generator, bricht bei stop() ab."""
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    sock = socket.create_connection((row["ip"], 6000), timeout=10)
    s = ctx.wrap_socket(sock, server_hostname=row["ip"])
    auth = bytearray()
    auth += (0x40).to_bytes(4, "little") + (0x3000).to_bytes(4, "little") + (0).to_bytes(4, "little") * 2
    auth += b"bblp".ljust(32, b"\x00") + row["access_code"].encode().ljust(32, b"\x00")
    s.sendall(auth)
    s.settimeout(10)
    try:
        while not stop():
            hdr = b""
            while len(hdr) < 16:
                chunk = s.recv(16 - len(hdr))
                if not chunk:
                    return
                hdr += chunk
            size = int.from_bytes(hdr[:4], "little")
            if size <= 0 or size > 5_000_000:
                return
            img = b""
            while len(img) < size:
                chunk = s.recv(min(65536, size - len(img)))
                if not chunk:
                    return
                img += chunk
            if img[:2] == b"\xff\xd8":
                yield img
    finally:
        s.close()


# ----------------------------------------------------------------------------------------------------------------
# Verwaltung aller Drucker + Druckerkennung
# ----------------------------------------------------------------------------------------------------------------
RUNNING = ("RUNNING", "PAUSE", "PREPARE")


def load_usage_from_printer(print_id, tries=3):
    """Holt den Verbrauch aus der Druckdatei auf dem Drucker. Speichert Grund bzw. Quelle am Druck.

    Der Drucker schreibt/schließt die Datei teils erst kurz nach Druckende, darum mehrere Versuche.
    """
    pr = db.one("SELECT * FROM prints WHERE id=?", (print_id,))
    row = db.one("SELECT * FROM printers WHERE id=?", (pr["printer_id"],)) if pr and pr["printer_id"] else None
    if not pr or not row:
        return None
    names = [pr["name"], re.sub(r"^.*/", "", pr.get("gcode_file") or "")]
    window = (pr["started_at"], pr["ended_at"] or time.time())
    err = ""
    for i in range(tries):
        try:
            usages, src = printer_files.fetch_usage(row, names, window, pr.get("gcode_file") or "",
                                                    log=lambda m: print("[ftp]", m, flush=True))
            db.run("UPDATE prints SET usage_error='', usage_source=? WHERE id=?", (src, print_id))
            return usages
        except printer_files.FtpProblem as e:
            err = str(e)
        except Exception as e:  # unerwartet: nie still schlucken
            err = f"{type(e).__name__}: {e}"
        print(f"[ftp] Versuch {i + 1}/{tries} für Druck {print_id} fehlgeschlagen: {err}", flush=True)
        if i < tries - 1:
            time.sleep(6)
    db.run("UPDATE prints SET usage_error=? WHERE id=?", (err, print_id))
    return None


class Manager:
    def __init__(self):
        self.conns = {}
        self.demo_usage = {}
        self.active = {}      # printer_id -> print_id
        self.seen = {}        # printer_id -> [tray_now …]
        self.last_gs = {}
        self.lock = threading.RLock()
        self.rfid_sync_ts = {}

    # -- Verbindungen ------------------------------------------------------------------------------------------
    def load_all(self):
        for row in db.q("SELECT * FROM printers"):
            self.connect(row)

    def connect(self, row):
        self.disconnect(row["id"])
        conn = SimPrinter(row, self) if row.get("demo") else PrinterConn(row, self)
        self.conns[row["id"]] = conn
        conn.start()

    def disconnect(self, pid):
        c = self.conns.pop(pid, None)
        if c:
            c.stop()

    # -- Zustandsänderungen ------------------------------------------------------------------------------------
    def on_update(self, pid, st):
        try:
            self._sync_rfid(pid, st)
            self._track_print(pid, st)
        except Exception as e:  # Anbindung darf nie am Parser sterben
            print("Fehler bei Zustandsverarbeitung:", repr(e))

    def trays(self, st):
        """Alle Fächer als flache Liste: {ams, slot, type, sub, color, remain, uid}. ams=254/255 = externe Spule."""
        out = []
        for u in (st.get("ams", {}) or {}).get("ams", []) or []:
            ams = int(u.get("id", 0))
            for t in u.get("tray", []) or []:
                out.append({"ams": ams, "slot": int(t.get("id", 0)), "type": t.get("tray_type", ""),
                            "sub": t.get("tray_sub_brands", ""), "color": norm_hex(t.get("tray_color", "")),
                            "remain": t.get("remain", -1), "uid": (t.get("tag_uid") or "").strip("0") and t.get("tag_uid", "")})
        vt = st.get("vt_tray")
        if vt:
            out.append({"ams": 255, "slot": 0, "type": vt.get("tray_type", ""), "sub": vt.get("tray_sub_brands", ""),
                        "color": norm_hex(vt.get("tray_color", "")), "remain": vt.get("remain", -1), "uid": ""})
        return out

    def _sync_rfid(self, pid, st):
        """Bambu-Spulen mit Chip: automatisch anlegen, zuordnen und (solange nie gewogen) die Restmenge übernehmen."""
        if time.time() - self.rfid_sync_ts.get(pid, 0) < 5:
            return
        self.rfid_sync_ts[pid] = time.time()
        for t in self.trays(st):
            if not t["uid"]:
                continue
            sp = db.one("SELECT * FROM spools WHERE uid=? AND archived=0", (t["uid"],))
            if not sp:
                mat = t["sub"] or t["type"] or "PLA"
                tare = 250
                net = 1000
                rem = net * t["remain"] / 100 if isinstance(t["remain"], (int, float)) and t["remain"] >= 0 else net
                sid = db.run("""INSERT INTO spools(brand,material,color_name,color_hex,net_g,tare_g,remaining_g,uid,sealed,
                                opened_at,notes,created_at) VALUES('Bambu Lab',?,?,?,?,?,?,?,0,?,?,?)""",
                             (mat, "", t["color"] or "#888888", net, tare, rem, t["uid"], db.now(),
                              "Automatisch aus RFID angelegt", db.now()))
                sp = db.one("SELECT * FROM spools WHERE id=?", (sid,))
            elif isinstance(t["remain"], (int, float)) and t["remain"] >= 0 and not self.active.get(pid):
                # Der Prozentwert des Chips dient nur als Startwert. Sobald gewogen, gebucht oder von Hand
                # geändert wurde, führt die Station den Bestand selbst, sonst würde der Chip die Buchungen überschreiben.
                own = db.one("SELECT 1 AS x FROM history WHERE spool_id=? AND kind IN ('weigh','print','manual') LIMIT 1", (sp["id"],))
                rem = sp["net_g"] * t["remain"] / 100
                if not own and abs(rem - sp["remaining_g"]) >= 1:
                    db.run("UPDATE spools SET remaining_g=? WHERE id=?", (rem, sp["id"]))
            db.run("INSERT INTO slots(printer_id,ams,slot,spool_id) VALUES(?,?,?,?) "
                   "ON CONFLICT(printer_id,ams,slot) DO UPDATE SET spool_id=excluded.spool_id",
                   (pid, t["ams"], t["slot"], sp["id"]))

    # -- Druckerkennung ------------------------------------------------------------------------------------------
    def _track_print(self, pid, st):
        gs = st.get("gcode_state")
        if not gs:
            return
        pr_id = self.active.get(pid)
        if gs in RUNNING and pr_id is None:
            snap = self.trays(st)
            pr_id = db.run("INSERT INTO prints(printer_id,name,started_at,status,tray_snapshot,gcode_file) VALUES(?,?,?,?,?,?)",
                           (pid, st.get("subtask_name") or st.get("gcode_file") or "Druck", db.now(), "running",
                            json.dumps(snap), st.get("gcode_file") or ""))
            self.active[pid] = pr_id
            self.seen[pid] = []
        if pr_id is not None:
            tn = str(st.get("ams", {}).get("tray_now", st.get("tray_now", "255")))
            if tn.isdigit() and int(tn) < 254:
                lst = self.seen.setdefault(pid, [])
                if not lst or lst[-1] != tn:
                    lst.append(tn)
            db.run("UPDATE prints SET progress=? WHERE id=?", (float(st.get("mc_percent") or 0), pr_id))
        if pr_id is not None and gs not in RUNNING and self.last_gs.get(pid) in RUNNING:
            status = "finished" if gs == "FINISH" else ("failed" if gs == "FAILED" else "cancelled")
            db.run("UPDATE prints SET ended_at=?, status=?, trays_seen=? WHERE id=?",
                   (db.now(), status, json.dumps(self.seen.get(pid, [])), pr_id))
            del self.active[pid]
            threading.Thread(target=self.finalize_print, args=(pid, pr_id, st), daemon=True).start()
        self.last_gs[pid] = gs

    def finalize_print(self, pid, print_id, st):
        """Ermittelt den Verbrauch und bucht ihn, wenn die Zuordnung eindeutig ist."""
        pr = db.one("SELECT * FROM prints WHERE id=?", (print_id,))
        row = db.one("SELECT * FROM printers WHERE id=?", (pid,))
        snapshot = json.loads(pr["tray_snapshot"] or "[]")
        seen = json.loads(pr["trays_seen"] or "[]")
        usages = None
        if row and row.get("demo"):
            time.sleep(0.2)
            demo = self.demo_usage.pop(pid, None)
            if demo:
                usages = []
                for i, (tray, g) in enumerate(demo):
                    t = next((x for x in snapshot if x["slot"] == int(tray) and x["ams"] == 0), None)
                    usages.append({"idx": i + 1, "type": (t or {}).get("type", ""), "color": (t or {}).get("color", ""),
                                   "grams": g, "_tray": t})
        elif row:
            usages = load_usage_from_printer(print_id)
        # Bei Abbruch: nach Fortschritt hochrechnen (Schätzung)
        if usages and pr["status"] != "finished":
            f = max(0.0, min(1.0, (pr["progress"] or 0) / 100))
            for u in usages:
                u["grams"] = round(u["grams"] * f, 1)
        if not usages:
            return  # Verbrauch unbekannt: Druck erscheint im Verlauf, Grund steht in prints.usage_error
        self._assign_usages(pid, print_id, usages, snapshot, seen)
        if db.get_settings().get("auto_book"):
            book_print(print_id, only_resolved=True)

    def refetch_usage(self, print_id):
        """Manuell: Verbrauch erneut vom Drucker laden. Gibt (ok, Meldung) zurück."""
        pr = db.one("SELECT * FROM prints WHERE id=?", (print_id,))
        if not pr:
            return False, "Druck nicht gefunden"
        if db.one("SELECT 1 AS x FROM usage WHERE print_id=? AND booked=1", (print_id,)):
            return False, "Dieser Druck ist schon gebucht. Erst die Buchung zurücknehmen."
        usages = load_usage_from_printer(print_id, tries=1)
        pr = db.one("SELECT * FROM prints WHERE id=?", (print_id,))
        if not usages:
            return False, pr["usage_error"] or "Unbekannter Fehler"
        if pr["status"] != "finished":
            f = max(0.0, min(1.0, (pr["progress"] or 0) / 100))
            for u in usages:
                u["grams"] = round(u["grams"] * f, 1)
        db.run("DELETE FROM usage WHERE print_id=? AND booked=0", (print_id,))
        self._assign_usages(pr["printer_id"], print_id, usages, json.loads(pr["tray_snapshot"] or "[]"),
                            json.loads(pr["trays_seen"] or "[]"))
        if db.get_settings().get("auto_book"):
            book_print(print_id, only_resolved=True)
        return True, "Verbrauch geladen"

    def _assign_usages(self, pid, print_id, usages, snapshot, seen):
        """Ordnet Verbrauch den Fächern zu: erst über Material+Farbe, sonst über die beobachtete Fachfolge."""
        used_trays = set()
        by_seen = [s for s in seen]
        for u in usages:
            cand = []
            if u.get("_tray"):
                cand = [u["_tray"]]
            else:
                for t in snapshot:
                    if base_material(t["type"]) == base_material(u["type"]) or not u["type"]:
                        d = color_dist(t["color"], u["color"]) if u["color"] else 0
                        cand.append((d, t))
                cand = [t for d, t in sorted(cand, key=lambda x: x[0]) if d < 60]
                cand = [c for c in cand if (c["ams"], c["slot"]) not in used_trays]
                if len(cand) > 1 and len(by_seen) == len(usages):
                    # mehrdeutig: Reihenfolge der benutzten Fächer heranziehen
                    want = int(by_seen[usages.index(u)])
                    cand = [c for c in cand if c["slot"] == want] or cand
            tray = cand[0] if len(cand) >= 1 and (len(cand) == 1 or u.get("_tray")) else None
            sid = None
            if tray:
                used_trays.add((tray["ams"], tray["slot"]))
                s = db.one("SELECT spool_id FROM slots WHERE printer_id=? AND ams=? AND slot=?", (pid, tray["ams"], tray["slot"]))
                sid = s["spool_id"] if s else None
            db.run("INSERT INTO usage(print_id,idx,material,color_hex,grams,spool_id) VALUES(?,?,?,?,?,?)",
                   (print_id, u["idx"], u["type"], u["color"], u["grams"], sid))

    # -- Zugriff für die API -------------------------------------------------------------------------------------
    def status(self, pid):
        c = self.conns.get(pid)
        if not c:
            return {"connected": False, "error": "nicht verbunden"}
        st = c.snapshot()
        return {"connected": bool(c.connected and (time.time() - c.last_msg < 90 or isinstance(c, SimPrinter))),
                "error": c.error, "state": st, "trays": self.trays(st),
                "light": any(l.get("mode") == "on" for l in st.get("lights_report", []) or [] if l.get("node") == "chamber_light"),
                "running_print_id": self.active.get(pid)}


manager = Manager()


# ----------------------------------------------------------------------------------------------------------------
# Buchen (gehört zur Druckerkennung, wird aber auch von der Oberfläche genutzt)
# ----------------------------------------------------------------------------------------------------------------
def book_print(print_id, only_resolved=False):
    """Zieht den Verbrauch der Spulen ab. Gibt Anzahl gebuchter Positionen zurück."""
    n = 0
    for u in db.q("SELECT * FROM usage WHERE print_id=? AND booked=0", (print_id,)):
        if not u["spool_id"]:
            continue
        sp = db.one("SELECT * FROM spools WHERE id=?", (u["spool_id"],))
        if not sp:
            continue
        total = u["grams"] + (u["waste_g"] or 0)
        new_rem = max(0.0, sp["remaining_g"] - total)
        cost = (sp["price"] / sp["net_g"] * total) if sp["price"] and sp["net_g"] else 0.0
        db.many([
            ("UPDATE spools SET remaining_g=? WHERE id=?", (new_rem, sp["id"])),
            ("UPDATE usage SET booked=1, cost=? WHERE id=?", (cost, u["id"])),
            ("INSERT INTO history(spool_id,ts,kind,delta_g,remaining_g,note,print_id) VALUES(?,?,?,?,?,?,?)",
             (sp["id"], db.now(), "print", -total, new_rem, "", print_id)),
        ])
        n += 1
    return n


def unbook_print(print_id):
    for u in db.q("SELECT * FROM usage WHERE print_id=? AND booked=1", (print_id,)):
        sp = db.one("SELECT * FROM spools WHERE id=?", (u["spool_id"],)) if u["spool_id"] else None
        total = u["grams"] + (u["waste_g"] or 0)
        stmts = [("UPDATE usage SET booked=0, cost=0 WHERE id=?", (u["id"],)),
                 ("DELETE FROM history WHERE print_id=? AND spool_id IS ?", (print_id, u["spool_id"]))]
        if sp:
            stmts.append(("UPDATE spools SET remaining_g=MIN(net_g, remaining_g+?) WHERE id=?", (total, sp["id"])))
        db.many(stmts)

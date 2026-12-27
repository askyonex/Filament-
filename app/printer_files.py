"""Dateizugriff auf den Drucker (FTPS, Port 990): Verbrauch je Filament aus der Druckdatei (.3mf) lesen.

Der Drucker nutzt implizites FTPS. Der Datenkanal verlangt dieselbe TLS-Sitzung wie der Steuerkanal
(Sitzungswiederverwendung), sonst bricht die Übertragung mit „EOF on data connection“ ab.
Alle Fehler werden als lesbarer Text zurückgegeben, damit die Oberfläche den echten Grund zeigen kann.
"""
import calendar
import ftplib
import io
import re
import socket
import ssl
import time
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime

FOLDERS = ("/", "/cache", "/model", "/sdcard")
MAX_3MF = 60 * 1024 * 1024


class FtpProblem(Exception):
    """Fehler mit Klartext für die Oberfläche."""


class ImplicitFTPS(ftplib.FTP_TLS):
    """Implizites FTPS: TLS beginnt sofort beim Verbinden, Datenkanal übernimmt die TLS-Sitzung."""

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self._sock = None

    @property
    def sock(self):
        return self._sock

    @sock.setter
    def sock(self, value):
        if value is not None and not isinstance(value, ssl.SSLSocket):
            value = self.context.wrap_socket(value)
        self._sock = value

    def ntransfercmd(self, cmd, rest=None):
        conn, size = ftplib.FTP.ntransfercmd(self, cmd, rest)
        if self._prot_p:
            conn = self.context.wrap_socket(conn, server_hostname=self.host, session=self.sock.session)
        return conn, size


def _norm(s):
    s = re.sub(r"\.(gcode\.)?3mf$", "", s or "", flags=re.I)
    return re.sub(r"[^a-z0-9]+", "", s.lower())


def connect(row, tls=True, port=990, timeout=20, log=None):
    log = log or (lambda m: None)
    if tls:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        ftp = ImplicitFTPS(context=ctx)
    else:  # nur für Tests ohne Drucker
        ftp = ftplib.FTP()
    log(f"Verbinde mit {row['ip']}:{port} …")
    try:
        ftp.connect(row["ip"], port, timeout=timeout)
    except (OSError, ssl.SSLError, EOFError) as e:
        raise FtpProblem(f"Datei-Server des Druckers nicht erreichbar (Port {port}): {e}. "
                         "Ist der Drucker an, im selben Netz, und ist der Entwicklermodus bzw. LAN-Modus aktiv?")
    log("Verbunden. Melde an …")
    try:
        ftp.login("bblp", row["access_code"])
        if tls:
            ftp.prot_p()
    except ftplib.error_perm as e:
        raise FtpProblem(f"Anmeldung am Datei-Server abgelehnt ({e}). Zugangscode prüfen.")
    except (OSError, ssl.SSLError, EOFError, ftplib.Error) as e:
        raise FtpProblem(f"Anmeldung am Datei-Server fehlgeschlagen: {e}")
    log("Angemeldet.")
    return ftp


def _mtimes(ftp, name):
    """Änderungszeit als (utc, lokal), da unklar ist, in welcher Zeitzone der Drucker meldet."""
    try:
        ts = ftp.sendcmd("MDTM " + name).split()[1][:14]
        d = datetime.strptime(ts, "%Y%m%d%H%M%S")
        return calendar.timegm(d.timetuple()), time.mktime(d.timetuple())
    except Exception:
        return None


def list_3mf(ftp, log=None):
    """Alle .3mf-Dateien in den üblichen Ordnern: [{folder, name, path, size, utc, local}]."""
    log = log or (lambda m: None)
    out, seen_dirs = [], []
    for folder in FOLDERS:
        try:
            ftp.cwd(folder)
            names = ftp.nlst()
        except ftplib.error_perm as e:
            log(f"  {folder}: nicht lesbar ({e})")
            continue
        except (OSError, ssl.SSLError, EOFError, ftplib.Error) as e:
            raise FtpProblem(f"Dateiliste von {folder} nicht lesbar: {e}. "
                             "Das passiert, wenn der Datenkanal abbricht (TLS-Sitzung).")
        names = [n.rsplit("/", 1)[-1] for n in names]
        files = [n for n in names if n.lower().endswith(".3mf")]
        seen_dirs.append(f"{folder} ({len(files)})")
        log(f"  {folder}: {len(names)} Einträge, {len(files)} .3mf")
        for n in files:
            t = _mtimes(ftp, n)
            size = None
            try:
                size = ftp.size(n)
            except Exception:
                pass
            out.append({"folder": folder, "name": n, "path": (folder.rstrip("/") + "/" + n), "size": size,
                        "utc": t[0] if t else None, "local": t[1] if t else None})
    return out, seen_dirs


def choose(files, names, window):
    """Wählt die Druckdatei: erst über den Namen, sonst über die Zeit (nur im Zeitfenster des Drucks)."""
    keys = [k for k in (_norm(n) for n in names if n) if len(k) >= 3]
    hits = [f for f in files if any(k == _norm(f["name"]) for k in keys)] or \
           [f for f in files if any(k in _norm(f["name"]) or _norm(f["name"]) in k for k in keys if len(_norm(f["name"])) >= 3)]
    newest = lambda f: max(f["utc"] or 0, f["local"] or 0)
    if hits:
        return sorted(hits, key=newest)[-1], "Name"
    if window:
        lo, hi = window[0] - 900, window[1] + 900
        timed = [f for f in files if any(t and lo <= t <= hi for t in (f["utc"], f["local"]))]
        if timed:
            return sorted(timed, key=newest)[-1], "Zeitstempel"
    return None, ""


def download(ftp, path, log=None):
    log = log or (lambda m: None)
    buf = io.BytesIO()

    def cb(chunk):
        buf.write(chunk)
        if buf.tell() > MAX_3MF:
            raise FtpProblem("Datei ist unerwartet groß")
    try:
        ftp.retrbinary("RETR " + path, cb)
    except FtpProblem:
        raise
    except (OSError, ssl.SSLError, EOFError, ftplib.Error) as e:
        # Manche Drucker schließen den Datenkanal unsauber. Ist die Datei vollständig, reicht das.
        if buf.tell() == 0:
            raise FtpProblem(f"Download von {path} fehlgeschlagen: {e}")
        log(f"  Hinweis beim Beenden des Downloads ({e}), prüfe Datei …")
    data = buf.getvalue()
    if not zipfile.is_zipfile(io.BytesIO(data)):
        raise FtpProblem(f"{path} ist keine gültige .3mf-Datei oder wurde nur teilweise übertragen ({len(data)} Bytes)")
    log(f"  {len(data)} Bytes geladen")
    return data


def _hex(c):
    c = (c or "").lstrip("#")
    return ("#" + c[:6].upper()) if len(c) >= 6 else ""


def parse_slice_info(raw_3mf, plate=None):
    """Liest Metadata/slice_info.config. Gibt [{idx,type,color,grams}] zurück. Wirft FtpProblem bei Unklarheit."""
    try:
        z = zipfile.ZipFile(io.BytesIO(raw_3mf))
    except zipfile.BadZipFile:
        raise FtpProblem("Datei ist beschädigt")
    name = next((n for n in z.namelist() if n.endswith("slice_info.config")), None)
    if not name:
        raise FtpProblem("Die Datei enthält keine Slicer-Angaben (slice_info.config). Wurde sie aus Bambu Studio gesendet?")
    root = ET.fromstring(z.read(name))
    plates = list(root.iter("plate"))
    chosen = None
    if len(plates) > 1:
        def pidx(p):
            for m in p.iter("metadata"):
                if m.get("key") == "index":
                    return m.get("value")
        with_f = [p for p in plates if any(float(f.get("used_g", "0") or 0) > 0 for f in p.iter("filament"))]
        if plate:
            chosen = next((p for p in plates if pidx(p) == str(plate)), None)
        elif len(with_f) == 1:
            chosen = with_f[0]
        if chosen is None:
            raise FtpProblem(f"Die Datei enthält {len(plates)} Platten, die gedruckte ist unklar. Verbrauch bitte von Hand eintragen.")
        filaments = list(chosen.iter("filament"))
    else:
        filaments = list(root.iter("filament"))
    out = []
    for f in filaments:
        try:
            g = float(f.get("used_g", "0") or 0)
        except ValueError:
            g = 0.0
        if g > 0:
            out.append({"idx": int(f.get("id", len(out) + 1)), "type": f.get("type", ""), "color": _hex(f.get("color")), "grams": g})
    if not out:
        raise FtpProblem("In der Datei steht kein Filamentverbrauch (nicht geslict oder Verbrauch 0).")
    return out


def plate_from(gcode_file):
    m = re.search(r"plate_(\d+)", gcode_file or "")
    return int(m.group(1)) if m else None


def fetch_usage(row, names, window=None, gcode_file="", tls=True, port=990, log=None):
    """Hauptfunktion. Gibt (usages, quelle) zurück oder wirft FtpProblem mit Klartext."""
    log = log or (lambda m: None)
    ftp = connect(row, tls=tls, port=port, log=log)
    try:
        files, dirs = list_3mf(ftp, log)
        if not files:
            raise FtpProblem(f"Keine .3mf-Datei auf dem Drucker gefunden (geprüft: {', '.join(dirs) or 'kein Ordner lesbar'}).")
        f, how = choose(files, names, window)
        if not f:
            shown = ", ".join(x["name"] for x in files[:6])
            raise FtpProblem(f"Keine Druckdatei zu „{names[0] if names else '?'}“ gefunden. Vorhanden: {shown}{' …' if len(files) > 6 else ''}")
        log(f"Gewählt: {f['path']} (über {how})")
        usages = parse_slice_info(download(ftp, f["path"], log), plate_from(gcode_file))
        return usages, f"{f['path']} (über {how})"
    finally:
        try:
            ftp.quit()
        except Exception:
            try:
                ftp.close()
            except Exception:
                pass

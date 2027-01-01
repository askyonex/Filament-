"""Nachtmodus: dimmt die Hintergrundbeleuchtung des Displays nach Wochentag und Uhrzeit."""
import glob
import os
import re
import threading
import time
from datetime import datetime

from . import db

BACKLIGHT = os.environ.get("FS_BACKLIGHT", "/sys/class/backlight")
WAKE_S = 60
TEST_S = 5

_wake_until = 0.0
_test = (0.0, 100)  # (bis, Prozent)
_dimmed_by_us = False
error = ""


def _time(v, default):
    m = re.fullmatch(r"\s*(\d{1,2})(?::(\d{2}))?\s*", str(v))
    if not m or int(m[1]) > 23 or int(m[2] or 0) > 59:
        return default
    return f"{int(m[1]):02d}:{int(m[2] or 0):02d}"


def _percent(v, default=10):
    try:
        return min(100, max(1, int(float(v))))
    except (TypeError, ValueError):
        return default


def clean(cfg):
    """Eingaben prüfen und vervollständigen. days[0] = Montag."""
    cfg = cfg if isinstance(cfg, dict) else {}
    days = cfg.get("days") if isinstance(cfg.get("days"), list) else []
    out = []
    for i in range(7):
        d = days[i] if i < len(days) and isinstance(days[i], dict) else {}
        out.append({"on": bool(d.get("on", True)), "from": _time(d.get("from"), "22:00"), "to": _time(d.get("to"), "07:00")})
    return {"on": bool(cfg.get("on", False)), "percent": _percent(cfg.get("percent", 10)),
            "print_bright": bool(cfg.get("print_bright", False)), "days": out}


def config():
    return clean(db.get_settings().get("night"))


def is_night(cfg, now):
    """Eine Zeit über Mitternacht gehört zu dem Tag, an dem sie beginnt."""
    if not cfg["on"]:
        return False
    t = now.strftime("%H:%M")
    today, before = cfg["days"][now.weekday()], cfg["days"][(now.weekday() - 1) % 7]
    if today["on"]:
        a, b = today["from"], today["to"]
        if (a <= t < b) if a < b else (a > b and t >= a):
            return True
    return before["on"] and before["from"] > before["to"] and t < before["to"]


def dimmed():
    return time.time() >= _wake_until and is_night(config(), datetime.now())


def wake():
    global _wake_until
    _wake_until = time.time() + WAKE_S
    apply()


def test(percent):
    global _test
    _test = (time.time() + TEST_S, _percent(percent))
    apply()


def apply():
    """Setzt die Helligkeit. Ohne Nachtmodus bleibt das Display unangetastet."""
    global _dimmed_by_us, error
    if time.time() < _test[0]:
        pct = _test[1]
    elif dimmed():
        pct = config()["percent"]
    else:
        pct = 100
    if pct == 100 and not _dimmed_by_us:
        return
    paths = glob.glob(os.path.join(BACKLIGHT, "*"))
    if not paths:
        error = "Keine regelbare Beleuchtung gefunden"
        return
    try:
        for p in paths:
            with open(os.path.join(p, "max_brightness")) as f:
                top = int(f.read())
            with open(os.path.join(p, "brightness"), "w") as f:
                f.write(str(max(1, round(top * pct / 100))))
        error = ""
        _dimmed_by_us = pct != 100
    except (OSError, ValueError) as e:
        error = f"Helligkeit lässt sich nicht regeln ({e})"


def _loop():
    while True:
        try:
            apply()
        except Exception as e:
            print("Nachtmodus:", e)
        time.sleep(1)


def start():
    global _dimmed_by_us
    _dimmed_by_us = True  # nach einem Neustart einmal den richtigen Wert setzen
    threading.Thread(target=_loop, daemon=True).start()

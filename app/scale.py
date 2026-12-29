"""Waagen-Drehscheibe: nimmt Gewichte von der Brücke (Mac/Windows/Pi) entgegen und gibt sie an die Weboberfläche weiter.

Das Gewicht kann aus zwei Quellen kommen, beide nutzen dieselbe Schnittstelle:
  * Brücke: scale_bridge.py auf dem Rechner mit der Waage schickt per HTTP an /api/scale
  * lokal:  Waage steckt direkt am Pi (SCALE_LOCAL=1), der Server liest sie selbst
"""
import threading
import time

STALE_S = 6.0  # so lange darf die Quelle schweigen, bevor „Brücke offline“ gilt


class ScaleHub:
    def __init__(self):
        self._lock = threading.Lock()
        self.version = 0
        self._s = {"weight_g": None, "stable": False, "device": "off", "source": "", "ts": 0.0}

    def update(self, weight_g, stable, device, source, note=""):
        with self._lock:
            new = {"weight_g": None if weight_g is None else round(float(weight_g), 1), "stable": bool(stable),
                   "device": device, "source": source, "note": note, "ts": time.time()}
            changed = any(new[k] != self._s[k] for k in ("weight_g", "stable", "device", "source", "note"))
            self._s = new
            if changed:
                self.version += 1

    def snapshot(self):
        with self._lock:
            s = dict(self._s)
        age = time.time() - s["ts"] if s["ts"] else None
        if s["ts"] == 0 or age > STALE_S:
            # Quelle schweigt: Anzeige „keine Verbindung“
            return {"state": "offline", "weight_g": None, "stable": False, "source": s["source"], "age_s": age}
        if s["device"] != "on":
            return {"state": "off", "weight_g": None, "stable": False, "source": s["source"], "age_s": age,
                    "note": s.get("note", "")}
        return {"state": "on", "weight_g": s["weight_g"], "stable": s["stable"], "source": s["source"], "age_s": age}


hub = ScaleHub()

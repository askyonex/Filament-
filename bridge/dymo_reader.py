"""Liest eine Dymo-USB-Waage (M5, M10, S250 …) über USB-HID.

Wird von der Brücke (Mac/Windows/Pi) und vom Server im Modus SCALE_LOCAL=1 verwendet.
"""
import time

OZ_TO_G = 28.349523125
LB_TO_G = 453.59237
HOLD_S = 10    # so lange gilt der letzte Wert, wenn die Waage kurz nichts sendet
REOPEN_S = 30  # nach so langer Stille wird die Verbindung neu aufgebaut
VENDOR_DYMO = 0x0922
PRODUCTS = (0x8003, 0x8004, 0x8009)  # M5, M10, S250 u. a.

# Status-Byte der Dymo-Waagen
ST_FAULT, ST_ZERO, ST_WEIGHING, ST_STABLE, ST_NEGATIVE, ST_OVERLOAD = 1, 2, 3, 4, 5, 6


def parse_report(data):
    """6-Byte-Bericht -> (gewicht_g, stabil, status) oder None.

    Aufbau: [report_id, status, einheit, exponent, low, high]
    Einheit 2 = Gramm, 11 = Unzen. Exponent ist vorzeichenbehaftet (0xFF = -1).
    """
    if not data or len(data) < 6:
        return None
    status, unit, exp = data[1], data[2], data[3]
    if exp > 127:
        exp -= 256
    raw = data[4] + 256 * data[5]
    value = raw * (10 ** exp)
    if unit == 11:
        grams = value * OZ_TO_G
    elif unit == 12:
        grams = value * LB_TO_G
    else:
        grams = value
    if status == ST_NEGATIVE:
        grams = -grams
    if status in (ST_FAULT, ST_OVERLOAD):
        return None
    stable = status in (ST_STABLE, ST_ZERO)
    if status == ST_ZERO:
        grams = 0.0
    return round(grams, 1), stable, status


class DymoReader:
    """Gibt mit read() (gewicht, stabil, geraet) zurück. geraet = 'on' oder 'off'.

    self.note sagt bei 'off', woran es liegt.
    """

    def __init__(self):
        self._dev = None
        self._last_try = 0.0
        self._last = None      # letzter gültiger Messwert (gewicht, stabil)
        self._last_data = 0.0  # Zeitpunkt des letzten Berichts
        self.note = ""

    def _open(self):
        import hid  # erst hier, damit der Simulationsmodus ohne hidapi läuft
        for info in hid.enumerate(VENDOR_DYMO, 0):
            if info["product_id"] in PRODUCTS:
                d = hid.device()
                d.open_path(info["path"])
                d.set_nonblocking(False)
                return d
        return None

    def read(self):
        if self._dev is None:
            if time.time() - self._last_try < 2:
                return self._held()
            self._last_try = time.time()
            try:
                self._dev = self._open()
                if self._dev is None:
                    self._last = None
                    self.note = "Keine Waage am USB gefunden"
            except Exception as e:
                self._last = None
                self.note = f"Waage lässt sich nicht öffnen ({e})"
            if self._dev is None:
                return None, False, "off"
            self._opened = time.time()
        try:
            data = self._dev.read(6, 500)
        except Exception as e:
            self.close()
            self._last = None
            self.note = f"Verbindung zur Waage abgebrochen ({e})"
            return None, False, "off"
        now = time.time()
        if data:
            self._last_data = now
            res = parse_report(data)
            self._last = (res[0], res[1]) if res else (None, False)
            self.note = ""
        elif now - max(self._last_data, self._opened) > REOPEN_S:
            self.close()
        return self._held()

    def _held(self):
        if self._last and time.time() - self._last_data <= HOLD_S:
            return self._last[0], self._last[1], "on"
        if not self.note:
            self.note = "Waage ist verbunden, sendet aber nichts"
        return None, False, "off"

    def close(self):
        try:
            if self._dev is not None:
                self._dev.close()
        except Exception:
            pass
        self._dev = None

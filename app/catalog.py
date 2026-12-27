"""Kleiner eingebauter Katalog. Alles ist frei editierbar; Eingaben außerhalb des Katalogs sind immer erlaubt.
Leergewichte (tare) sind Richtwerte und werden mit „Leere Spule wiegen“ genau."""

# Hersteller -> Material -> (Netto g, Leergewicht der Spule g)
BRANDS = {
    "Bambu Lab": {"PLA Basic": (1000, 250), "PLA Matte": (1000, 250), "PLA Silk": (1000, 250), "PLA-CF": (1000, 250),
                  "PETG HF": (1000, 250), "PETG Basic": (1000, 250), "ABS": (1000, 250), "ASA": (1000, 250),
                  "TPU 95A HF": (1000, 250), "PC": (1000, 250), "PA6-CF": (1000, 250), "Support for PLA": (500, 250)},
    "eSun": {"PLA+": (1000, 240), "PETG": (1000, 240), "ABS+": (1000, 240), "TPU": (1000, 240)},
    "Sunlu": {"PLA": (1000, 150), "PLA+": (1000, 150), "PETG": (1000, 150), "TPU": (1000, 150), "Silk PLA": (1000, 150)},
    "Polymaker": {"PolyTerra PLA": (1000, 190), "PolyLite PLA": (1000, 190), "PolyLite PETG": (1000, 190),
                  "PolyLite ASA": (1000, 190)},
    "Prusament": {"PLA": (1000, 220), "PETG": (1000, 220), "ASA": (1000, 220)},
    "Elegoo": {"PLA": (1000, 150), "PETG": (1000, 150), "Rapid PLA+": (1000, 150)},
    "Anycubic": {"PLA": (1000, 140), "PETG": (1000, 140)},
    "Creality": {"Hyper PLA": (1000, 160), "PETG": (1000, 160)},
    "Jayo": {"PLA": (1000, 150), "PETG": (1000, 150)},
    "Eigenes": {"PLA": (1000, 250), "PETG": (1000, 250), "ABS": (1000, 250), "TPU": (1000, 250)},
}

COLORS = [
    ("Weiß", "#F2F2F2"), ("Schwarz", "#1A1A1A"), ("Grau", "#8A8D91"), ("Hellgrau", "#C4C7CA"),
    ("Rot", "#D32F2F"), ("Orange", "#F57C00"), ("Gelb", "#FBC02D"), ("Hellgrün", "#8BC34A"),
    ("Grün", "#2E7D32"), ("Türkis", "#00ACC1"), ("Hellblau", "#4FC3F7"), ("Blau", "#1E5BD8"),
    ("Dunkelblau", "#17306B"), ("Lila", "#7B1FA2"), ("Pink", "#EC407A"), ("Braun", "#6D4C41"),
    ("Beige", "#D7C4A3"), ("Transparent", "#E8F1F2"), ("Gold", "#C9A227"), ("Silber", "#B0B5BA"),
]

# Wie lange offenes Filament ohne Trocknen liegen darf (Tage), danach Hinweis
OPEN_LIMIT_DAYS = {"PETG": 30, "TPU": 14, "PA": 7, "PC": 7, "ABS": 60, "ASA": 60}


def as_json():
    return {
        "brands": {b: {m: {"net_g": v[0], "tare_g": v[1]} for m, v in mats.items()} for b, mats in BRANDS.items()},
        "colors": [{"name": n, "hex": h} for n, h in COLORS],
    }


def open_limit_days(material):
    m = (material or "").upper()
    for key, days in OPEN_LIMIT_DAYS.items():
        if key in m:
            return days
    return None


def base_material(material):
    """„PLA Matte“ -> PLA, „PETG HF“ -> PETG … für den Abgleich mit dem Drucker."""
    m = (material or "").upper().replace("-", " ")
    for key in ("PETG", "PLA", "ABS", "ASA", "TPU", "PA", "PC", "PVA", "HIPS", "PET"):
        if m.startswith(key) or f" {key}" in m or key in m.split():
            return key
    return m.split(" ")[0] if m else ""

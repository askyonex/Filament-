#!/usr/bin/env python3
"""Erzeugt app/catalog_data.json.gz aus einem Checkout der Open Filament Database.

Aufruf: python3 tools/build_catalog.py <Pfad-zum-Checkout>
"""
import glob, gzip, json, os, sys, time

BRANDS = {"bambu_lab": "Bambu Lab", "sunlu": "Sunlu", "geeetech": "Geeetech", "esun_3d": "eSun"}


def load(p, default=None):
    if not os.path.exists(p):
        return default
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def first_hex(v):
    h = v.get("color_hex") or ""
    if isinstance(h, list):
        h = h[0] if h else ""
    h = h.strip().lstrip("#")
    return "#" + h[:6] if len(h) >= 6 else "#888888"


def material_name(slug, folder, fname):
    # Bambu-Namen sind schon vollständig ("Support for ABS", "PAHT-CF")
    if slug == "bambu_lab" or folder.lower() in fname.lower():
        return fname
    return f"{folder} {fname}"


def build(root):
    out = {}
    for slug, display in BRANDS.items():
        materials, rows = [], []
        for ff in sorted(glob.glob(f"{root}/data/{slug}/*/*/filament.json")):
            d = os.path.dirname(ff)
            f = load(ff)
            if f.get("discontinued"):
                continue
            mat = material_name(slug, os.path.basename(os.path.dirname(d)), f["name"].strip())
            materials.append(mat)
            for vf in sorted(glob.glob(f"{d}/*/variant.json")):
                v = load(vf)
                if v.get("discontinued"):
                    continue
                sizes = load(os.path.join(os.path.dirname(vf), "sizes.json"), [])
                opts = [s for s in sizes if not s.get("discontinued") and abs(float(s.get("diameter") or 1.75) - 1.75) < 0.05]
                if sizes and not opts:
                    continue  # nur 2,85 mm
                seen = set()
                for s in opts or [{"filament_weight": 1000}]:
                    key = (float(s.get("filament_weight") or 1000), str(s.get("gtin") or s.get("ean") or ""))
                    if key in seen:
                        continue
                    seen.add(key)
                    rows.append([mat, v["name"].strip(), first_hex(v), key[0], s.get("empty_spool_weight"), key[1]])
        if not rows:
            sys.exit(f"Fehler: keine Daten für {display}")
        out[slug] = {"name": display, "display": display, "materials": sorted(set(materials)), "rows": rows}
    return out


if __name__ == "__main__":
    brands = build(sys.argv[1])
    target = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app", "catalog_data.json.gz")
    with gzip.open(target, "wt", encoding="utf-8") as fh:
        json.dump({"built": int(time.time()), "brands": brands}, fh, ensure_ascii=False, separators=(",", ":"))
    for b in brands.values():
        print(f"{b['display']:10} {len(b['materials']):3} Arten, {len(b['rows']):4} Einträge")

"""Etiketten: PNG mit Nummer, Farbe, Material und QR-Code (Inhalt: FS-<Nummer>)."""
import io

import qrcode
from PIL import Image, ImageDraw, ImageFont

FONT_PATHS = ["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/Library/Fonts/Arial Bold.ttf",
              "C:/Windows/Fonts/arialbd.ttf"]


def _font(size):
    for p in FONT_PATHS:
        try:
            return ImageFont.truetype(p, size)
        except Exception:
            continue
    try:
        return ImageFont.load_default(size)  # Pillow >= 10.1: skalierbare Standardschrift
    except TypeError:
        return ImageFont.load_default()


def label_png(spool, w=696, h=271):
    """Standard-Rolle Brother QL 62 mm: 696 x 271 Punkte entsprechen etwa 62 x 24 mm bei 300 dpi."""
    img = Image.new("RGB", (w, h), "white")
    d = ImageDraw.Draw(img)
    qr = qrcode.QRCode(border=1, box_size=8, error_correction=qrcode.constants.ERROR_CORRECT_M)
    qr.add_data(f"FS-{spool['id']}")
    qr.make(fit=True)
    qimg = qr.make_image(fill_color="black", back_color="white").convert("RGB").resize((h - 20, h - 20))
    img.paste(qimg, (w - h + 10, 10))
    # Farbbalken links
    try:
        d.rectangle([0, 0, 34, h], fill=spool.get("color_hex") or "#888888")
    except Exception:
        d.rectangle([0, 0, 34, h], fill="#888888")
    d.text((56, 14), f"#{spool['id']}", font=_font(96), fill="black")
    d.text((56, 128), (spool.get("brand") or "")[:22], font=_font(38), fill="black")
    d.text((56, 174), (spool.get("material") or "")[:22], font=_font(38), fill="black")
    d.text((56, 220), (spool.get("color_name") or "")[:24], font=_font(32), fill="#444444")
    buf = io.BytesIO()
    img.save(buf, "PNG", dpi=(300, 300))
    return buf.getvalue()

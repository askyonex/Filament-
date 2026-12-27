"""Diagnose: prüft den Dateizugriff auf den Drucker, ohne Zugangscode oder Seriennummer auszugeben.

Aufruf:  docker compose exec filament-station python -m app.ftp_check [Drucker-ID]
"""
import sys

from . import db, printer_files


def main():
    pid = int(sys.argv[1]) if len(sys.argv) > 1 else None
    rows = db.q("SELECT * FROM printers WHERE demo=0" + (" AND id=?" if pid else ""), (pid,) if pid else ())
    if not rows:
        print("Kein echter Drucker angelegt.")
        return 1
    row = rows[0]
    print(f"Drucker: {row['name']} (ID {row['id']})")
    log = lambda m: print(m.replace(row["access_code"], "***").replace(row["ip"], "<IP>"))
    try:
        ftp = printer_files.connect(row, log=log)
    except printer_files.FtpProblem as e:
        print("FEHLER:", e)
        return 2
    try:
        files, dirs = printer_files.list_3mf(ftp, log)
        print(f"\n{len(files)} .3mf-Dateien gefunden. Neueste:")
        for f in sorted(files, key=lambda x: max(x["utc"] or 0, x["local"] or 0))[-8:]:
            print(f"  {f['path']}  {f['size']} Bytes")
        if not files:
            return 3
        f = sorted(files, key=lambda x: max(x["utc"] or 0, x["local"] or 0))[-1]
        print(f"\nLade die neueste: {f['path']}")
        data = printer_files.download(ftp, f["path"], log)
        for u in printer_files.parse_slice_info(data):
            print(f"  Filament {u['idx']}: {u['type']} {u['color']} {u['grams']} g")
        print("\nALLES OK: Der Verbrauch kann gelesen werden.")
        return 0
    except printer_files.FtpProblem as e:
        print("FEHLER:", e)
        return 4
    finally:
        try:
            ftp.quit()
        except Exception:
            pass


if __name__ == "__main__":
    sys.exit(main())

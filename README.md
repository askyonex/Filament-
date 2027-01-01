# Filament-Station

Filament-Verwaltung für den Bambu Lab P1S als fertiges Image für **Raspberry Pi 4 (2 GB) mit Touch Display 2**.
Dymo-Waage per USB direkt am Pi.

## Installieren
1. Rechts unter **Releases** die Datei `filament-station-….img.xz` herunterladen.
2. Raspberry Pi Imager: **Eigenes Image** wählen, Datei auswählen, SD-Karte (mindestens 16 GB) schreiben.
   Fragt der Imager nach eigenen Einstellungen: nichts anpassen.
3. Karte am Mac neu einstecken, auf `bootfs` die Datei `filament-station.txt` öffnen und WLAN eintragen
   (bei Netzwerkkabel nicht nötig). In TextEdit als reinen Text speichern.
4. Karte in den Pi, einschalten. Der erste Start dauert einige Minuten.

## Benutzen
| Wo | Adresse |
|---|---|
| Display am Pi | startet von selbst |
| Handy, Mac | http://filament.local:8090 |
| Handy mit Live-Kamera | https://filament.local (Zertifikat: http://filament.local:8091/ca.crt) |

Findet das Gerät `filament.local` nicht, statt des Namens die IP-Adresse der Station nehmen
(steht am Display unter *Mehr › Einstellungen › Netzwerk und Fernzugriff*).

Etiketten drucken und Backup laden gehen über Handy oder Mac, nicht am Pi-Display.

iPhone: Zertifikat laden, in *Einstellungen* das Profil installieren und unter
*Allgemein › Info › Zertifikatsvertrauenseinstellungen* einschalten.

## Wenn etwas nicht passt
- Bild steht auf dem Kopf: in `filament-station.txt` `DREHUNG=270` setzen.
- Oberfläche zu groß oder klein: `ZOOM` ändern.

## Waage (Dymo M5)
- **Batterien herausnehmen** und die Waage nur per USB direkt am Pi betreiben (kein Hub).
- Nach dem Anstecken den Ein-Knopf an der Waage drücken.
- Bei „Waage aus“ steht der Grund in Klammern:
  - *Keine Waage am USB gefunden:* Kabel und Anschluss prüfen, Waage einschalten.
  - *Waage lässt sich nicht öffnen:* Station neu starten.
  - *Waage ist verbunden, sendet aber nichts:* Ein-Knopf drücken oder Spule neu auflegen.
- Prüfen, ob der Pi sie sieht (per SSH): `lsusb -d 0922:`

## Live-Bild beim Druckstart
Startet ein Druck, zeigt das Display das Kamerabild groß. *Schließen* blendet es bis zum nächsten Druck aus,
am Druckende verschwindet es von selbst. Abschalten: *Mehr › Einstellungen › Display*.

## Nachtmodus
*Mehr › Einstellungen › Nachtmodus*: Helligkeit, Zeiten je Wochentag (gemeint ist der Tag, an dem die Nacht beginnt)
und auf Wunsch volle Helligkeit für 1 Minute beim Druckstart. Antippen macht das Display für 1 Minute hell.

## Katalog
Bambu Lab, Sunlu, Geeetech und eSun sind fest enthalten (Quelle: Open Filament Database, MIT-Lizenz,
siehe `app/catalog_data.LICENSE.txt`). Neuer Stand: `python3 tools/build_catalog.py <Checkout der Datenbank>`.

## WLAN und SSH
Am Display unter *Mehr › Einstellungen › Netzwerk und Fernzugriff*. Über Handy oder Mac ist das absichtlich gesperrt.
Klappt ein neues WLAN nicht, bleibt das bisherige erhalten.

Verbinden: `ssh station@filament.local`. Nach einem neuen Flashen meldet SSH
„REMOTE HOST IDENTIFICATION HAS CHANGED“. Dann den alten Eintrag löschen: `ssh-keygen -R filament.local`

## Standby
Tut der Drucker 10 Minuten nichts, zeigt das Display nur Uhr und Datum. Antippen, Druckstart oder eine Spule auf der Waage wecken es.

## Updates
Jede Änderung auf `main` wird von GitHub gebaut und als Release veröffentlicht. Der Pi holt sie nachts (ab 3 Uhr)
oder sofort unter *Mehr › Einstellungen › Update*. Vorher sichert er die Datenbank; startet die neue Version nicht,
geht er auf die alte zurück. Das Repo muss dafür öffentlich sein.

## Hinweis
Updates behalten Spulen, Druckverlauf und Einstellungen.
Ein neu geflashtes Image löscht dagegen alles. *Backup laden* sichert die Datenbank,
zum Wiederherstellen gibt es aber noch keine Funktion in der Oberfläche.

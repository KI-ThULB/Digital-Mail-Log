# Testbetrieb auf einem Mac

Die Test-App läuft als installierte PWA in Chrome auf einem einzelnen Mac, für
einen mehrwöchigen Test mit **Testsendungen**. Echte Postdaten gehören nicht
hinein: Es gibt keine Anmeldung, keine Verschlüsselung und keine Sicherung
außerhalb dieses Rechners.

Für den Betrieb auf einem Server gilt `docs/BETRIEB.md`, nicht diese Anleitung.

## Was eingerichtet wird

| Was | Wo |
|---|---|
| Code der Test-App, ein fester Stand | `~/Postbuch-Test/app/` (der vorige Stand nach einer Aktualisierung in `app.vorher/`) |
| Datenbank | `~/Postbuch-Test/datenbank/postbuch.sqlite3` |
| Belegfotos | `~/Postbuch-Test/fotos/` |
| Sicherungen, die jüngsten 14 | `~/Postbuch-Test/sicherungen/<Datum-Uhrzeit>/` |
| Protokolle | `~/Postbuch-Test/protokoll/server.log`, `sicherung.log` |
| Rollen | `~/Postbuch-Test/rollen.json`, anfangs `{"<Mac-Kennung>": "verwalten"}` |
| Umgebung (erzeugt) | `~/Postbuch-Test/umgebung.sh` |
| Server beim Anmelden, Neustart nach Absturz | `~/Library/LaunchAgents/de.thulb.postbuch.test.plist` |
| Sicherung täglich 12:30 Uhr | `~/Library/LaunchAgents/de.thulb.postbuch.sicherung.plist` |

**Warum nicht in Nextcloud oder iCloud.** SQLite schreibt im WAL-Betrieb in
drei Dateien zugleich. Ein Dienst, der sie einzeln überträgt, erzeugt auf der
Gegenseite eine beschädigte Datenbank, im schlimmsten Fall auch hier.
`einrichten.sh` lehnt solche Ordner ab.

**Warum eine Kopie des Codes.** Der Arbeitsordner liegt in Nextcloud und
wechselt mit jedem Zweig. Die Test-App soll sich nur ändern, wenn sie bewusst
aktualisiert wird. Eingerichtet wird deshalb immer ein committeter Stand.

**Feste Kennung ohne Anmeldung.** `POSTBUCH_DEV_USER` ist auf die Mac-Kennung
gesetzt. Das ist nur vertretbar, weil der Server allein an `127.0.0.1` lauscht
und kein anderes Gerät ihn erreicht. Im Betrieb niemals setzen.

## Einrichten

Voraussetzungen, einmalig: gunicorn für das Python, mit dem eingerichtet wird,
und die Texterkennung.

```sh
python3 -m pip install --user gunicorn     # falls noch nicht vorhanden
./web/vendor/hole-tesseract.sh             # falls web/vendor/tesseract fehlt
```

Dann im Arbeitsordner:

```sh
werkzeuge/testbetrieb/einrichten.sh
```

Am Ende steht `Server läuft: {… "version": "0.4.0"}`. Die Fassung steht auch
unten in der App.

**In Chrome installieren.** `http://127.0.0.1:8000/` öffnen. In der
Adressleiste rechts erscheint das Symbol „App installieren“ (Bildschirm mit
Pfeil). Alternativ: Menü ⋮ → „Streamen, speichern und teilen“ → „Seite als App
installieren…“. Die App liegt danach in „Chrome-Apps“ im Programme-Ordner und
lässt sich ins Dock ziehen.

**Prüfen, dass sie ohne Netz startet.** App einmal öffnen und warten, bis unten
die Fassung steht. Dann WLAN aus (oder in Chrome DevTools → Application →
Service Workers → „Offline“) und die App schließen und neu öffnen. Sie muss
starten. Die Liste ist dann leer, weil die Schnittstelle nie
zwischengespeichert wird, und Erfassungen landen in der Warteschlange. Da der
Server auf demselben Mac läuft, ist er auch ohne WLAN erreichbar. Den Fall
„Server weg“ prüft man mit `launchctl bootout gui/$(id -u)/de.thulb.postbuch.test`,
wieder an mit `launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/de.thulb.postbuch.test.plist`.
Am 03.12.2026 so geprüft: Die offene App meldete den Server als nicht
erreichbar, nach dem Anmelden arbeitete sie ohne Neustart weiter.

## Auf eine neue Fassung aktualisieren

1. Im Arbeitsordner den gewünschten Stand auschecken. Ausgeliefert wird nur,
   was in `postbuch/__init__.py` als neue Fassung (`__version__`) steht: Ohne
   neue Fassungsnummer erneuert der Service Worker seine Zwischenspeicher nicht.
2. `werkzeuge/testbetrieb/einrichten.sh` (oder `einrichten.sh <Commit>`).
   Vorher wird automatisch gesichert. Daten, Fotos und `rollen.json` bleiben.
3. In der offenen App erscheint ganz oben ein orangefarbener Balken „Neue
   Fassung verfügbar“ mit dem Knopf „Neu laden“. Vorher eine angefangene
   Sendung speichern. Die App fragt nach, sobald ihr Fenster wieder sichtbar
   wird oder in den Vordergrund kommt, sonst stündlich. Fassungen bis 0.3.1
   fragten nur beim Sichtbarwerden nach: Blieb das Fenster neben dem Terminal
   sichtbar, kam die Meldung erst nach Minimieren (⌘M) und Wiederherstellen.

**Zurück auf den vorigen Stand.** Der vorige Code liegt in
`~/Postbuch-Test/app.vorher/EINGERICHTET.txt` mit seinem Commit. Diesen Commit
mit `einrichten.sh <Commit>` wieder einrichten. Hat die neue Fassung die
Datenbank verändert, zusätzlich die Sicherung von vor der Aktualisierung
wiederherstellen.

## Sichern und wiederherstellen

Die Sicherung läuft täglich um 12:30 Uhr. Schläft der Mac zu dieser Zeit, holt
launchd sie beim Aufwachen nach. War er ausgeschaltet, fällt sie für diesen
Tag aus. Von Hand, etwa vor einem Experiment:

```sh
~/Postbuch-Test/app/werkzeuge/testbetrieb/sicherung.sh
```

Jede Sicherung enthält die Datenbank, kopiert über die Backup-API von SQLite
und mit `integrity_check` geprüft, und die Belegfotos. Unveränderte Fotos sind
harte Verweise auf die vorige Sicherung und kosten keinen Platz.

Wiederherstellen:

```sh
~/Postbuch-Test/app/werkzeuge/testbetrieb/wiederherstellen.sh                  # zeigt die Stände
~/Postbuch-Test/app/werkzeuge/testbetrieb/wiederherstellen.sh 20261203-123000  # stellt ihn her
```

Der Server wird dafür kurz angehalten. Der bisherige Stand wird nicht
gelöscht, er liegt danach in `datenbank/vor-wiederherstellung-<Zeit>/`.
Danach die App neu laden.

Am 03.12.2026 einmal durchgespielt: Sendung mit Belegfoto angelegt, gesichert,
zweite Sendung angelegt, wiederhergestellt. Danach war nur die erste Sendung
da, ihr Foto abrufbar. Ebenso geprüft: Neustart durch launchd nach hartem
Beenden des Servers, Sicherung über den launchd-Agenten, Ausdünnen auf die
jüngsten Stände.

## Entfernen

```sh
werkzeuge/testbetrieb/entfernen.sh          # Server, Agenten und Code weg, Daten bleiben
werkzeuge/testbetrieb/entfernen.sh --alles  # nach Rückfrage auch ~/Postbuch-Test
```

Die installierte App in Chrome entfernt man über `chrome://apps`, Rechtsklick →
„Aus Chrome entfernen“.

## Auf dem Telefon

Im eduroam erreicht das Telefon den Mac nicht. Der Weg führt über ein privates
Netz mit Tailscale (E21). Die App bekommt dort eine HTTPS-Adresse und läuft auf
dem iPhone vollständig, auch ohne Netz und vom Home-Bildschirm.

**Einmalig einrichten**

1. Tailscale auf dem Mac installieren (Mac App Store oder tailscale.com) und
   anmelden. Auf dem iPhone die App „Tailscale“ aus dem App Store, mit
   **demselben Konto** anmelden.
2. In der Verwaltung von Tailscale (login.tailscale.com) unter **DNS**
   „MagicDNS“ und „HTTPS Certificates“ einschalten. Fragt das Skript danach,
   führt der angezeigte Link dorthin.
3. Am Mac: `werkzeuge/testbetrieb/telefon.sh`. Es nennt die Adresse, etwa
   `https://mein-mac.tail1234.ts.net/`.
4. Am iPhone Tailscale einschalten, die Adresse in Safari öffnen, beim ersten
   Aufruf einige Sekunden warten (das Zertifikat wird ausgestellt). Dann
   Teilen → „Zum Home-Bildschirm“.

Die Freigabe bleibt über Neustarts bestehen. Ausschalten mit
`werkzeuge/testbetrieb/telefon.sh aus`, nachsehen mit `… status`.

**Zu beachten**

* Nur eigene Geräte ins Tailnet. Jedes Gerät dort schreibt als die feste
  Kennung (E19).
* Nie `tailscale funnel`. Das Skript schaltet ihn ab, falls er an ist.
* Der Mac muss wach und Tailscale verbunden sein. Fällt die Verbindung aus,
  sammelt die App auf dem Telefon Einträge in ihrer Warteschlange und
  überträgt sie später.
* Mac und iPhone schreiben in dieselbe Datenbank, die Sicherung erfasst beide.
* Spracheingabe gibt es auf dem iPhone nicht (E20), Live Text und Kamera schon.

## Wenn etwas klemmt

| Was | Was zu tun ist |
|---|---|
| App zeigt „Der Server ist nicht erreichbar“ | `curl http://127.0.0.1:8000/api/v1/health`. Antwortet nichts: `tail ~/Postbuch-Test/protokoll/server.log`. |
| Server startet nach der Anmeldung nicht | `launchctl print gui/$(id -u)/de.thulb.postbuch.test` zeigt Zustand und letzten Exit-Code. |
| Port 8000 belegt | Ein Entwicklungsserver aus dem Arbeitsordner läuft noch. Beenden, der Agent startet dann von selbst. |
| Fassung in der App stimmt nicht | App neu laden. Hilft das nicht: Chrome DevTools → Application → Service Workers → „Unregister“, neu laden. |
| Telefon erreicht die App nicht | Am iPhone Tailscale an? Am Mac `werkzeuge/testbetrieb/telefon.sh status`. Steht dort nichts: `telefon.sh` erneut. |
| Zertifikatsfehler am iPhone | HTTPS Certificates in der Tailscale-Verwaltung einschalten, dann `telefon.sh` erneut und eine Minute warten. |
| Protokoll wird groß | `server.log` wächst ohne Grenze, im Testbetrieb um wenige Zeilen am Tag. Bei Bedarf leeren mit `: > ~/Postbuch-Test/protokoll/server.log`. |

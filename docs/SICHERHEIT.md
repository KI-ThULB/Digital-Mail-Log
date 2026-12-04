# Sicherheit

Prüfbericht vom 03.12.2026: Durchsicht nach OWASP Top 10:2025 und Chaos-Lauf
gegen den laufenden Server und die Warteschlange der Web-App. Alle Befunde
sind behoben und mit Tests festgehalten (`tests/test_sicherheit.py`,
`tests/test_chaos.py`). Die Kürzel S01 ff. entsprechen den Testklassen.

## Vorgehen

**Durchsicht des Codes.** Fachkern, Speicherung, Schnittstelle,
Entwicklungsserver, Web-App, Service Worker und der Bezug der Texterkennung,
jeweils entlang der zehn Kategorien der OWASP Top 10:2025.

**Chaos-Lauf** (`werkzeuge/chaos.py`). Der Server läuft als eigener Prozess
wie im Betrieb vorgesehen (gunicorn, ein Arbeiter, acht Threads, Anmeldung
über das Kopffeld, Rollendatei). Sechs bis acht simulierte Erfassungsgeräte
arbeiten gleichzeitig: erfassen, berichtigen, stornieren, Warteschlangen
übertragen, Fotos hochladen, suchen, exportieren. Dazwischen stehen böswillige
und fehlerhafte Eingaben, doppelt und wiederholt gesendete Warteschlangen,
abgebrochene Verbindungen und gleichzeitige Uploads derselben Kennung. Hinzu
kommen drei Störungen der Umgebung: eine zwölf Sekunden lang gesperrte
Datenbank, eine ausgefallene Fotoablage und ein harter Absturz des Servers mit
Neustart. Bewertet wird danach nicht die einzelne Anfrage, sondern die
Gültigkeit der Zusagen des Postbuchs:

* kein Serverfehler 500, kein Hängen, Erholung nach jeder Störung
* jede bestätigte Erfassung vorhanden, genau einmal, mit unveränderter Historie
* Postbuchnummern eindeutig und lückenlos je Jahr und Richtung
* jedes Foto mit passender Prüfsumme in der Fotoablage, keine Datei außerhalb
* keine Formel im Export, keine Schreibrechte für die Rolle „lesen“
* kein Schreibzugriff von fremden Seiten, Sicherheitskopffelder vorhanden
* `PRAGMA integrity_check` ohne Befund

**Chaos im Browser** (`tests/test_chaos.py`). Die Warteschlange der Web-App
läuft im echten Browser gegen eine gestörte Leitung: Netz weg, Bestätigung auf
dem Rückweg verloren, Datenbank belegt, Fehlerseite statt JSON, abgelaufene
Anmeldung. Die Übertragung wird dabei dreifach gleichzeitig ausgelöst, wie im
Alltag durch Start, Rückkehr in den Vordergrund und Speichern.

## Ergebnis

Der erste Chaos-Lauf gegen den unveränderten Stand (30 Sekunden, Seed 1)
ergab 561 Serverfehler und zwölf Arten von Befunden. Darunter waren Dateien
außerhalb der Fotoablage, nachträglich überschriebene Belegfotos, angenommene
Schreibzugriffe fremder Seiten und Formeln im Export.

Nach den Änderungen lief die Schleife zehn Runden zu je 40 Sekunden mit acht
Geräten (Seeds 1000 bis 1009, gunicorn, alle drei Störungen je Runde): rund
70 000 Anfragen, 40 226 bestätigte Erfassungen, kein Befund. Die 808 Antworten
mit 503 fielen sämtlich in Störungszeiträume und sind dort richtig, die 1413
Antworten mit 403 sind abgewiesene Schreibzugriffe fremder Seiten und der
Rolle „lesen“. Zusätzlich liefen 13 Runden mit anderen Seeds, davon zwei mit
dem eingebauten Server, ebenfalls ohne Befund. Alle 219 Prüfungen der
Prüfstrecken bestehen, darunter 21 Browserprüfungen mit eingerichteter
Texterkennung unter der neuen Content-Security-Policy.

## Befunde

| Nr. | Befund | OWASP 2025 | Schwere | Gefunden |
|---|---|---|---|---|
| S01 | Pfad-Durchgriff über die Foto-Kennung | A01 | hoch | Code, Chaos |
| S02 | Inhalt eines Fotos ungeprüft, PDF im Ursprung der App | A06, A08 | mittel | Code, Chaos |
| S03 | Schreibzugriffe von fremden Seiten (CSRF) | A01 | hoch | Code, Chaos |
| S04 | Formeln im CSV-Export | A05 | mittel | Chaos |
| S05 | Rechtevergabe bei Fehlern offen, Kennung still gekürzt | A02, A07 | mittel | Code |
| S06 | Eingaben, die zu Serverfehlern führten | A10 | mittel | Chaos |
| S07 | Ein Vorgang blockiert die ganze Warteschlange, Störungen als 500 | A10 | hoch | Chaos |
| S08 | Verlorene Bestätigung ergibt Konflikt mit sich selbst | A10 | mittel | Chaos |
| S09 | Bearbeiten eines Kontakts hebt die Zusammenführung auf | A08 | niedrig | Code |
| S10 | Entwicklungsserver: Präfixvergleich, kein Zeitlimit | A01, A10 | niedrig | Code, Chaos |
| S11 | Technische Kennungen ungeprüft (Grundlage von S01, S06, S07) | A01 | hoch | Chaos |
| S12 | Begründungspflicht der Stornierung umgehbar | A06 | mittel | Code |
| S13 | Sicherheitskopffelder fehlten | A02 | mittel | Code, Chaos |
| S14 | Bestandteile der Texterkennung ohne Prüfsumme bezogen | A03 | mittel | Code |
| S15 | Sicherheitsereignisse nicht protokolliert | A09 | niedrig | Code |
| S16 | Web-App überträgt dieselbe Warteschlange doppelt | A10 | mittel | Chaos |
| S17 | Ein abgewiesenes Foto hält alle folgenden auf | A10 | mittel | Chaos |
| S18 | Abgelaufene Anmeldung erscheint als „ohne Netz“, Fehlerseite bricht ab | A07, A10 | mittel | Chaos |

### S01 · Pfad-Durchgriff über die Foto-Kennung

Die Kennung eines Belegfotos kam ungeprüft aus der Abfrage und wurde zum
Dateinamen. Mit `../` oder einem absoluten Pfad ließ sich außerhalb der
Fotoablage schreiben, mit `./<Kennung>` ein fremdes Belegfoto überschreiben,
ohne dass die Datenbank davon wusste. Im Chaos-Lauf lagen danach Dateien unter
`/tmp`, und vier Belegfotos passten nicht mehr zu ihrer Prüfsumme. Ein im
Webverzeichnis abgelegtes PDF wäre zudem öffentlich abrufbar gewesen.

**Behoben.** Kennungen bestehen aus Buchstaben, Ziffern, Bindestrich und
Unterstrich, höchstens 64 Zeichen (`domain.check_id`). Der Zielpfad wird
zusätzlich aufgelöst und muss unmittelbar in der Fotoablage liegen. Eine
vorhandene Kennung mit anderem Inhalt wird abgewiesen, nie überschrieben.

### S02 · Inhalt eines Fotos ungeprüft

Angenommen wurde, was der Client als Bild bezeichnete, im Chaos-Lauf auch eine
HTML-Seite als `image/png`. PDFs wurden im Ursprung der Anwendung angezeigt.
Eine nachträglich veränderte Fotodatei wurde ausgeliefert, obwohl die
Prüfsumme gespeichert ist.

**Behoben.** Der Dateianfang muss zur Art passen (JPEG, PNG, WebP, PDF). PDFs
werden zum Herunterladen ausgeliefert, alle Antworten der Schnittstelle tragen
`Content-Security-Policy: … sandbox`. Beim Abruf wird die Prüfsumme verglichen,
eine Abweichung wird gemeldet und protokolliert, nicht ausgeliefert.

### S03 · Schreibzugriffe von fremden Seiten (CSRF)

Die Anmeldung hängt am Sitzungscookie des vorgelagerten Webservers. Eine
beliebige Seite konnte deshalb im Namen einer angemeldeten Person Einträge
anlegen, etwa über ein Formular, das JSON als `text/plain` sendet. Der
Chaos-Lauf hat solche Einträge 132-mal angelegt.

**Behoben** mit zwei voneinander unabhängigen Riegeln. JSON wird nur mit
`Content-Type: application/json` angenommen, sonst 415. Diese Angabe kann eine
fremde Seite ohne Zustimmung des Servers nicht setzen. Schreibende Anfragen mit
`Sec-Fetch-Site` außer `same-origin` werden mit 403 abgewiesen, auch
`same-site`, da unter derselben Hochschuldomäne fremde Seiten liegen. Siehe E17.

### S04 · Formeln im CSV-Export

Ein Absender `=HYPERLINK(…)` oder ein PSP-Element `=1+2` stand unverändert im
Export und wäre in Excel als Formel ausgeführt worden.

**Behoben.** Textzellen, die mit `=`, `+`, `-`, `@`, Tabulator oder
Wagenrücklauf beginnen, erhalten ein vorangestelltes Hochkomma.

### S05 · Rechtevergabe bei Fehlern offen

Fehlte die in `POSTBUCH_ROLLEN` genannte Datei, lief die Anwendung ohne Rollen
weiter und gab allen die Standardrolle, Vorgabe „erfassen“. Eine Benutzerkennung
über 128 Zeichen wurde still gekürzt, Steuerzeichen gelangten in die Historie.

**Behoben.** Eine fehlende, unlesbare oder fehlerhafte Rollendatei bricht den
Start ab. Die Vorgabe der Standardrolle ist „lesen“ (E16). Ungültige Kennungen
werden mit 401 abgewiesen. Der Entwicklungsmodus meldet sich beim Start im
Protokoll.

### S06 · Eingaben, die zu Serverfehlern führten

Tief verschachteltes JSON, eine Zahl mit 6000 Stellen, ein `offset` jenseits
des Wertebereichs von SQLite, ein einzelnes UTF-16-Ersatzzeichen im Text,
Kennungen als Liste oder Objekt, `aliases` als Zahl: jeweils Serverfehler 500.

**Behoben.** Jede dieser Eingaben wird als 400 oder 422 mit Hinweis
beantwortet. JSON-Rümpfe sind auf 4 MB begrenzt, Suchanfragen auf 20 Wörter
und 500 Zeichen.

### S07 · Ein Vorgang blockiert die ganze Warteschlange

Ein einziger unerwartet gebauter Vorgang führte bei `/sync` zu einem
Serverfehler für die ganze Übertragung. Die Web-App sendet ihre Warteschlange
stets vollständig. Sie blieb damit dauerhaft stecken, auch für alle gültigen
Erfassungen dahinter. Gleiches galt für Störungen der Umgebung: Eine gesperrte
Datenbank ergab 500, und die Fehlerbehandlung versuchte ein `ROLLBACK` ohne
offene Transaktion, dessen Fehler den eigentlichen überdeckte. Eine
ausgefallene Fotoablage ergab ebenfalls 500, gleichzeitige Uploads derselben
Kennung eine verletzte Eindeutigkeit.

**Behoben.** Jeder Vorgang wird einzeln beantwortet, auch bei unerwarteten
Fehlern (protokolliert). Vorübergehende Störungen ergeben 503 mit
`Retry-After` beziehungsweise in `/sync` den Zustand `retry` für diesen und alle
folgenden Vorgänge, damit die Reihenfolge erhalten bleibt. Fotos werden erst
unter einem Zwischennamen geschrieben und vollständig an ihren Platz gerückt,
Datei und Datenbankzeile entstehen in einer Transaktion.

### S08 · Verlorene Bestätigung

Bucht der Server eine Berichtigung und geht die Bestätigung auf dem Rückweg
verloren, sendet das Gerät denselben Vorgang erneut, nun auf veralteter
Fassung. Ergebnis war ein Konflikt mit sich selbst, bei der Stornierung
„bereits storniert“. Der Vorgang hing danach dauerhaft in der Warteschlange.

**Behoben.** Gleiche Person, gleiche Felder und gleiche Begründung auf der
unmittelbar folgenden Fassung gelten als Wiederholung (E18).

### S09 · Zusammenführung von Kontakten

Die Oberfläche kennt `merged_into` nicht. Jedes Speichern einer Dublette hob
deshalb ihre Zusammenführung wieder auf. **Behoben** in der Speicherung.

### S10 · Entwicklungsserver

Der Pfadvergleich war ein Vergleich von Zeichenketten: `/x/web` ließ auch
`/x/web-alt` durch. Ein einziger abgebrochener Upload hielt den nacheinander
arbeitenden Server ohne Zeitlimit an. **Behoben**, Zeitlimit 30 Sekunden.
Nachtrag 03.12.2026: Der Server arbeitet inzwischen mit einem Thread je
Verbindung. Eine hängende Verbindung hält nur noch ihren eigenen Thread auf,
das Zeitlimit bleibt.

### S11 · Technische Kennungen ungeprüft

Gemeinsame Ursache von S01, S06 und S07: Kennungen von Sendungen, Fotos und
Kontakten wurden in jeder Form angenommen. Jetzt an jeder Eintrittsstelle
geprüft. Kennungen im Pfad, die keine sind, ergeben 404.

### S12 · Begründungspflicht der Stornierung

Über eine gewöhnliche Berichtigung mit `status: cancelled` ließ sich eine
Sendung ohne Begründung stornieren, beim Anlegen sogar sofort. **Behoben.**

### S13 · Sicherheitskopffelder

Es fehlten Content-Security-Policy, Schutz vor Einbettung, Referrer-Policy und
Permissions-Policy. Ohne Schutz vor Einbettung ließen sich „Stornieren“ und
„Speichern“ unter einer Attrappe auslösen. Seit der Spracheingabe (E20)
erlaubt die Permissions-Policy das Mikrofon der eigenen Seite, eingebettete
Seiten bekommen es nicht. **Behoben** im Entwicklungsserver,
in der Schnittstelle und als zweiter Riegel im `<meta>` der Seite. Für den
Betrieb steht die Einrichtung in `docs/BETRIEB.md`, Punkt 2.

### S14 · Bezug der Texterkennung

Die Sprachdaten kamen ohne Prüfung von einem fremden Server. Die Bestandteile
laufen als Skript im Ursprung der Anwendung. **Behoben** mit festgehaltenen
SHA-256-Summen (`web/vendor/PRUEFSUMMEN.sha256`). Die Summe der Sprachdaten
stimmt mit dem npm-Paket `@tesseract.js-data/deu` überein, also mit einer
zweiten, unabhängigen Quelle.

### S15 · Protokollierung

Abgewiesene Zugriffe (401, 403), vorübergehende Störungen und unerwartete
Fehler werden jetzt über `logging` unter dem Namen `postbuch` protokolliert,
ohne Inhalte von Sendungen.

### S16 bis S18 · Web-App unter Störungen

**S16.** Start, Rückkehr in den Vordergrund, „online“ und Speichern lösen je
eine Übertragung aus, oft im selben Augenblick. Dieselbe Warteschlange ging
dann mehrfach hinaus. **Behoben:** Eine laufende Übertragung wird abgewartet
statt verdoppelt.

**S17.** Ein vom Server abgewiesenes Foto stand bei jedem Versuch wieder vorn,
die Schleife brach ab, alle Fotos dahinter kamen nie an. Wartende Fotos gingen
zudem erst mit der nächsten Erfassung hinaus. **Behoben:** Abgewiesene Fotos
behalten ihre Rückmeldung und werden übersprungen, wartende Fotos gehen auch
bei leerer Warteschlange hinaus.

**S18.** Eine abgelaufene Anmeldung leitet zur Anmeldeseite um. Die App folgte
und meldete „ohne Netz“. Eine Fehlerseite mit Status 200 brach die Übertragung
mit einem Skriptfehler ab. **Behoben:** Die App folgt der Umleitung nicht und
meldet die abgelaufene Anmeldung, eine Antwort ohne Ergebnisliste gilt als
Störung des Servers, nicht als Bestätigung.

## Nicht geändert, zur Entscheidung

* **Die Anmeldung bleibt der wichtigste Punkt.** Die Prüfung aus
  `docs/BETRIEB.md`, Punkt 2, gehört vor die erste echte Sendung.
* **Drosselung** wiederholter Anfragen gehört an den vorgelagerten Webserver,
  nicht in die Anwendung.
* **Dateiname und Bildunterschrift** eines Fotos stehen in der Abfrage und
  damit in den Zugriffsprotokollen des Webservers. Enthalten Dateinamen der
  Geräte Namen, gehören sie in den Rumpf der Anfrage. Das betrifft
  Schnittstelle und Web-App gemeinsam.
* **Die Rolle „erfassen“ darf jede Sendung berichtigen und stornieren**, nicht
  nur eigene. Fachlich vermutlich gewollt, aber nicht ausdrücklich entschieden.
* **Kontakte haben keine Änderungshistorie**, anders als Sendungen.
* **Das Sendungsdatum hat keine Plausibilitätsgrenze.** Ein Tippfehler im Jahr
  legt einen eigenen Nummernkreis an. Eine Warnung in der Oberfläche wäre der
  übliche Weg der App: vorschlagen statt abweisen.
* **Fassung von gunicorn** festschreiben und Aktualisierungen in die
  Pflegeroutine aufnehmen.

## Chaos-Lauf selbst ausführen

```sh
pip install gunicorn                                    # sonst --server intern
python3 werkzeuge/chaos.py                              # ein Lauf, 25 Sekunden
python3 werkzeuge/chaos.py --runden 10 --dauer 40       # die Schleife
python3 werkzeuge/chaos.py --seed 1                     # einen Lauf wiederholen
```

Der Lauf arbeitet in einem eigenen temporären Verzeichnis und berührt keine
vorhandene Datenbank. Befunde stehen gruppiert am Ende, je Art mit Beispiel.
Rückgabewert 0 heißt ohne Befund. Ein Befund wird wie bisher behandelt: am
Beispiel verstanden, als Test nachgestellt, dann behoben.

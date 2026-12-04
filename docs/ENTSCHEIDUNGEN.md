# Entscheidungen

Jede Entscheidung mit Anlass, Begründung, Preis und der Bedingung, unter der sie
zurückzunehmen wäre. Wer das Projekt später übernimmt, soll nicht raten müssen,
warum etwas so ist – und woran erkennbar wäre, dass es falsch war.

---

## E01 · Web-App statt nativer App (17.09.2026)

**Anlass.** Der erste Plan sah Flutter für Android und iPhone/iPad vor. Der
Flutter-Entwurf war nach einem Tag nicht lauffähig, und die Verteilung auf
dienstliche Geräte war noch gar nicht begonnen.

**Entscheidung.** Die Erfassung entsteht als installierbare Web-App. Eine native
App bleibt möglich, wird aber erst gebaut, wenn der Pilotbetrieb sie erzwingt.

**Begründung.**

* Eine Codebasis bedient Telefon, Tablet und Arbeitsplatzbildschirm. Die im Plan
  ohnehin geforderte Browseransicht für die Recherche ist dieselbe Anwendung.
* Keine Verteilung über App Stores, kein Apple-Developer-Programm, keine
  Signierung, keine Geräteverwaltung. Eine neue Fassung ist ein Dateiabgleich auf
  dem Webserver.
* Der Praxistest in der Poststelle kann in Tagen beginnen statt in Wochen.
* Zwei Umsetzungen derselben Fachregeln liefen bereits nach einem Tag
  auseinander (siehe `archiv/flutter-entwurf/README.md`). Eine Umsetzung weniger
  ist eine Fehlerquelle weniger.

**Preis.**

* Die Texterkennung im Browser ist langsamer als ML Kit oder Apple Vision. Auf
  einem Prüfbild im Entwicklungsrechner: rund 1,4 Sekunden. Auf einem älteren
  iPad ist mit deutlich mehr zu rechnen – das ist am Gerät zu messen.
* **Vollständig geräteinternes Diktat ist im Browser nicht verlässlich lösbar.**
  Die Spracherkennung des Browsers schickt Ton bei Apple und Google an deren
  Dienste. Das ist mit der Vorgabe „keine Cloud“ unvereinbar. Diktat entfällt
  deshalb vorerst; siehe E05.
* Der Kamerazugriff über `getUserMedia` gilt in aus dem Startbildschirm
  gestarteten iOS-Web-Apps als unzuverlässig. Deshalb wird nicht `getUserMedia`
  verwendet, sondern das Dateifeld mit `capture` – es öffnet die Systemkamera und
  ist auf beiden Plattformen stabil. Nebenbei liefert es die volle Bildqualität
  mit Autofokus und Blitz.

**Zurückzunehmen, wenn.** Die Erkennung auf dem tatsächlichen Zielgerät
regelmäßig über drei Sekunden braucht, oder wenn der Praxistest zeigt, dass
Diktat den Ablauf spürbar beschleunigt. Dann native App gegen dieselbe
Schnittstelle.

---

## E02 · Ein Fachkern, nicht zwei (17.09.2026)

**Anlass.** Python und Dart setzten dieselben Regeln unterschiedlich um:
Sendungsart als freier Text gegenüber fester Liste, Vorgabe „Sonstige“ gegenüber
„Brief“, UUID gegenüber laufender Zahl, verschiedene Filter.

**Entscheidung.** Die Regeln gelten serverseitig in `postbuch/domain.py`. Die
Web-App prüft nur so viel, wie für eine gute Bedienung nötig ist; verbindlich ist
der Server. Wo eine Regel notwendig doppelt vorkommt – die Umrechnung von Porto –
prüfen beide Seiten denselben Korpus in `tests/konformitaet/porto.json`.

**Preis.** Ein zusätzlicher Prüfkorpus, der bei jeder Regeländerung mitzupflegen
ist.

**Zurückzunehmen, wenn.** Nie ohne Ersatz. Wird doch nativ gebaut, tritt ein
gemeinsames Schema an die Stelle des Korpus.

---

## E03 · Kein Web-Rahmenwerk auf dem Server (17.09.2026)

**Entscheidung.** Die Schnittstelle ist eine WSGI-Anwendung der
Standardbibliothek, ohne Abhängigkeiten.

**Begründung.** In einer öffentlichen Einrichtung ist jede Abhängigkeit etwas,
das jemand pflegen, prüfen und aktualisieren muss. Der Umfang rechtfertigt kein
Rahmenwerk: rund ein Dutzend Endpunkte. Die Anwendung läuft unverändert unter
gunicorn, uWSGI oder Apache mod_wsgi.

**Preis.** Weg- und Rumpfbehandlung sind von Hand geschrieben. Keine erzeugte
Schnittstellendokumentation.

**Zurückzunehmen, wenn.** Die Schnittstelle deutlich wächst oder eine
maschinenlesbare Beschreibung verlangt wird. Der Übergang zu FastAPI beträfe nur
`postbuch/api.py`.

---

## E04 · SQLite für den Pilotbetrieb (17.09.2026)

**Entscheidung.** SQLite mit WAL, eine Verbindung je Thread. PostgreSQL bleibt
der Weg für den Regelbetrieb, falls die Zahlen es verlangen.

**Begründung.** Eine Poststelle erfasst Größenordnungen von einigen Dutzend bis
wenigen hundert Sendungen am Tag. Das ist für SQLite unauffällig. Eine Sicherung
ist eine Dateikopie. Die Schreibvorgänge laufen ohnehin nacheinander, weil die
Postbuchnummer fortlaufend sein muss.

**Preis.** Ein einzelner Serverprozess, kein verteilter Betrieb.

**Zurückzunehmen, wenn.** Mehrere Standorte gleichzeitig schreiben sollen oder
die Einrichtung eine zentrale Datenbank vorschreibt. Betroffen wäre nur
`postbuch/storage.py`.

---

## E05 · Kein Diktat in der ersten Fassung (17.09.2026)

> **Abgelöst durch E20 (04.12.2026).** Die Bedingung, an der E05 hing, ist
> entfallen: Chrome erkennt Sprache inzwischen auf dem Gerät, und die App kann
> das erzwingen.

**Entscheidung.** Die Beschreibung wird getippt. Die Spracherkennung des
Browsers wird **nicht** eingebunden.

**Begründung.** `SpeechRecognition` überträgt den Ton auf beiden Plattformen an
Dienste des Herstellers. Ein Postbuch mit dem Versprechen, die Verarbeitung
bleibe auf dem Gerät, darf das nicht heimlich tun. Whisper im Browser wäre
geräteintern möglich, ist aber auf älteren Tablets langsam und kostet weitere
40 bis 150 MB. Vor dieser Investition sollte erst gemessen werden, ob Tippen für
einen kurzen Freitext überhaupt ein Engpass ist.

**Hinweis für die Einführung.** Auch die Diktierfunktion der Gerätetastatur ist
nicht zuverlässig cloudfrei. Wer sie benutzt, sollte das wissen. Die Schulung
muss diesen Punkt ansprechen.

**Zurückzunehmen, wenn.** Der Praxistest zeigt, dass die Beschreibung
regelmäßig lang ausfällt. Dann Whisper geräteintern prüfen, mit Messung.

---

## E06 · Regeln statt Sprachmodell für die Adresszerlegung (17.09.2026)

**Entscheidung.** `web/js/adressen.js` zerlegt erkannten Text nach Regeln.

**Begründung.** Deutsche Anschriften sind stark genormt: fünfstellige
Postleitzahl, Straße mit Hausnummer darüber, Organisation und Person darüber.
Eine Regel lässt sich prüfen, begründen und berichtigen. Ein Sprachmodell füllt
Lücken mit Plausiblem – im Postbuch wäre das eine erfundene Angabe in einem
Nachweisdokument.

**Preis.** Ungewöhnliche Formen fallen durch. Sie bleiben dann leer, was die
richtige Reaktion ist.

**Zurückzunehmen, wenn.** Ein gemessener Anteil unerkannter Anschriften das
rechtfertigt – und auch dann nur so, dass das Modell ausschließlich vorhandene
Textstellen Feldern zuordnet, ohne eigene Formulierungen.

---

## E07 · Anmeldung über den vorgelagerten Webserver (17.09.2026)

**Entscheidung.** Die Anwendung führt keine eigene Benutzerverwaltung. Sie
übernimmt die Kennung aus einem Kopffeld, das der vorgelagerte Webserver setzt
(Shibboleth, Kerberos, mod_auth_openidc).

**Begründung.** Die Universität hat eine Anmeldung. Eine zweite zu bauen hieße,
Passwörter zu verwalten – das ist die riskanteste Stelle jeder Anwendung, und
hier ist sie vermeidbar.

**Preis.** Die Anwendung ist ohne richtig eingerichteten Webserver nicht sicher.
`docs/BETRIEB.md` beschreibt, was der Webserver leisten muss; das Kopffeld muss
er bei Anfragen von außen **überschreiben**, sonst ist es fälschbar.

---

## E08 · Storno statt Löschen (17.09.2026)

**Entscheidung.** Einträge werden nie gelöscht, sondern mit Begründung
storniert. Revisionen sichern Datenbankauslöser gegen `UPDATE` und `DELETE`.

**Begründung.** Ein Postbuch ist ein Nachweis. Eine Lücke darin ist schlimmer
als ein falscher, aber berichtigter Eintrag.

**Offen.** Ob das den Anforderungen an Revisionssicherheit genügt, entscheidet
nicht die Technik. Aufbewahrungsfristen und Löschkonzept sind mit Archiv,
Datenschutz und Justiziariat zu klären. Eine Änderungshistorie allein ist keine
Revisionssicherheit.

---

## E09 · Zuschnitt vor der Erkennung (18.09.2026)

**Entscheidung.** Zwischen Aufnahme und Erkennung liegt ein Rahmen, den die
erfassende Person auf das Anschriftenfeld zieht. Erkannt wird nur der Ausschnitt.

**Begründung.** An einem echten Paketetikett gemessen:

| erkannter Bereich | Zuversicht | Dauer |
|---|---|---|
| ganzes Etikett | 28 % | 4144 ms |
| Etikett ohne Rand | 45 % | 1691 ms |
| nur der Adressblock | **62 %** | **469 ms** |

Höhere Auflösung half nicht (1600/2400/3200 Pixel Kantenlänge ergaben 27–30 %),
der Ausschnitt half achtfach in der Zeit und verdoppelte die Zuversicht. Ein
Paketetikett trägt Frachtangaben, Strichcodes und Haftungstexte in zwei
Leserichtungen; alles davon ist für die Erkennung Störung. Kein Kunstgriff in
der Nachbearbeitung wiegt das auf.

**Preis.** Ein Handgriff mehr je Sendung. Er ersetzt aber das Berichtigen von
Feldern, die mit Unsinn gefüllt waren, und ist damit voraussichtlich schneller.
Der Erhebungsbogen des Pilotbetriebs misst das.

**Zurückzunehmen, wenn.** Der Pilotbetrieb zeigt, dass der Rahmen mehr Zeit
kostet als er spart – dann tritt eine automatische Feldsuche an seine Stelle, mit
dem Rahmen als Rückfall.

---

## E10 · Beschriftungen vor Anordnung, und nichts erfinden (18.09.2026)

**Entscheidung.** Trägt ein Bild Beschriftungen wie „Empfänger“ oder „Absender“,
bestimmen diese die Zuordnung; nur ohne sie gilt die Umschlagsregel (großer
Block = Empfänger, kleine Zeile darüber = Absender). Zeilen, die weder Name,
Organisation, Straße, Postleitzahl noch Ort sein können, werden verworfen und
gezählt, nicht eingetragen. War die Erkennung unsicher **und** ergibt das
Ergebnis keine vollständige Anschrift, bleibt jedes Feld leer und die Oberfläche
sagt das.

**Begründung.** Zuvor galt: „alles Übrige ist die Organisation“. Damit landete
auf einem Paketetikett der Frachtführer im Organisationsfeld und Strichcode-Reste
in der Anschrift. Die Zuversicht je Zeile hilft nicht weiter – gemessen trug
„DELISprint“ 61 %, der richtig gelesene Nachname 34 %. Nur die Form der Zeile
trägt.

**Preis.** Gelegentlich bleibt ein ungewöhnlich geschriebener Organisationsname
außen vor und muss getippt werden.

**Zurückzunehmen, wenn.** Nichts davon. Ein leeres Feld ist im Postbuch
richtig, ein falsch gefülltes ist ein Nachweisfehler.

---

## E11 · Die Beteiligten werden markiert, nicht erraten (21.09.2026)

**Entscheidung.** Nach der Aufnahme markiert die erfassende Person die Bereiche
selbst und sagt durch die Wahl der Seite, **was** dort steht: ein Rechteck für
den Empfänger, eines für den Absender. Jeder Bereich wird einzeln erkannt und
mit `parseAddress` zerlegt. Der Regelweg ist das Markieren; „Ganzes Bild“ bleibt
als Abkürzung, und dort gilt weiter die automatische Zuordnung nach E10.

**Begründung.** E09 und E10 haben die Erkennung messbar verbessert, im Praxistest
aber nicht überzeugt. Der Grund liegt in der Aufgabe selbst: die Maschine soll
aus einer Fläche gleichzeitig **lesen** und **deuten**, welche Zeile zu welcher
Seite gehört. Das Lesen ist schwer genug. Das Deuten kann der Mensch in einer
halben Sekunde und fehlerfrei — er sieht die Sendung ja in der Hand.

Damit fällt die ganze Zuordnungslogik als Fehlerquelle weg, und der zweite,
schon gemessene Gewinn kommt gratis dazu: ein markierter Adressblock ist eine
kleine Fläche, und kleine Flächen werden schnell und mit hoher Zuversicht
gelesen (62 % in 469 ms gegen 28 % in 4144 ms).

**Preis.** Ein bis zwei Wischbewegungen je Sendung. Dafür entfällt das
Berichtigen falsch zugeordneter Felder. Eine Markierung ist zudem eine Aussage
(„hier steht die Anschrift“), deshalb genügt in einem markierten Bereich ein
Anker — Postleitzahl oder Straße —, um zu übernehmen; ohne Markierung bleibt die
strengere Schwelle aus E10.

**Nicht gewählt.** Feldweises Markieren (Name, Organisation, Straße, PLZ/Ort
einzeln) wäre genauer und bräuchte keinen Parser mehr, verlangt aber vier bis
acht Rechtecke je Sendung. Im Takt einer Poststelle ist das zu langsam.

**Zurückzunehmen, wenn.** Der Pilotbetrieb zeigt, dass zwei Wischbewegungen je
Sendung mehr kosten als das Berichtigen. Dann wird erst automatisch versucht und
nur bei unsicherem Ergebnis zum Markieren aufgefordert — die Technik dafür liegt
bereits vollständig vor, es wäre eine Änderung im Ablauf, nicht im Kern.

---

## E12 · Am Arbeitsplatz zusätzlich die angeschlossene Kamera (21.09.2026)

**Entscheidung.** Neben dem Dateifeld mit `capture` gibt es einen zweiten
Aufnahmeweg über `getUserMedia`: Live-Bild, Geräteauswahl, Einzelbild abnehmen.
Der Knopf erscheint **nur**, wo der Browser den Zugriff kennt und der Kontext
sicher ist. Auf dem Telefon bleibt alles, wie es war.

**Begründung.** E01 hatte `getUserMedia` verworfen — zu Recht, für iOS im
Startbildschirm. Für den Arbeitsplatzrechner gilt das Argument nicht, und dort
steht ein Weg offen, den das Telefon nicht hat: eine feste Kamera über dem
Sortiertisch, ein iPhone über Continuity, eine Webcam. Sendung hinlegen,
abnehmen, Bereiche mit der Maus markieren — die Hände bleiben bei der Post,
statt ein Telefon zu halten. Für eine Poststelle könnte das der eigentliche
Arbeitsplatz sein; das Telefon ist dann für die Ausnahme da, nicht für den Takt.

**Der Kontext.** Kamerazugriff verlangt einen sicheren Kontext. `127.0.0.1` gilt
im Browser als sicher, auch ohne TLS — deshalb funktioniert der Weg schon beim
örtlichen Ausprobieren. Im Betrieb liegt die Anwendung ohnehin hinter TLS. Auf
einer Adresse wie `http://192.168.178.43:8000/` erscheint der Knopf **nicht**,
und das ist richtig so: dort wäre der Zugriff auch nicht erlaubt.

**Preis.** Ein zweiter Aufnahmeweg, der gepflegt werden will. Beide münden nach
wenigen Zeilen in denselben Ablauf — Markieren, Erkennen, Prüfen —, deshalb
bleibt der Zusatz klein.

**Offen.** Ob ein fester Kameraarbeitsplatz schneller ist als das Telefon in der
Hand, ist nicht gemessen. Der Pilotbetrieb kann beides mitführen: derselbe Weg
`E` im Messprotokoll, mit einer Bemerkung, womit aufgenommen wurde.

---

## E13 · Die Leserichtung wird gesucht, nicht vorausgesetzt (21.09.2026)

**Entscheidung.** Das Bild lässt sich mit **↻ Drehen** von Hand aufrichten;
Markierungen drehen sich mit. Zusätzlich sucht die Erkennung die Leserichtung
selbst: zuerst die eingestellte, und wenn das Ergebnis nicht trägt, die übrigen
drei Vierteldrehungen. Genommen wird die beste – gemessen an der Zuversicht und
daran, ob eine Anschrift herauskommt.

**Begründung.** Ein Umschlag liegt quer auf dem Tisch, und quer wird er
fotografiert. Die Texterkennung liest ausschließlich waagerechte Zeilen; steht
die Anschrift hochkant, deutet sie die Zeichen einzeln und liefert Buchstaben­salat
mit hoher Zuversicht. Kein Nachbearbeiten hilft dagegen – das Bild muss vorher
stehen. Die EXIF-Drehung aus E09 löst nur den halben Fall: sie richtet das Bild
so aus, wie die Kamera gehalten wurde, nicht so, wie die Sendung darin liegt. Im
Test war es sogar die EXIF-Drehung, die den quer fotografierten Umschlag erst
hochkant stellte.

**Preis.** Im ungünstigen Fall drei zusätzliche Durchgänge – auf einer markierten
Fläche je etwa eine halbe Sekunde, und nur dann, wenn es ohne sie schiefginge.
Der erste gefundene Winkel gilt für den nächsten Bereich als erster Versuch, ein
zweiter Bereich kostet also nichts extra.

**Ein Fehler, den nur das echte Foto zeigte.** Zuerst wurde die Suchdrehung auf
das **ganze Bild** angewandt und der Ausschnitt danach genommen – damit lag der
markierte Bereich bei jeder Drehung woanders auf der Sendung. Gelesen wurde mit
84 % Zuversicht, und es fehlte der halbe Adressblock. Richtig ist: erst
schneiden, dann drehen. Die erfundene Prüfvorlage hätte das nie gezeigt, weil
dort das ganze Bild markiert war.

**Mitgelernt.** Drei Dinge, an denen die Zerlegung an einer echten Sendung
scheiterte, sind behoben: „07743Jena“ ohne Leerzeichen, Einrichtungen im
Kompositum („Universitätsbibliothek“, „Landesverband“) und ein Satzzeichen, das
die Erkennung an den Zeilenanfang setzt. Das Anschriftenfeld behält außerdem die
Reihenfolge des Umschlags, statt nach Organisation und Person umzusortieren.

---

## E14 · Anschriften werden auf dem Gerät geprüft, nicht bei einem Kartendienst (21.09.2026)

**Entscheidung.** Die Anwendung prüft die Anschrift gegen eine mitgelieferte
Postleitzahl-Ort-Tabelle und bietet Vervollständigungen an. Sie fragt **keinen**
Kartendienst – weder Google noch das öffentliche Nominatim.

**Anlass.** Die Erkennung las „WE“, wo „WEIMAR“ stand. Die Postleitzahl daneben
ist fünfstellig, gut lesbar und eindeutig; sie weiß, wie der Ort heißt.

**Warum nicht online.** Zwei voneinander unabhängige Gründe:

1. **Datenschutz.** Eine Poststelle verarbeitet Anschriften Dritter. Jede
   Abfrage trüge Absender- und Empfängerdaten echter Post aus dem Haus und
   kippte damit die Zusage, auf der das Vorhaben steht: dass nichts das Gerät
   verlässt. Es bräuchte Rechtsgrundlage, Auftragsverarbeitungsvertrag und einen
   Eintrag im Verzeichnis der Verarbeitungstätigkeiten.
2. **Nutzungsbedingungen.** Die Nominatim-Richtlinie der OSM Foundation
   untersagt „systematic queries“ und Auto-Complete ausdrücklich, begrenzt auf
   eine Anfrage je Sekunde und verlangt für ernsthaften Bedarf einen eigenen
   Dienst. Eine Prüfung bei jeder Sendung ist genau dieser Fall.

**Quelle und Lizenz.** GeoNames-Postleitzahlen unter CC BY 4.0, abgeleitet mit
`werkzeuge/plz-tabelle.py` zu 9.041 Einträgen (186 KB). Die Namensnennung steht
in `web/daten/LIZENZ-plz.txt` und in der Fußzeile der Anwendung.

**Grenzen, die benannt sein wollen.**

* Geprüft werden **Postleitzahl und Ort**, nicht Straße und Hausnummer. Eine
  Straßenprüfung bräuchte einen um Größenordnungen größeren Datenbestand.
* Großempfänger-Postleitzahlen sind ausgelassen, weil im Datensatz dort ein
  Firmenname statt eines Ortes steht. Einzelne Dienststellen bleiben dennoch
  übrig. Deshalb schlägt die Oberfläche einen Ort nur vor, wenn das Gelesene ein
  **Anfang** des Tabellennamens ist oder gar kein Ort gelesen wurde – ein richtig
  gelesener Ort wird nie überschrieben.
* Bei **Widerspruch** wird zuerst geprüft, ob die **Zahl** verlesen wurde:
  liegt genau eine Abwandlung mit einer anderen Ziffer beim gelesenen Ort, wird
  sie angeboten (07.10.2026 ergänzt, nach einem Umschlag, dessen führende Null
  als Acht gelesen wurde). Ein Ortsname trägt viele Buchstaben und damit
  Redundanz, eine fünfstellige Zahl keine. Passen mehrere, werden sie benannt
  und nichts angeboten; passt keine, bleibt es bei der Feststellung des
  Widerspruchs, ohne Änderung.
* Die Tabelle veraltet. Sie lässt sich mit einem Aufruf neu erzeugen; das gehört
  in die Pflegeroutine der Einrichtung.

**Zurückzunehmen, wenn.** Die Einrichtung einen **eigenen** Geokodierdienst
betreibt und die Datenschutzfrage dafür geklärt ist. Dann träte er als zweite,
abschaltbare Quelle daneben – nie als Voraussetzung.

## E15 · Fremde Texterkennung als Vor-Erkennung über die Zwischenablage (08.10.2026)

**Entscheidung.** Bei Absender und Empfänger gibt es je einen Knopf
„📋 Text einfügen“. Er liest die Zwischenablage, verteilt den Text mit dem
vorhandenen Parser auf Name, Organisation und Anschrift und stößt dieselbe
Postleitzahlprüfung an wie ein erkanntes Foto. Verweigert der Browser das
Lesen, öffnet sich ein Feld zum Einfügen mit der Tastatur.

**Anlass.** Die Texterkennung der Fotos-App auf iPhone und Mac (Live Text) liest
Umschläge spürbar besser als Tesseract im Browser. Wer dort nur den Adressblock
markiert und kopiert, trifft zugleich die Zuordnung, die sonst das Markieren
auf dem Foto leistet. Über die gemeinsame Zwischenablage der Apple-Geräte
gelangt der Text vom Telefon an den Mac, ohne dass das Telefon die App
erreichen muss. Genau daran war der Einsatz am Telefon im Uni-WLAN gescheitert.

**Warum das mit E14 vereinbar ist.** Live Text arbeitet laut Apple auf dem
Gerät. Die gemeinsame Zwischenablage überträgt verschlüsselt zwischen den
Geräten derselben Apple-ID. Die App selbst schickt nichts nach außen. Ob
dienstliche Geräte diese Funktionen nutzen dürfen, entscheidet die IT der
Einrichtung. Verwaltete Geräte können sie abschalten, dann bleibt der Weg über
das Foto.

**Grenzen.** Eingefügter Text hat keinen Zuversichtswert. Er gilt wie ein
markierter Bereich, weil die Auswahl eine bewusste war. Gefüllte Felder werden
nicht überschrieben, das Erkannte wird wie bei der Fotoerkennung zur Übernahme
angeboten.

**Ganzes Etikett eingefügt (ergänzt am selben Tag).** Live Text liest
Paketetiketten spaltenweise und gedrehte Blöcke rückwärts. Enthält der Text
mehr als eine Postleitzahl, wird er deshalb nach Bausteinen zerlegt statt nach
Reihenfolge: die Anschrift des Frachtführers heraus, der Block an der
Beschriftung „Absender“ an den Absender, der Rest an den Empfänger. Ist die
andere Seite noch leer, wird sie gleich mit ausgefüllt.

**Zurückzunehmen, wenn.** Die eingebaute Erkennung im Pilotbetrieb gleichauf
liegt. Dann wäre der Knopf ein zweiter Weg ohne Mehrwert.

---

## E16 · Standardrolle „lesen“, Rollendatei verbindlich (03.12.2026)

**Entscheidung.** Wer in der Rollendatei nicht steht, darf lesen, nicht
erfassen. Die Vorgabe von `POSTBUCH_STANDARDROLLE` ist „lesen“. Eine in
`POSTBUCH_ROLLEN` genannte Datei, die fehlt, unlesbar ist oder eine unbekannte
Rolle enthält, bricht den Start ab.

**Anlass.** Prüfung nach OWASP (S05 in `docs/SICHERHEIT.md`). Bisher galt
„erfassen“ für alle Angemeldeten der Universität, und ein Tippfehler im Pfad
der Rollendatei fiel nicht auf, sondern gab allen die Standardrolle.
`docs/BETRIEB.md` empfahl „lesen“ bereits, die Vorgabe tat das Gegenteil.

**Preis.** Die Poststelle muss in der Rollendatei stehen, bevor sie erfassen
kann. Das ist eine Zeile je Person.

**Zurückzunehmen, wenn.** Der vorgelagerte Webserver ohnehin nur die
Poststelle durchlässt. Dann ist „erfassen“ als Vorgabe vertretbar, ausdrücklich
gesetzt über die Umgebungsvariable.

---

## E17 · Schreiben nur von der eigenen Seite (03.12.2026)

**Entscheidung.** Schreibende Anfragen an die Schnittstelle nehmen JSON nur mit
`Content-Type: application/json` an und werden abgewiesen, wenn der Browser
sie mit `Sec-Fetch-Site` als fremd kennzeichnet, auch als `same-site`. Seite
und Schnittstelle tragen eine Content-Security-Policy und lassen sich nicht
einbetten.

**Anlass.** Prüfung nach OWASP (S03, S13). Die Anmeldung hängt am Cookie des
Webservers. Ohne diese Riegel konnte jede Seite im Namen einer angemeldeten
Person Einträge anlegen. `same-site` genügt nicht, da unter derselben
Hochschuldomäne Seiten liegen, die nicht zur Anwendung gehören.

**Preis.** Ein Werkzeug, das die Schnittstelle unmittelbar anspricht, muss den
Inhaltstyp richtig setzen. Die Richtlinie der Seite muss mit jeder neuen Quelle
für Skripte, Bilder oder Verbindungen nachgezogen werden, im Webserver, im
Entwicklungsserver und im `<meta>` der Seite.

**Zurückzunehmen, wenn.** Nie ganz. Abzuwägen wäre nur eine Lockerung der
Richtlinie, etwa für eine zweite Erkennung, die WebAssembly anders lädt.

---

## E18 · Eine wiederholte Berichtigung gilt als bestätigt (03.12.2026)

**Entscheidung.** Trifft eine Berichtigung oder Stornierung auf eine Fassung,
die genau dieser Vorgang erzeugt hat (gleiche Person, gleiche Felder, gleiche
Begründung, unmittelbar folgende Fassung), antwortet der Server mit dem Stand,
nicht mit einem Konflikt.

**Anlass.** Chaos-Lauf (S08). Geht die Bestätigung auf dem Rückweg verloren,
sendet das Gerät denselben Vorgang erneut. Er meldete dann einen Konflikt mit
sich selbst und hing dauerhaft in der Warteschlange. Anlegen war bereits
wiederholungsfest, Berichtigen und Stornieren nicht.

**Preis.** Zwei Geräte derselben Person mit derselben Änderung zur selben Zeit
ergeben eine Fassung statt eines Konflikts. Das Ergebnis ist dasselbe.

**Zurückzunehmen, wenn.** Vorgänge eine eigene, dauerhaft gespeicherte
Kennung erhalten. Dann ist die Wiederholung an dieser Kennung erkennbar statt
am Inhalt.


---

## E19 · Testbetrieb auf einem Mac mit fester Kennung (03.12.2026)

**Entscheidung.** Für den mehrwöchigen Test mit Testsendungen läuft die App auf
einem einzelnen Mac unter gunicorn, mit `POSTBUCH_DEV_USER` und ohne
vorgelagerten Webserver. Der Server lauscht nur an `127.0.0.1`. Daten liegen
in `~/Postbuch-Test`, außerhalb jeder Synchronisation. Der Code ist eine Kopie
eines committeten Stands (`werkzeuge/testbetrieb/`, `docs/TESTBETRIEB-MAC.md`).

**Anlass.** Die App soll über Wochen so benutzt werden, wie die Poststelle sie
benutzen würde: installiert, ohne Netz startfähig, mit echten Abläufen, aber
ohne echte Postdaten. Ein Server mit Anmeldung steht dafür noch nicht bereit.

**Preis.** Keine Anmeldung und keine Verschlüsselung. Wer an diesem Mac
angemeldet ist, schreibt als die eingetragene Kennung. Deshalb nur
Testsendungen. Die feste Kennung widerspricht der Regel „nie im Betrieb“. Sie
gilt hier, weil kein anderes Gerät den Server erreicht. Seit E21 erreicht ihn
zusätzlich das eigene Telefon, über ein privates Netz und nicht aus dem
Internet.

**Zurückzunehmen, wenn.** Ein Server mit Anmeldung nach `docs/BETRIEB.md`
bereitsteht oder echte Postdaten erfasst werden sollen.

---

## E20 · Spracheingabe, ausschließlich auf dem Gerät (04.12.2026)

**Entscheidung.** Eine Sendung lässt sich einsprechen, als Ganzes oder je
Seite. Für die ganze Sendung werden die Felder ausdrücklich genannt:
„Eingang. Absender Musterverlag, Beispielweg 3, 99423 Weimar. Empfänger
Erwerbung. Art Paket. Inhalt Zeitschriften.“ Schlüsselwörter sind Eingang,
Ausgang, Absender, Empfänger, Art, Inhalt, Porto und PSP-Element. Bei
Absender und Empfänger gibt es zusätzlich je einen Knopf für diese Seite.
Das Gehörte geht denselben Weg wie eingefügter Text: Nur leere Felder werden
gefüllt, Abweichungen werden angeboten, die Postleitzahl wird geprüft.

**Anlass.** Der Wunsch kam aus dem Testbetrieb. Der Weg über Foto und Markieren
ist bei kleiner Schrift und mit der Kamera eines Mac unzuverlässig (Befunde 31
und 33). Wiederkehrende Namen wie Stellen im Haus und Lieferanten sind schneller
gesagt als fotografiert, markiert und geprüft.

**Warum das mit E05 und E14 vereinbar ist.** Chrome bietet ab Fassung 139 eine
Spracherkennung auf dem Gerät an (`processLocally`, dazu `available()` und
`install()`). Die App verlangt sie ausdrücklich. Kennt der Browser sie nicht,
erscheint kein Sprechknopf, ein Ausweichen auf die Server des Herstellers gibt
es nicht. Einmalig geladen wird nur das deutsche Sprachpaket, der Ton verlässt
das Gerät nicht und wird nicht gespeichert. Die Permissions-Policy erlaubt das
Mikrofon nur der eigenen Seite.

**Regeln statt Sprachmodell (E06 gilt weiter).** Zugeordnet wird allein nach
den genannten Schlüsselwörtern. Was vor dem ersten Schlüsselwort steht, wird
nicht geraten, sondern als „nicht zugeordnet“ gemeldet. Ein bloßer Name ohne
Postleitzahl und Straße kommt ins Feld „Name“, die Kontaktvorschläge greifen
wie beim Tippen.

**Preis.**
* Nur Chrome und Edge ab Fassung 139. Safari auf dem iPhone bietet keine
  Erkennung auf dem Gerät an, dort gibt es keine Spracheingabe.
* Seltene Namen, Hausnummern und PSP-Elemente werden leicht verhört. Die
  Prüfhinweise aus Befund 31 und die Postleitzahlprüfung fangen einen Teil ab.
* Gesprochene Namen hört der Raum mit. Für vertrauliche Post gilt dasselbe wie
  beim Fotografieren.

**Zurückzunehmen, wenn.** Der Praxistest zeigt, dass Sprechen nicht schneller
ist als Tippen (Weg „S“ im Messprotokoll), oder Chrome die Erkennung auf dem
Gerät wieder entfernt.

---

## E21 · Test-App auf dem Telefon über Tailscale (04.12.2026)

**Entscheidung.** Die Test-App aus E19 ist auf dem eigenen iPhone erreichbar,
über ein privates Netz mit Tailscale. `tailscale serve` reicht sie innerhalb
dieses Netzes unter einer HTTPS-Adresse mit gültigem Zertifikat weiter
(`https://<mac>.<tailnet>.ts.net/`). Der Server lauscht weiter nur an
`127.0.0.1`. Ein- und ausgeschaltet wird mit `werkzeuge/testbetrieb/telefon.sh`.

**Anlass.** Getestet werden muss auf dem Telefon. Im eduroam sehen sich Mac
und Telefon nicht, und das iPhone verlangt HTTPS, damit die App ohne Netz
startet und auf den Home-Bildschirm kommt. Ein Server der Einrichtung mit
Anmeldung (M2) steht bis zum Test in der Poststelle nicht bereit.

**Verworfen.**
* Hotspot des iPhone: geht ohne fremden Dienst, aber nur über HTTP, also ohne
  Start ohne Netz. Bleibt die Notlösung, falls Tailscale ausfällt.
* Die App ohne Server auf dem Telefon: Nummernkreis, Historie, Suche und
  Auswertung ein zweites Mal im Browser, Daten ohne Sicherung. Widerspricht
  E02.
* `tailscale funnel`: stellte die App ins offene Internet. Das Skript schaltet
  Funnel ab, falls er an ist.

**Preis.**
* Ein Konto bei Tailscale. Der Dienst kennt die verbundenen Geräte, nicht die
  Inhalte: Die Verbindung ist Ende zu Ende verschlüsselt, auch wenn sie über
  seine Vermittlungsrechner läuft. Die Adresse samt Name des Mac steht in
  einem öffentlichen Zertifikatsprotokoll.
* Die feste Kennung aus E19 gilt jetzt für jedes Gerät im eigenen Tailnet.
  Deshalb dürfen dort nur die eigenen Geräte sein, und es gilt weiter: nur
  Testsendungen.

**Zurückzunehmen, wenn.** Ein Server mit Anmeldung nach `docs/BETRIEB.md`
bereitsteht, ein fremdes Gerät ins Tailnet kommen soll oder echte Postdaten
erfasst werden sollen.


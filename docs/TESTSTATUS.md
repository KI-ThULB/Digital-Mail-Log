# Teststatus

Stand 04.12.2026.

## Ergebnis

| Prüfstrecke | Umfang | Ergebnis |
|---|---:|---|
| Fachkern (`tests/test_domain.py`) | 38 | bestanden |
| Speicherung (`tests/test_storage.py`) | 21 | bestanden |
| Schnittstelle (`tests/test_api.py`) | 25 | bestanden |
| Entwicklungsserver und Web-App für gunicorn (`tests/test_server.py`) | 9 | bestanden |
| Sicherheit nach OWASP (`tests/test_sicherheit.py`) | 36 | bestanden |
| Chaos: Server und Warteschlange im Browser (`tests/test_chaos.py`) | 3 | bestanden |
| Adressparser, Postleitzahlprüfung, Portokorpus, Bildvorbereitung, Sendungsdatum, Spracheingabe (`tests/js/`) | 92 | bestanden |
| Oberfläche im Browser (`tests/test_oberflaeche.py`) | 30 | bestanden |
| **Summe** | **254** | **bestanden** |
| Chaos-Lauf (`werkzeuge/chaos.py`), siehe unten | 10 Runden | ohne Befund |

Umgebung des Laufs: Linux, Python 3.13.18, Node 22.23.5, gunicorn 27.0.1,
Chromium über Playwright, Texterkennung tesseract.js 7.0.0 eingerichtet. Die
Bauumgebung prüft zusätzlich Python 3.11 und Node 20. Der Umfang vom
08.10.2026 (180 Prüfungen) lief damals auch auf macOS 26.5 mit Python 3.13.8
und Node 24.11.1 durch. Die neuen Prüfstrecken sind auf dem Mac noch nicht
gelaufen. Nachtrag 03.12.2026: Der Umfang von 230 Prüfungen und ein
Chaos-Lauf mit internem Server liefen auf macOS 27.2 mit Python 3.13.8,
Node 24.11.1 und gunicorn 27.0.1 durch. Nachtrag 04.12.2026: 254 Prüfungen
auf demselben Mac.

## Was dabei nachgewiesen wurde

**Geld.** Portobeträge werden in ganzzahligen Cent geführt; Fließkommazahlen
kommen nicht vor. „Leer“ und „0,00 €“ bleiben in Eingabe, Anzeige, Export und
Auswertung unterscheidbar. Tausendertrennzeichen werden abgewiesen, weil „1.000“
mehrdeutig ist. Fachkern und Web-App prüfen dieselben 28 Fälle aus
`tests/konformitaet/porto.json`.

**Kostenfelder.** Porto und PSP-Element sind beim Eingang unzulässig, auch mit
dem Wert 0. Beim Wechsel der Richtung werden sie entfernt – sichtbar gewarnt und
im Browser nachgewiesen; die früheren Werte bleiben in der Historie.

**PSP-Element.** Führende Nullen, Punkte und Bindestriche bleiben unverändert.
Steuerzeichen und mehrzeilige Eingaben werden abgewiesen.

**Historie.** Frühere Fassungen bleiben unverändert. Gesichert nicht nur durch
die Anwendungslogik, sondern durch Datenbankauslöser: `UPDATE` und `DELETE` auf
der Revisionstabelle werden von SQLite zurückgewiesen. Im Test unmittelbar an der
Datenbank geprüft.

**Gleichzeitiges Bearbeiten.** Eine Änderung auf veralteter Fassung wird mit 409
abgewiesen und liefert den aktuellen Stand mit. Stilles Überschreiben gibt es
nicht.

**Wiederholbare Übertragung.** Dieselbe Warteschlange zweimal gesendet erzeugt
keine Dubletten. Ein fehlerhafter Vorgang hält die übrigen nicht auf; jeder wird
einzeln mit `ok`, `conflict` oder `rejected` beantwortet.

**Nummernkreise.** Fortlaufend je Jahr und Richtung. Vier Threads mit je zehn
gleichzeitigen Erfassungen ergeben 40 eindeutige Nummern.

**Nebenläufigkeit.** Der Speicher ist aus mehreren Threads verwendbar – nötig,
weil ein WSGI-Server Anfragen nicht immer aus demselben Thread bedient. Dieser
Fehler war im Browserlauf aufgefallen und ist behoben.

**Sicherheit.** Geprüft nach OWASP Top 10:2025, Bericht in
`docs/SICHERHEIT.md`. Jeder der 18 Befunde ist behoben und als Test
festgehalten, unter anderem: keine Datei außerhalb der Fotoablage, kein
Überschreiben fremder Belegfotos, keine Schreibzugriffe von fremden Seiten,
keine Formeln im Export, Rollendatei verbindlich, Sicherheitskopffelder an
Seite und Schnittstelle.

**Verhalten unter Störungen.** Der Chaos-Lauf startet den Server wie im
Betrieb und lässt acht Geräte gleichzeitig gegen ihn arbeiten, mit
böswilligen Eingaben, wiederholten Übertragungen, abgebrochenen Verbindungen,
gesperrter Datenbank, ausgefallener Fotoablage und einem harten Absturz.
Danach gilt: jede bestätigte Erfassung genau einmal da, Historie unverändert,
Postbuchnummern lückenlos, Fotos mit passender Prüfsumme, Datenbank
unbeschädigt, kein Serverfehler. Ergebnis des abschließenden Laufs am Ende von
`docs/SICHERHEIT.md`. Im Browser kommt die Warteschlange gegen eine gestörte
Leitung genau einmal an, auch wenn Bestätigungen verloren gehen.

**Datum.** Das Sendungsdatum stammt vom Gerät, nicht aus UTC. Um 23:30 UTC ist in
Jena bereits der Folgetag; der Test hält genau diesen Fall fest.

**Adressauskunft des Entwicklungsservers.** Aus `ifconfig` (macOS) und
`ip -4 -o addr` (Linux) werden alle IPv4-Adressen samt Schnittstellennamen
gelesen und beschriftet: lokales Netz, Tunnel oder Sackgasse. Anlass waren zwei
verlorene Testläufe — bei aktivem VPN nannte der Server nur die Tunneladresse,
und im Hotspot eines IPv6-only-Mobilfunknetzes trug der Rechner die
Übersetzungsadresse 192.0.0.2, die kein anderes Gerät erreicht. Beides sieht in
`ifconfig` aus wie ein gewöhnliches Netz und wird jetzt benannt.

**Rechte.** Lesende Rollen können nicht schreiben, erfassende nicht verwalten.
Ohne Benutzerkennung vom vorgelagerten Webserver antwortet die Schnittstelle mit
401. Der Entwicklungsmodus ist als solcher erkennbar.

**Adresszerlegung.** Geprüft an erfundenen Vorlagen: vollständige
Geschäftsanschrift, Fensterumschlag mit Absenderzeile über dem Adressfeld,
Frankierzeilen und Sendungsnummern, Postfach, Auslandsanschrift mit Länderzeile,
Paketetikett ohne Person. Bei unleserlicher Vorlage bleiben die Felder **leer**
und die Zuversicht niedrig – es wird nichts erfunden.

**Paketetiketten.** Beschriftungen („Empfänger“, „Absender“, auch englisch und
ohne Umlaute) bestimmen die Zuordnung; ohne sie gilt die Umschlagsregel.
Frachtführer, Feldbeschriftungen wie „Referenz“ oder „Gewicht“, Haftungssätze
und Strichcode-Reste landen in **keinem** Feld. Reines Rauschen füllt nichts.
Nachgewiesen an einer erfundenen Vorlage, die der Bauform eines echten Etiketts
nachgebildet ist – im Textparser und zusätzlich am erzeugten Etikettenbild im
Browser.

**Durchlauf im Browser.** Erfassen, Wiederfinden über Mehrwortsuche, Berichtigen
mit Begründung, Entstehen der zweiten Fassung, Portosumme in der Liste,
Abweisung eines ungültigen Portobetrags. Auf einem Ansichtsfenster in
Telefongröße, ohne Fehler in der Browserkonsole.

**Markierte Bereiche.** Am erzeugten Etikettenbild im Browser: Absender- und
Empfängerbereich werden mit dem Zeiger gezogen, in beliebiger Reihenfolge, und
jeder Bereich einzeln erkannt. Die Angaben landen auf der Seite, die markiert
wurde — nicht auf der anderen —, mitmarkierte Beschriftungen („Empfänger:“)
landen in keinem Feld, und der Statustext benennt jede Seite einzeln. Geprüft ist
damit auch die Umrechnung von Anteilen in Bildpunkte.

**Verlesene Postleitzahl.** Passt die Zahl nicht zum Ort, liegt aber genau eine
Abwandlung mit einer anderen Ziffer richtig, wird **die Zahl** zur Berichtigung
angeboten statt des Ortes: „87749 Jena“ → „07749 Jena“. Sind mehrere
Abwandlungen möglich, werden sie benannt und nichts angeboten. Anlass war ein
echter Umschlag, auf dem die führende Null als Acht gelesen wurde — die Prüfung
bot daraufhin den Ort zu 87749 an, also die falsche Richtung.

**Gefüllte Felder.** Eine neue Erkennung überschreibt nichts, was schon dasteht
— eine Berichtigung von Hand darf nicht verloren gehen. Sie sagt es jetzt aber
und bietet die Übernahme an. Vorher meldete sie „übernommen“, während nichts
geschah; bei der Bearbeitung eines gespeicherten Eintrags lief damit jede
Erkennung folgenlos ins Leere.

**Rücksendezeile mit Trennern.** Die einzeilige Absenderangabe am oberen
Umschlagrand („Verein e.V. | Straße 4 | 01067 DRE .“) wird zerlegt, der
Buchstabensalat ringsum verworfen und ein alleinstehender Punkt am Zeilenende
als Papierrand erkannt.

**Absenderzeile am Brief.** An einem erzeugten Brief in der Auflösung einer
angeschlossenen Kamera wird die kleine, unterstrichene, leicht schief stehende
Absenderzeile markiert und im Browser gelesen. Der markierte Bereich wird
gerade gestellt und vergrößert, die Zeile an der Postleitzahl, an verlesenen
Trennzeichen und notfalls an der Hausnummer geteilt. Am echten Brief ist das
noch zu bestätigen.

**Schmale Streifen.** Ein bewusst schmal gezogener Rahmen — die Form eines quer
gedruckten Absenders am Rand — bleibt schmal; ein Antippen setzt weiterhin einen
Rahmen in Vorgabegröße. Am echten Umschlag gemessen: derselbe Absender vorher
18 % Zuversicht („EN A“), nachher 94 % („Kulturrat Thüringen e.V.“).

**Postleitzahl prüft den Ort.** Der gemeldete Fall „WE“ statt „WEIMAR“: die
Prüfung bietet „Weimar“ an, die Übernahme schreibt die Zeile neu, danach
verschwindet die Meldung. Eine stimmige Anschrift löst keine aus; ein
Widerspruch wird benannt, ohne etwas zu ändern. Umlaute und ihre Umschreibung
gelten als gleich („München“ / „Muenchen“). Geprüft wird gegen die mitgelieferte
Tabelle — **ohne jede Abfrage nach außen**.

**Absender ohne Anschrift.** Steht als Absender nur der Name des Hauses — quer
am Rand gedruckt, ohne Straße und Ort —, wird er übernommen statt verworfen.
Ohne erkannte Person bleibt das Namensfeld leer; früher wanderte die
Organisation ersatzweise hinein und stand dann dreifach da.

**Quer liegende Sendungen.** Am gedrehten Prüfumschlag: „↻ Drehen“ richtet Bild
**und** Markierungen auf (aus der Breite wird die Höhe), und ohne Zutun findet
die Erkennung die Leserichtung selbst. Am echten Foto nachgemessen — es liegt
nicht im Repository —: 85 % Zuversicht in 449 ms, Anschrift vollständig, Drehung
270° selbst gefunden.

**Angeschlossene Kamera.** Mit einer erzeugten Kamera von Chromium: Kamera
öffnen, Bild abnehmen, Markieren steht mit diesem Bild bereit, und die Kamera
ist danach wieder frei — das Lämpchen brennt nicht weiter. Mitgeprüft ist, dass
`127.0.0.1` im Browser als sicherer Kontext gilt; nur deshalb ist der Zugriff
ohne TLS überhaupt möglich.

**Texterkennung, örtlich.** Auf einem erzeugten Prüfumschlag: Tesseract mit
deutschen Sprachdaten, vollständig im Browser, **1,4 Sekunden**, Zuversicht 90 %.
Die Adressfelder wurden richtig befüllt, die Absenderzeile des Fensterumschlags
richtig **nicht** in die Anschrift übernommen. In der Bauumgebung wird dieser
Test übersprungen, weil die Bestandteile der Erkennung nicht im Repository
liegen.

## Was **nicht** geprüft ist

Diese Punkte entscheiden über die Eignung im Alltag und lassen sich in keiner
Bauumgebung beurteilen:

* **Erkennungsgüte an echter Post.** Der Prüfumschlag ist erzeugter, sauberer
  Druck. Fensterumschläge, Paketetiketten, Stempel, Knicke, schlechtes Licht und
  Handschrift sind etwas anderes. An einem einzelnen echten Paketetikett gemessen:
  ganzes Etikett 28 % Zuversicht in 4144 ms, nur der Adressblock 62 % in 469 ms.
  Ein Etikett ist keine Messreihe; der Pilotbetrieb muss das prüfen.
* **Das Markieren in der Hand der Poststelle.** Ob zwei Wischbewegungen je
  Sendung am Telefon schnell genug sitzen, ist am Gerät zu beurteilen, nicht im
  Browser auf einem Entwicklungsrechner. Im Test mit dem Zeiger gezogen — der
  Daumen auf Glas ist etwas anderes.
* **Dauer auf den tatsächlichen Geräten.** 1,4 Sekunden auf einem
  Entwicklungsrechner sagen nichts über ein vier Jahre altes iPad.
* **Kamera, Akku, Erwärmung** über einen Vormittag.
* **Die angeschlossene Kamera an echter Hardware.** Geprüft ist die Kette mit
  einem erzeugten Bild. Ob ein iPhone über Continuity, eine Webcam oder eine
  Kamera über dem Sortiertisch scharf genug und hell genug abbildet — und ob
  ein solcher Arbeitsplatz schneller ist als das Telefon in der Hand —, muss der
  Pilotbetrieb zeigen.
* **iOS im Startbildschirm.** Der Kamerazugriff über `getUserMedia` gilt dort
  als unzuverlässig. Die App vermeidet ihn und verwendet das Dateifeld mit
  `capture`; ob das auf den Geräten der ThULB durchgängig trägt, ist dort zu
  prüfen.
* **Dauerhaftigkeit des lokalen Speichers.** Die App bittet den Browser um eine
  Zusage und zeigt an, ob sie erteilt wurde. Das Verhalten bei knappem Speicher
  ist am Gerät zu beobachten.
* **Aktualität der Postleitzahltabelle.** Sie ist ein Abzug vom Erzeugungstag.
  Das Neuerzeugen ist ein Aufruf, gehört aber in die Pflegeroutine — geprüft ist
  nur, dass die Prüfung mit der vorhandenen Tabelle richtig urteilt.
* **Straße und Hausnummer** werden nicht geprüft. Dafür bräuchte es einen um
  Größenordnungen größeren Datenbestand.
* **Sicherung und Wiederherstellung.** Noch nicht geprobt.
* **Anmeldung.** Der Vorschaltserver ist beschrieben, aber nicht eingerichtet.
  Insbesondere ist nicht geprüft, ob das Kopffeld mit der Benutzerkennung von
  außen fälschbar wäre. Das ist der wichtigste Punkt vor dem Pilotbetrieb.

**Eine grüne Prüfstrecke ist keine Freigabe.** Vor der ersten echten Sendung
gelten die Punkte in `docs/BETRIEB.md`, Abschnitt 8.

## In diesem Durchgang gefundene und behobene Fehler

1. **Zwei Fachkerne liefen auseinander.** Python und Dart unterschieden sich
   bereits in Sendungsart, Vorgabewert, Form der Kennung und Filterumfang.
   Behoben: ein Fachkern, gemeinsamer Prüfkorpus.
2. **Unbekannte Kennung warf einen nackten `KeyError`.** Die Schnittstelle hätte
   damit 500 statt 404 gemeldet. Behoben: eigene Ausnahme `NotFound`.
3. **Volltextsuche verlangte die zusammenhängende Zeichenkette.** „Springer
   Brief“ fand „Brief von Springer“ nicht. Behoben: alle Suchwörter, Reihenfolge
   gleichgültig, Umlaute aufgelöst.
4. **Speicher war nicht threadfähig.** Fiel erst im Browserlauf auf, hätte im
   Betrieb hinter gunicorn jede zweite Anfrage getroffen. Behoben: eine
   Verbindung je Thread.
5. **Texterkennung lud ihre Bestandteile nicht.** Relative Pfade lösen sich im
   Web Worker gegen das Worker-Skript auf, nicht gegen die Seite; zudem war die
   falsche Fassung der Kernbibliothek festgeschrieben. Behoben, am laufenden
   Browser nachgewiesen.
6. **Postbuchnummer war nicht durchsuchbar.** Sie hängt am Eintrag, die Suche lief
   über die Fassung. Behoben.
7. **Detailansicht zeigte beim Nachladen den alten Stand.** Sah aus wie der
   aktuelle. Behoben: die Ansicht wird zuerst geleert.
8. **Drei Ansichten lagen übereinander.** Eine eigene `display`-Regel überstimmte
   das `hidden`-Attribut. In Abfragen auf Attribute unsichtbar, erst im
   ganzseitigen Bildschirmfoto zu sehen. Behoben, mit eigenem Test.
9. **Der Hauptadressblock landete stets beim Absender.** Auf einem Umschlag ist
   der große Block immer der Empfänger – bei eingehender Post stand damit die
   eigene Anschrift auf der falschen Seite. Der Browsertest hatte das falsche
   Verhalten festgeschrieben und wurde mitberichtigt.
10. **„Alles Übrige ist die Organisation“.** Diese Auffangregel im Parser war die
    unmittelbare Ursache dafür, dass auf einem echten Paketetikett Frachtangaben
    und Strichcode-Reste in den Adressfeldern standen. Entfernt: nicht
    zuzuordnende Zeilen werden verworfen und gezählt.
11. **Strichcode-Reste wurden als Straße gelesen.** „J U 8 1 k“ ergab die Straße
    „J U 8“, weil kurze Namen als Straßenname durchgingen. Behoben: ein
    Straßenname muss mindestens ein Wort mit drei Buchstaben enthalten.
12. **Die Drehung aus den EXIF-Angaben wurde nicht berücksichtigt.**
    `createImageBitmap` folgt ihr nicht überall; ein quer aufgenommenes
    Telefonfoto war damit für die Erkennung praktisch unlesbar. Behoben: das Bild
    wird über ein `<img>`-Element geladen.
13. **„Übernommen“, obwohl nichts übernommen wurde.** Gefüllte Felder werden von
    einer neuen Erkennung nicht überschrieben — richtig so, sonst wäre jede
    Berichtigung von Hand weg. Die Meldung sagte trotzdem „übernommen“. Bei der
    Bearbeitung eines gespeicherten Eintrags lief damit jede Erkennung folgenlos
    ins Leere, und der Fehler wurde bei der Erkennung gesucht, wo keiner war.
    Behoben: die Meldung benennt es, und das Erkannte wird zur Übernahme
    angeboten. **Nur am echten Bildschirm sichtbar geworden**, nicht in den
    Tests — dort war das Formular immer leer.
14. **Ein schmal gezogener Rahmen wurde verworfen.** Unterschritt **eine** Kante
    acht Prozent, galt der Zug als Antippen und wurde durch den großen
    Vorgaberahmen ersetzt — genau die Form eines quer gedruckten Absenders.
    Erkannt wurde dann der halbe Umschlag. Behoben: als Antippen gilt nur, was
    in **beiden** Richtungen unter zwei Prozent bleibt; dazu ein
    Sicherheitsrand um jeden markierten Bereich, weil ein um ein Prozent zu
    schmaler Rahmen die Buchstaben längs anschneidet.
15. **Ein hohes Foto ragte aus dem Bildschirm.** Über der Markierfläche ist
    Scrollen abgeschaltet — sonst ließe sich nicht markieren —, also war der
    obere Teil einer hochformatigen Sendung schlicht unerreichbar. Behoben: das
    Bild wird auf Fensterhöhe begrenzt. Aufgefallen im eigenen Prüflauf am
    echten Foto, nicht in den Tests: dort war das Prüfbild klein genug.
16. **Die Suchdrehung verschob den markierten Bereich.** Sie wurde auf das ganze
    Bild angewandt und der Ausschnitt danach genommen — bei jeder Drehung lag der
    markierte Bereich damit woanders auf der Sendung. Gelesen wurde mit 84 %
    Zuversicht, und es fehlte der halbe Adressblock. Behoben: erst schneiden,
    dann drehen. **Nur am echten Foto sichtbar geworden**; die erfundene Vorlage
    hatte das ganze Bild markiert und konnte den Fehler nicht zeigen.
17. **Postleitzahl und Ort verschwanden ohne Hinweis.** Las die Erkennung die
    führende Null als Buchstaben („O7749 Jena“) oder setzte Zahl und Ort auf
    zwei Zeilen, passte die Zeile auf kein Muster und wurde als unlesbar
    verworfen. Die Anschrift endete dann bei der Straße. Behoben: am
    Zeilenanfang werden die typischen Verwechslungen O/D/Q→0, I/l→1, S→5,
    B→8, Z→2 geglättet, sofern mindestens drei echte Ziffern dastehen, und eine
    alleinstehende Postleitzahl wird mit dem Ort in der Folgezeile verbunden.
    Was sich auch so nicht lesen lässt, bleibt unverändert in der Anschrift
    stehen, mit Hinweis. **Am echten Umschlag aufgefallen**, die Tests hatten
    nur saubere Postleitzahlen.
18. **Postleitzahl und Ort des Empfängers fehlten weiter, auch mit Live Text.**
    Die Ursache lag nicht in der Erkennung, sondern im Etikett. Auf dem
    DPD-Etikett steht die Postleitzahl des Empfängers groß und abgesetzt vom
    Block aus Name und Straße. Markiert man nur den Block, fehlt sie. Kopiert
    man das ganze Etikett, liefert die Fotos-App die Zeilen spaltenweise: Name
    und Straße oben, dazwischen der kopfstehende Absender rückwärts und die
    Anschrift des Depots, „DE-07749 Jena“ ganz am Ende. Behoben: Text mit
    mehreren Postleitzahlen wird nach Bausteinen sortiert. Die Anschrift des
    Frachtführers fällt heraus, der Block an „Absender“ geht an den Absender,
    der Rest an den Empfänger. Fehlt nach einer Erkennung die Postleitzahl zu
    einer Straße, sagt die App das. **Erst am Rohtext sichtbar geworden**, den
    der Nutzer in den Chat kopiert hat.
19. **Ein sauber markierter Absender blieb leer.** Bei einem Brief stand im
    markierten Absenderbereich nur die einzeilige Absenderangabe. Der Parser
    legte sie als Rücksendezeile des Fensterumschlags beiseite, was beim
    ganzen Umschlag richtig ist, und für die Anschrift blieb nichts übrig. Die
    Meldung lautete „nichts Sicheres gelesen“. Behoben: Text, der zu **einer**
    Seite gehört (markierter Bereich, Foto nur dieser Seite, eingefügter
    Text), wird mit `parseSeite` zerlegt. Findet sich keine Postleitzahlzeile,
    wird eine einzeilige Anschrift an Mittelpunkt, Gedankenstrich, Semikolon,
    Komma oder notfalls vor der Postleitzahl und der Hausnummer aufgeteilt.
    „Abs.:“ am Anfang fällt weg. Erkannt an den Hinweisen der App im
    Bildschirmfoto.
20. **Zwei Browsertests scheiterten auf dem Mac, nicht an der App.** Die
    Prüfbilder für Umschlag und Paketetikett suchten ihre Schrift nur unter
    Linux-Pfaden. Auf dem Mac griff die Ersatzschrift ohne Größenangabe, und
    alle Zeilen standen in rund zehn Pixeln da. Damit fehlte der
    Größenunterschied zwischen Absenderzeile und Empfängerblock, an dem die
    Zuordnung hängt, und das Etikett wurde gar nicht mehr gelesen. Behoben im
    Test: eine gemeinsame Schriftwahl kennt auch die Pfade von macOS und
    Windows und gibt der Ersatzschrift die verlangte Größe mit. Am Code der
    App hat sich nichts geändert. Erkannt beim vollständigen Testlauf auf dem
    Entwicklungsrechner.
21. **Die einzeilige Absenderangabe am Brief trug nicht verlässlich.** Die
    Behebung aus Befund 19 war nur über eingefügten Text geprüft. Nachgestellt
    an erzeugten Briefen mit markierter Absenderzeile zeigten sich drei
    Ursachen. Erstens die Schriftgröße: bei sieben bis elf Pixeln las die
    Erkennung Ziffern falsch („98423“ statt „99423“) oder nichts. Zweitens die
    Schräglage: schon bei anderthalb Grad wurde die unterstrichene Zeile
    doppelt gelesen. Drittens die Trennzeichen: der Mittelpunkt kam als „-“,
    „:“, „+“, „_“, an das nächste Wort geklebt oder gar nicht an, auch gemischt
    in einer Zeile, und die der Reihe nach probierte Trennerliste griff dann
    nicht. Behoben an beiden Enden. Ein markierter Bereich wird vor dem Lesen
    gerade gestellt und bei kleiner Schrift auf rund dreißig Pixel Zeilenhöhe
    vergrößert. Bleibt der Text danach leer, wird der Bereich unverändert
    gelesen. Die Zerlegung richtet sich nach dem Aufbau statt nach einer
    Trennerliste: erst an der Postleitzahl, dann an allem, was als
    Trennzeichen dasteht, und wo keines stand, an der Hausnummer. Sie steht
    an einer Stelle und gilt für den markierten Bereich, den eingefügten
    Text, die Rücksendezeile des ganzen Umschlags und den Block hinter
    „Absender“ auf einem Etikett. Eine doppelt gelesene Zeile ergibt eine
    Anschrift. Liegt die Rücksendezeile mit im markierten Empfängerbereich,
    bleibt sie außen vor. Gemessen an 36 erzeugten Briefen (770 bis 2640
    Pixel Breite, bis zwei Grad schief) stieg die Zahl der fehlerfrei
    zerlegten Absender von 20 auf 30. Die übrigen sechs liegen bei sieben bis
    elf Pixeln Schrifthöhe und enthalten einzelne verlesene Zeichen. Am
    echten Brief noch nicht bestätigt.
22. **Am Paketetikett fehlten Postleitzahl und Ort des Empfängers erneut.**
    Die Erklärung aus Befund 18 traf für dieses Etikett nicht zu. Am echten
    Foto zeigte sich: Postleitzahl und Ort stehen im selben Kasten wie Name
    und Straße, nur mit großem Zeilenabstand, und unmittelbar über der
    unteren Kastenlinie. Lagen beim großzügigen Markieren die untere Linie,
    die senkrechte Linie rechts und der Etikettenrand links mit im Rechteck,
    las die Erkennung genau diese Zeile als Buchstabensalat, und der Parser
    verwarf sie als unlesbar. Fehlte eine der drei Kanten, wurde die Zeile
    gelesen. Beim Absender liegt keine Linie unter der Zeile, deshalb kam er
    vollständig an. Behoben in der Bildvorbereitung: im gerade gestellten
    Bereich werden Linien übermalt, also durchgehend dunkle Läufe, die
    länger sind, als ein Schriftzeichen breit oder hoch sein kann. Das nimmt
    auch die Unterstreichung einer Absenderzeile heraus. **Nur am echten
    Foto sichtbar geworden**: ein erzeugtes Etikett mit denselben Linien las
    die Erkennung auch vorher richtig, der Browsertest dazu sichert deshalb
    nur ab, dass die Bereinigung nichts verschlechtert. Die Rechenschritte
    selbst sind an erzeugten Flächen geprüft. Am Foto durchgespielt mit
    verschieden großen Markierungen, in allen stehen Postleitzahl und Ort.
    Ein eigener Markierbereich nur für Postleitzahl und Ort war zwischendurch
    gebaut und ist wieder entfernt, weil er auf der Annahme aus Befund 18
    beruhte und die Bedienung ohne Anlass erweitert hätte.
23. **Die durchgestrichene Null des Etiketts wird als Acht gelesen.** Aus
    „DE-07749“ wurde je nach Ausschnitt „07749“, „87749“ oder „807749“. Das
    Lesen selbst ließ sich nicht verbessern. Die Prüfung gegen die
    Postleitzahltabelle fängt es auf: Sechs Ziffern vor einem Ort bleiben
    eine Postleitzahlzeile, und die Prüfung sucht die Zahl, die ohne eine der
    Ziffern zum Ort passt. Steht hinter dem richtigen Ort ein Rest aus ein,
    zwei Zeichen („Jena AM“, eine Spur der Kastenlinie), findet sie die Zahl
    trotzdem und bietet danach den Ort ohne den Rest an. Wie immer wird
    angeboten und nicht eingesetzt.
24. **Prüfung nach OWASP und Chaos-Lauf (03.12.2026).** Achtzehn Befunde,
    vollständig in `docs/SICHERHEIT.md`. Die gewichtigsten: Über die Kennung
    eines Belegfotos ließ sich außerhalb der Fotoablage schreiben und ein
    fremdes Belegfoto überschreiben (S01). Fremde Seiten konnten im Namen
    angemeldeter Personen Einträge anlegen (S03). Ein einzelner unerwartet
    gebauter Vorgang ließ die ganze Übertragung scheitern, und die Web-App
    blieb mit ihrer Warteschlange dauerhaft stecken (S07). Eine verlorene
    Bestätigung führte zu einem Konflikt mit sich selbst (S08). Der erste
    Chaos-Lauf zählte 561 Serverfehler, nach den Änderungen keinen. **Nur
    unter Störungen sichtbar geworden**: Keiner dieser Fehler zeigt sich bei
    gesunder Leitung und wohlgeformten Eingaben, deshalb fehlten sie in den
    bisherigen Tests.
25. **Export und Portosumme schnitten bei 1000 Einträgen still ab.** Beide
    lasen nur die erste Seite der Trefferliste. Mit mehr Sendungen war die
    Abrechnung zu niedrig, ohne dass es auffiel. Jetzt lesen beide alle
    Treffer seitenweise, in einer Lesetransaktion, damit eine gleichzeitig
    erfasste Sendung die Seiten nicht verschiebt. Nachgestellt mit 1203
    erfundenen Ausgängen, darunter storniert und ohne Porto: Die Portosumme
    der CSV-Datei stimmt mit der Portoauswertung überein. Vorher fehlten
    280,85 € in der Summe.
26. **Welche Fassung lief, war nicht zu sehen.** Für den mehrwöchigen
    Testbetrieb wichtig, um Rückmeldungen einer Fassung zuzuordnen. Die
    Fassung steht jetzt allein in `postbuch/__init__.py`, wird unter
    `/api/v1/session` gemeldet und steht in der Fußzeile. Der Service Worker
    ist als `sw.js?v=<Fassung>` registriert. Eine neue Fassung installiert
    ihn neu und räumt die Zwischenspeicher der alten ab. Ändert sich die
    Fassung, während die App offen ist, erscheint „Neue Fassung verfügbar –
    neu laden“. Neu geladen wird erst auf Knopfdruck, damit ein offenes
    Formular nicht verloren geht. Im Browser nachgestellt, indem die Fassung
    des Servers während des Tests wechselt. Nebenwirkung: Der Service Worker
    holt jetzt beim Installieren die Texterkennung mit, Chromium öffnet dafür
    mehr Verbindungen zugleich. Der Prüfserver der Browsertests bediente sie
    nacheinander, und in etwa einem von sechs Läufen wartete ein Test 30
    Sekunden vergeblich auf die Sitzung. Er arbeitet jetzt mit Threads wie
    gunicorn. Danach acht Läufe ohne Ausfall, in der halben Zeit. Die übrigen
    gelegentlichen Ausfälle im Gesamtlauf lagen an den Chaos-Tests, siehe
    Befund 30.
27. **Ein vertipptes Jahr im Sendungsdatum fiel erst in der Auswertung auf.**
    Liegt das Datum mehr als 30 Tage in der Zukunft oder mehr als ein Jahr
    zurück, steht jetzt ein Hinweis unter dem Feld. Gespeichert wird
    trotzdem, Nachträge und angekündigte Sendungen bleiben möglich.
28. **Nach einer Wiederherstellung blieb der Server der Test-App aus.**
    Beim ersten Durchspielen des Testbetriebs auf dem Mac
    (`docs/TESTBETRIEB-MAC.md`): `launchctl bootout` kehrt zurück, bevor der
    Dienst abgemeldet ist, das sofort folgende Anmelden scheiterte mit
    „Input/output error“. Die Skripte warten jetzt auf die Abmeldung und
    wiederholen das Anmelden. Danach durchgespielt: Sicherung,
    Wiederherstellung mit Belegfoto, Neustart nach hartem Beenden,
    Aktualisierung mit vorheriger Sicherung, Server ab- und wieder
    angemeldet bei offener App. Kein automatischer Test, weil er launchd
    und die Anmeldung am Mac braucht.
29. **Eine offene, nie benutzte Verbindung hielt den Entwicklungsserver
    an.** Er bediente Verbindungen nacheinander. Chrome öffnet Verbindungen
    auf Vorrat, und seit der Service Worker die Texterkennung beim
    Installieren mitholt, auch mehrere zugleich. Die Seite konnte dann bis
    zur Frist von 30 Sekunden stehen. Jetzt ein Thread je Verbindung wie
    unter gunicorn, die Frist bleibt. Nachgestellt in `tests/test_server.py`:
    Der alte Server antwortete neben einer offenen Verbindung binnen fünf
    Sekunden nicht, der neue sofort.
30. **Zwei Chaos-Tests scheiterten gelegentlich, ohne dass die App fehlte.**
    Der Browsertest der Warteschlange füllte sie manchmal, bevor die App ihre
    eigene Übertragung am Ende des Starts erledigt hatte. Die App leerte sie
    dann ungestört, und die Störungen griffen ins Leere. Der Test wartet jetzt
    auf die Anzeige der Warteschlange. Der kurze Chaos-Lauf verlangte eine
    Antwort 503 während der Datenbanksperre. Gesammelte Übertragungen melden
    die Sperre aber mit 200 und „retry“ je Vorgang, und welche Art Anfrage in
    die Sperrzeit fällt, hängt vom Zeitablauf ab. In etwa jedem sechsten Lauf
    kam keine 503 zustande. Der Lauf zählt jetzt auch die zurückgestellten
    Vorgänge, der Test verlangt eines von beiden. In zehn Läufen kamen
    zusammen mindestens fünf solcher Fälle zustande. Danach sechs Gesamtläufe
    ohne Ausfall.
31. **Eine verlesene Empfängeranschrift wurde ohne Hinweis übernommen.** Ein
    Brief im Fensterumschlag, mit der Frontkamera des Mac aufgenommen. Die
    Anschrift steht in Schreibmaschinenschrift, darüber eine Bezugszeile, eine
    Personalnummer und ganz oben klein die Absenderangabe. Gespeichert wurde
    als Empfänger nur „rn aße 14“ mit richtiger Postleitzahl und richtigem
    Ort, ohne Name. Das Kamerabild war nicht gespeichert. Mit einem
    iPhone-Foto desselben Briefs las die App den markierten Empfängerblock
    fehlerfrei, auch verkleinert auf 560 Pixel Breite und mit deutlicher
    Unschärfe. Bruchstücke wie gespeichert entstanden erst bei sehr starker
    Unschärfe. Vermutlich stellte die Frontkamera auf die kurze Entfernung
    nicht scharf, bestätigt ist das nicht. Behoben ist, was die App dabei
    falsch machte:
    - Eine Straße mit kleingeschriebenen Bruchstücken („rn aße“) wird jetzt
      als verlesen benannt. Fehlen nach einer Erkennung Name und
      Organisation, steht auch das unter der Anschrift. Geändert wird
      nichts.
    - War das ganze Fenster markiert, wurde die verlesene Absenderangabe in
      zwei von vier Lesungen zur Organisation des Empfängers. Zuoberst über
      weiteren Kopfzeilen und mit einem Straßenrest oder einer Postleitzahl
      bleibt sie jetzt außen vor.
    - Einzelne Zeichen vom Fensterrand fallen weg: vor der Postleitzahl
      („5 07749 Jena“ ergab gar keine), vor der Straße, als zweite Zahl hinter
      der Hausnummer und am Ende eines Namens. Ein einzelner Großbuchstabe
      hinter der Hausnummer („14 S“) bleibt, weil er ein Hausnummernzusatz
      sein kann.
    Nachgestellt mit erfundenen Anschriften im Aufbau der fünf echten
    Lesungen in `tests/js/adressen.test.mjs`, der Hinweis im Browser in
    `tests/test_oberflaeche.py`. Fassung 0.3.1.
32. **Die Meldung über eine neue Fassung kam am Mac nicht.** Nach der
    Aktualisierung der Test-App auf 0.3.1 blieb sie aus. Die App fragte nur
    nach, wenn ihr Fenster wieder sichtbar wurde, und stündlich. Ein Fenster,
    das neben dem Terminal sichtbar bleibt und nur wieder angeklickt wird,
    war die ganze Zeit sichtbar und löste nichts aus. Erst Minimieren und
    Wiederherstellen brachte die Meldung. Jetzt fragt die App auch beim
    Zurückholen in den Vordergrund nach. Außerdem war die Meldung als
    schmaler Streifen unter der Kopfleiste leicht zu übersehen. Sie steht
    jetzt als kräftig orangefarbener Balken in der ersten Zeile der
    mitlaufenden Kopfleiste und bleibt beim Scrollen sichtbar. Nachgestellt
    in `tests/test_oberflaeche.py`: neue Fassung auf dem Server, nur das
    Ereignis „Fenster im Vordergrund“, dann Lage oben über die ganze Breite,
    auch nach dem Scrollen. Fassung 0.3.2. Am 04.12.2026 in der Test-App
    bestätigt: Bei der Aktualisierung auf 0.3.3 erschien der Balken, als das
    App-Fenster nur angeklickt wurde.
33. **Die Absenderzeile eines Briefs war mit der Mac-Kamera nicht lesbar.**
    Derselbe Brief wie in Befund 31, erneut mit der Frontkamera aufgenommen,
    Empfänger und Absenderzeile getrennt markiert. Der Empfänger kam richtig,
    vom Absender nur Zeichen zu zweit und zu dritt, übernommen wurde nichts.
    Nachgestellt mit einem iPhone-Foto desselben Briefs, verkleinert auf
    1920, 1280 und 960 Pixel Breite: Die Zeile ist die kleinste Schrift auf
    dem Umschlag, direkt darüber liegt der dunkle Schatten des Fensterrands.
    Gelesen wurden je nach Größe Bruchstücke wie „Bezüge n Steigerstraße 24,
    9IUSO“ mit 13 bis 40 % Zuversicht. Dabei fiel zweierlei an der
    Aufbereitung auf: Die Linienentfernung hält den Schatten für eine Linie
    und übermalt mit ihm die Köpfe der Buchstaben. Und die Schätzung der
    Schrifthöhe zählt den Schatten mit (35 bis 49 statt rund 18 Pixel),
    deshalb wird die kleine Zeile nicht vergrößert. Beides wurde versuchsweise
    behoben, die Lesungen wurden dadurch aber nicht verlässlich besser, je
    nach Größe mal besser, mal schlechter. Die Versuche wurden verworfen: Sie
    wären auf ein Foto zugeschnitten und gefährdeten die Kastenlinien von
    Befund 22. Eine dreifache Vergrößerung eines engen Ausschnitts ohne
    Aufbereitung las mit 70 % Zuversicht „Abteilung Be —Steigerstraße 24,“,
    Postleitzahl und Ort fehlten auch dort. Für diesen Fall hilft eine
    bessere Kamera (iPhone als Kamera am Mac) oder Live Text, so steht es
    jetzt in der Handreichung.

    Behoben ist, dass der Rohtext in die Irre führte: Die gedrehten Lesungen
    der Drehungssuche lieferten Zeichensalat mit etwas höherer Zuversicht als
    die markierte Richtung und wurden gezeigt. Eine gedrehte Lesung ersetzt
    die markierte Richtung jetzt nur noch, wenn sie Postleitzahl, Straße,
    Name oder Organisation ergibt. Nachgestellt in
    `tests/js/bildvorbereitung.test.mjs`. Fassung 0.3.3.
34. **Spracheingabe auf dem Gerät (E20).** Neu, auf Wunsch aus dem
    Testbetrieb. Eine Sendung wird mit genannten Feldern eingesprochen oder je
    Seite. Geprüft in `tests/js/sprache.test.mjs` (Zuordnung nach
    Schlüsselwörtern, Beträge, Sendungsarten, einzeln gesprochene Ziffern,
    Name ohne Anschrift) und im Browser mit einer Attrappe der Erkennung, die
    festhält, dass die App Deutsch und `processLocally` verlangt. Dabei fielen
    zwei Dinge auf:
    - Das Chromium der Browsertests (Fassung 141, ohne Bildschirm) stürzt ab,
      sobald `available()` mit `processLocally` gerufen wird. Ein Browser mit
      diesem Fehler machte die App bei jedem Start unbenutzbar. Die App
      vermerkt deshalb vor der Prüfung, dass sie läuft. Steht der Vermerk beim
      nächsten Start noch da, gibt es für diese Browserfassung keine
      Spracheingabe. Im Chrome des Test-Mac lief die Prüfung ohne Absturz und
      meldete „downloadable“.
    - Ohne Eintrag im Service Worker hätte die neue Datei `js/sprache.js` den
      Start ohne Netz verhindert. Ein Test prüft jetzt, dass jedes Skript der
      Web-App dort steht.
    Die Permissions-Policy erlaubt das Mikrofon jetzt der eigenen Seite.
    Wie gut Chrome auf dem Gerät Deutsch hört, zeigt nur der Praxistest
    (Weg „S“ im Messprotokoll). Fassung 0.4.0.

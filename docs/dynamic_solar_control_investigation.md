# D2: Stationäre und dynamische Solarthermie mit lokaler Regelung

## Umfang und belastbare Aussage

Der auf Kundenwunsch reduzierte Zwischenstand erhält vier ausführbare Varianten
und wiederverwendbare Komponenten. Verglichen werden ein synthetischer
Sechsstundenfall und der **1.–7. Juli** des vorhandenen Tempelhof-TRY2015.
Keine Übergangswoche, Jahresrechnung, zusätzliche TES-Referenzanlage oder
Regleroptimierung. Produktionsruntime und Standardkonfiguration bleiben erhalten.
Arbeitsbasis: `62a6e3e`, Branch `develop/solar-operating-point-d2`.

Die Untersuchung prüft eine kleine gemeinsame Anlage mit unbegrenztem Empfänger.
Sie erlaubt eine Entscheidung über das weitere Vorgehen; sie ist keine
Ertragsprognose für das vollständige Solar-70-System.

## Varianten und gemeinsame Randbedingungen

| Variante | Physik | Lokale Regelung |
| --- | --- | --- |
| A | Vorhandener stationärer quadratischer Kollektor und Rohre | Unveränderte Produktions-Betriebspunktsuche mit Quick Wins |
| B | Dieselben stationären Modelle | Verbesserte Suche mit nachgewiesener Struktur der Zielfeasibilität; allgemeiner Rückfallpfad |
| C | Dieselben stationären Modelle | Abgetastete Vorsteuerung plus PI; eine physikalische Auswertung beim vorgegebenen Durchfluss |
| D | Ein Kollektorinventar und je drei gemischte Rohrvolumina | Derselbe abgetastete Regler; OFF, WARMUP, DELIVERY und Anfahrbypass |

Die gemeinsame YAML-Referenz enthält 100 m² Apertur, eta0=0,8,
a1=3 W/(m² K), a2=0,01 W/(m² K²), zwei 20-m-Rohre mit
0,3 W/(m K), angenommenen 40 mm Innendurchmesser und 0,01–2 kg/s Durchfluss.
D erhält 8000 J/(m² K) Kollektorkapazität einschließlich Fluid; jedes Rohr
enthält rund 25,1 Liter. Alle Inventare starten bei 40 °C.
Rücklauf 40 °C, Mindestlieferung 70 °C, stationäre Kollektorgrenze 120 °C.
Rohrumgebung ist die aktuelle Lufttemperatur, nicht die konstante Erdtemperatur
der Tempelhof-Produktionsparametrierung. Die Feldgröße bleibt auch in der
Wetterwoche 100 m²: Wetter und Orientierung stammen aus Tempelhof, die komplette
Anlage wird nicht nachgebildet. Wärmeträger ist Wasser mit konstantem cp=4180.

Gemeinsamer Regler: 75 s Abtastung, Sollreserve 5 K, Kp=0,002 kg/(s K),
Ki=0,000002 kg/(s² K), Einschalten ab 150 W/m², Ausschalten unter 100 W/m²,
2 K Startreserve der Lieferfreigabe. Keine fallbezogene Nachoptimierung.
Vorsteuerung schätzt Leistung aus der stationären mittleren Solltemperatur;
PI korrigiert die beobachtete Liefertemperatur. Die weiteren bereits angelegten
Strategien bleiben erhalten und werden nur funktional getestet.

C lässt bei unzureichender Liefertemperatur keine Wärme in den Empfänger.
Die tatsächliche Zirkulation stoppt dann, während der Pumpensollwert gehalten
bleibt. Es gibt keinen fiktiven stationären Aufwärmbypass. D zirkuliert dagegen
mit vorhandenem thermischem Inventar über den Bypass. Ein idealer physikalischer
Freigabezweig prüft tatsächliche Temperatur und Empfängerfreigabe auch zwischen
den Reglertakten. Dabei wird der Reglerzustand nicht verändert.

Für B wurde neben dem linearen Spezialfall ein beschränkter quadratischer
Suchpfad erhalten: Unter gemeinsamen Umgebungstemperaturen, nichtnegativem
Rücklaufhub und Verlustkoeffizienten ist das Leistungsresiduum an der geforderten
Liefergrenze streng konkav in `1/(m*cp)`. Damit ist seine zulässige Menge ein
Intervall. Dies ist **keine** vorausgesetzte globale Unimodalität der
Auslasstemperatur. Begrenzte Maximumsuche und Brent werden physikalisch
nachgeprüft; IAM, andere Umgebungskonstellationen, fremde Kennlinien und
Grenzfälle behalten die abgesicherte allgemeine Suche. Die Herleitung und
Gültigkeitsgrenzen stehen im [Schnittstellenvertrag](dynamic_solar_interfaces.md).
Die bereits bekannte innere zulässige Region wird von B in Regressionstests
gefunden. Eine neue umfassende Tempelhof-Fehlerhäufigkeitsanalyse entfällt.

## Messverfahren

Je Variante genau ein Parametersatz, maximal 30 beziehungsweise 75 s
**numerische** Schrittweite, unabhängig vom festen 75-s-Reglertakt. PathSim
RKBS32 integriert adaptiv mit absoluten/relativen Toleranzen 1e-7 in den
jeweiligen K/J-Kanälen. Ereignisse können kürzere akzeptierte Schritte erzeugen.
Drei frische, deterministische Wiederholungen im selben Prozess; Tabellen zeigen
den Median. Initialisierung der Anlage und Export liegen außerhalb der Zeit,
PathSim-Reset liegt innerhalb. Dies sind kurze Anlagenläufe und keine Prognose
der Gesamtlaufzeit mit Speicherkopplung.

Die synthetische Einstrahlung beträgt stündlich 0/300/800/450/200/0 W/m²,
Lufttemperatur 20 °C. Die Juliwoche liefert einen reproduzierbaren sommerlichen
Betriebsabschnitt mit Tag/Nacht und Wetterwechseln; sie wurde aus der bestehenden
Performance-Referenz übernommen, nicht nach einem Ertragsmaximum ausgewählt.
Die vorhandenen vorbereiteten Süddach-30°-Daten werden samt Metadaten/Prüfsummen
geprüft. Stündliche Bestrahlung bleibt über das physikalische Intervall konstant;
Lufttemperatur wird durch den vorhandenen Wetterprovider linear interpoliert.
Zeitkonvention: abstraktes Nichtschaltjahr, feste MEZ ohne Sommerzeit.

[Messdaten](dynamic_solar_control_measurements.json) enthalten Einzelzeiten,
Abhängigkeiten, Code-/Lock-/Konfigurationshashes und Eingangsprüfsummen, jedoch
keine privaten Wetterreihen. Kollektor-/Rohrzähler zählen physikalische Aufrufe,
bei D jeweils eine Auswertung des gesamten Rohres mit drei Zellen. Skalare
B-Targetresiduen sind keine physikalischen Kollektoraufrufe und werden getrennt
gezählt. Allgemeine Rückfallpfade berichten ihre eigene Suche; verworfene
zertifizierte Vorarbeit ist dort nicht vollständig in der Diagnostik enthalten.
Die tatsächliche Laufzeit enthält sie. Ein unabhängiger Kontrolllauf bestätigt
für B in der Juliwoche bei 75 s exakt 46451 Kollektor- und 92902 Rohraufrufe.
A wird im Benchmark vorübergehend instrumentiert; die Produktionsdatei
bleibt unverändert. Zähler umfassen abgelehnte Arbeit. Äußere TES-Residuals,
TES-Kopien und TES-Advances fallen in dieser reduzierten Anlage nicht an.

## Ergebnisse

Laufzeitmediane und Aufwand (K/R = Kollektor-/Rohraufrufe,
S/R = akzeptierte/abgelehnte Schritte):

| Fall | Variante | max. dt [s] | Zeit [s] | Lieferung [kWh] | K/R | S/R |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Synthetisch | A | 30 | 0.356 | 90.966 | 31680/67200 | 720/0 |
| Synthetisch | B | 30 | 0.955 | 90.966 | 2880/5760 | 720/0 |
| Synthetisch | C | 30 | 0.247 | 85.769 | 2593/5186 | 864/0 |
| Synthetisch | D | 30 | 0.492 | 60.767 | 5304/10608 | 1255/71 |
| Synthetisch | A | 75 | 0.116 | 90.966 | 12672/26880 | 288/0 |
| Synthetisch | B | 75 | 0.349 | 90.966 | 1152/2304 | 288/0 |
| Synthetisch | C | 75 | 0.078 | 85.769 | 1057/2114 | 288/0 |
| Synthetisch | D | 75 | 0.420 | 60.767 | 4700/9400 | 1061/114 |
| Juliwoche | A | 30 | 9.477 | 1753.723 | 591862/1245964 | 20288/52 |
| Juliwoche | B | 30 | 29.445 | 1753.723 | 91196/182392 | 20288/52 |
| Juliwoche | C | 30 | 14.536 | 1685.667 | 50041/100082 | 24252/66 |
| Juliwoche | D | 30 | 20.942 | 1249.460 | 103308/206616 | 25609/218 |
| Juliwoche | A | 75 | 5.871 | 1753.723 | 242659/511114 | 8228/66 |
| Juliwoche | B | 75 | 16.422 | 1753.723 | 46451/92902 | 8228/66 |
| Juliwoche | C | 75 | 5.007 | 1685.667 | 22321/44642 | 8115/57 |
| Juliwoche | D | 75 | 11.159 | 1249.460 | 58500/117000 | 13175/1450 |

Energieaufteilung bei 75 s Maximalschritt, alle Energien in kWh:

| Fall | Variante | Einstrahlung | Nutzbare Kollektorwärme¹ | Rohrverlust | Lieferung | ΔInventar |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Synthetisch | A | 175.000 | 92.653 | 1.687 | 90.966 | 0.000 |
| Synthetisch | B | 175.000 | 92.653 | 1.687 | 90.966 | 0.000 |
| Synthetisch | C | 175.000 | 87.553 | 1.784 | 85.769 | 0.000 |
| Synthetisch | D | 175.000 | 61.635 | 2.214 | 60.767 | -1.346 |
| Juliwoche | A | 3385.543 | 1778.885 | 25.162 | 1753.723 | 0.000 |
| Juliwoche | B | 3385.543 | 1778.885 | 25.162 | 1753.723 | 0.000 |
| Juliwoche | C | 3385.543 | 1712.503 | 26.836 | 1685.667 | 0.000 |
| Juliwoche | D | 3385.543 | 1286.814 | 44.199 | 1249.460 | -6.844 |

¹ A–C: tatsächlich entnommene Kollektorwärme. D: optische Aufnahme minus
signierte Kollektorverluste, vor Rohrverlusten und Inventaränderung.
Die optische Restenergie von A–C enthält Verluste und nicht entnommene Wärme;
der ausgewiesene separate Kollektorverlustkanal null bedeutet dort keine
verlustfreie Anlage.

Die größte relative Lieferertragsänderung zwischen 30 und 75 s bleibt
in beiden Fällen unter **0,00001 %**.

Alle Bilanzen bestehen unverändert `1e-3 J + 1e-8 * Energiegröße`;
der größte absolute Bilanzrest beträgt 0.000162 J
und höchstens 1.66e-06 des jeweiligen Grenzwerts.
Die Quellen-, Rohr- und Empfängerenergien werden mit denselben RK-Stufen wie
die Temperaturen integriert; die Inventaränderung wird unabhängig daraus
berechnet. Das ist Energieerhaltung, kein Nachweis physikalischer Modelltreue.
Alle positiven physikalischen Lieferauswertungen bestehen die strikte
Temperatur-/Freigabeprüfung. Gleicher Ein- und Ausstrom erhält die Masse.

Im synthetischen 75-s-Lauf erfordern A/B jeweils inverse Residualarbeit
(A: 8832 skalare Residualauswertungen, B: 59136 Targetauswertungen); C/D
benötigen keine innere inverse Suche. In der Juliwoche laufen C/D jeweils
8065 Reglertakte einschließlich Initial-/Endereignis, unabhängig von gewöhnlichen
physikalischen Auswertungen. Der Aufwand der Maximumsuche erklärt, warum B
trotz deutlich weniger Kollektoraufrufen langsamer bleibt.

Bei D liegen die kleinsten akzeptierten Schritte in diesen Läufen bei etwa
5–7 ms. In A–C treten an diskreten Freigaben/Ereignissen vereinzelt Schritte
bis in den Nanosekundenbereich auf; das ist keine sinnvolle physikalische
Auflösungsanforderung. Die tatsächlichen Zeiten werden unverändert aufgezeichnet.
Die beiden maximalen Schrittweiten liefern nahezu gleiche Energiesummen,
ersetzen aber keine umfassende Konvergenzanalyse. D erreicht in der Juliwoche
maximal rund 90,7 °C; A–C besitzen kein thermisches Inventar.


## Grobe Einordnung der Differenz C–D

Im synthetischen Fall liefert C 85,769 kWh, D 60,767 kWh: D liegt um
25,002 kWh beziehungsweise 29,15 % darunter. Die optisch verfügbare Energie
beträgt bei beiden 140 kWh aus 175 kWh Einstrahlung.
C entnimmt davon 87,553 kWh als tatsächliche Kollektorwärme. Der Rest von
52,447 kWh enthält stationäre Kollektorverluste sowie nicht entnommene oder
abgeregelte Wärme; diese Anteile werden im stationären Modell nicht einzeln
integriert und dürfen nicht als reine Umgebungsverluste bezeichnet werden.
Nach 1,784 kWh Rohrverlust bleiben die genannten 85,769 kWh Lieferung.

D bilanziert 140 kWh Aufnahme, 78,365 kWh signierte Kollektorverluste,
2,214 kWh Rohrverluste und **−1,346 kWh Inventaränderung**.
Daraus folgen 60,767 kWh Lieferung. Von den Rohrverlusten entfallen
0,545 kWh auf Bypassbetrieb; sie sind bereits in 2,214 kWh enthalten.
Die Differenz entsteht überwiegend durch die unterschiedliche wirksame
Kollektorwärme, nicht durch eine versteckte Bilanzlücke. Die Inventarabnahme
stützt den dynamischen Ertrag sogar geringfügig.

Der dynamische Einzelknoten verwendet seine eigene Fluid-/Absorbertemperatur
für Verluste, die stationäre Prüfformel dagegen das arithmetische Mittel von
Ein- und Austritt. Trotz gleicher Koeffizienten sind deshalb auch die
stationären Grenzfälle der Modelle nicht identisch. Hinzu kommen Stillstands-,
Bypass- und Temperaturtransporteinflüsse. Die Ergebnisse erlauben keine
Aufteilung der Differenz auf alle Ursachen und keinen Schluss, dass reale
Trägheit generell 29 % Ertrag kostet. Eine umfassende Ursachenstudie ist nicht
Bestandteil dieses Abschlusses.

## Kurze Praxisrecherche

[IEA-SHC Task 55, Gölles/Unterberger, 2021](https://iea-shc.org/Data/Sites/1/publications/IEA-SHC-T55-B-D.3.1-FACT-SHEET-Control-of-Large-scale-solar-thermal-plants.pdf)
beschreibt für große Flachkollektorfelder die drehzahlgeregelte Vorlauftemperatur
und eine übliche Kombination aus statischer Einstrahlungsvorsteuerung und
integrierender Korrektur. Lange, durchflussabhängige Verweilzeiten erschweren
reine Temperaturregelung; Sensorposition und Rohrverluste sind relevant.
Dies stützt die Auswahl der einfachen Vorsteuerungs-PI-Kombination.
[RESOL DeltaSol BS/2, Pump speed control](https://www.resol.de/produktdokumente/48005401_DeltaSol_BS2_V2.monus.pdf)
dokumentiert Differenzschaltschwellen, Mindestpumpendrehzahl und stufenweise
Drehzahlanhebung bei wachsender Temperaturdifferenz. Die ebenfalls gesichteten
[SDH-Planungsunterlagen](https://www.solar-district-heating.eu/wp-content/uploads/2018/06/SDH-Guidelines_update_09.2017.pdf)
stützen die schnelle Reaktion einer Einstrahlungsmessung. Die Recherche wurde
mit diesen vorhandenen Quellen beendet. Der konkrete D2-Anfahrbypass ist eine
untersuchte einfache Anlagenannahme, keine nachgebaute Herstellersequenz.

## Empfehlung und Grenzen

Für die weitere Solar-70-Modellierung sollte **A vorerst Standard bleiben**.
A/B stimmen in diesen beiden Fällen im nutzbaren Ertrag praktisch überein.
C spart physikalische Auswertungen. Bei 75 s Maximalschritt ist C auch in der
Sommerwoche etwas schneller als A; bei 30 s ist C langsamer. Die vollständige
Laufzeit hängt auch von Ereignissen, Freigaben und der Ausführungsumgebung ab.
Die Einzelzeiten streuen sichtbar. Die Ausgangshypothese einer schnellen
abgetasteten stationären Regelung ist damit **für 75 s gestützt**, aber kein
allgemeiner Geschwindigkeitsvorteil nachgewiesen.

**C als optionalen Integrationskandidaten erhalten**: keine inverse Suche,
transparente Parameter und in der Sommerwoche nur etwa 3,9 % Ertragsabstand
zu A/B. Zuerst muss C in der tatsächlichen Empfänger-/Speicherkopplung mit
gehaltenem Befehl und strikter physikalischer Freigabe validiert werden. Diese
Kopplung wird hier nicht gebaut; der kleine Referenzlauf beweist keine
Jahresgenauigkeit. Aus dem Vorteil in diesen kurzen Anlagenläufen folgt
keine belastbare Wahl für Jahresläufe mit realer Speicherkopplung.

**B erhalten**, wenn eine stationäre Zielgrenzsuche benötigt wird oder der
bekannte innere Durchflussbereich relevant ist. Im vorliegenden Vergleich ist
B trotz weniger physikalischer Aufrufe langsamer als A: die zusätzliche
Feasibilitätsanalyse kostet Zeit. Korrektheit und Geschwindigkeit sind getrennt
zu bewerten. **D erhalten** für spätere Regler-, Start-/Stopp- und
Transportuntersuchungen. Vor einer Ertragsprognose müssen Verlustbezugstemperatur,
Kapazitäten und Sicherheitsbereich besser abgesichert werden. D hat keine
Übertemperaturabschaltung, Siededynamik oder Druckrechnung; A–C haben eine ideale
Quellenabregelung. Kein Parameter wurde an den Solites-Ertrag angepasst.

Die historische Abweichung gegenüber Solites wird durch diesen lokalen
Vergleich nicht aufgelöst. Anlagenumfang, Empfängerfreigaben, Rücklauftemperatur,
Kollektorflächen/-parameter und Referenzjahr bleiben andere Einflussgrößen;
die vorhandene Solar-70-Dokumentation bleibt dafür maßgeblich. Eine
Komplettmigration oder Jahresrechnung wurde bewusst nicht durchgeführt.

Die wiederverwendbaren Schnittstellen und Lifecycle-Grenzen sind
[auf Englisch dokumentiert](dynamic_solar_interfaces.md). Keine zukünftige
Framework-Architektur wird in diesem Zwischenstand weiter ausgearbeitet.

## Reproduktion und Qualitätsprüfung

```bash
uv run --locked python examples/dynamic_solar/reference.py \
  examples/dynamic_solar/reference.yaml --variant D
uv run --locked python scripts/benchmark_dynamic_solar.py \
  --weather /path/to/TRY2015_Jahr/weather.csv \
  --solar /path/to/TRY2015_Jahr/solar_south_30.csv \
  --repeats 3 --output results/dynamic-solar-repeat.json
uv run --locked --extra tes-1d pytest
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked enersyslab validate \
  examples/thermal_loop/scenarios/synthetic.yaml
uv run --locked enersyslab simulate \
  examples/thermal_loop/scenarios/synthetic.yaml --output /tmp/d2-loop
```

Abschlussprüfung: **1054 bestanden, 1 übersprungen**, einschließlich TES-1D;
der übersprungene Test benötigt das optionale Profiling-Paket `pyinstrument`.
Davon sind **59 neue D2-Tests**: physikalische Energiebilanzen einschließlich
Stillstand/Bypass, strikte Ladefreigabe, Reglerreinheit, Begrenzung/Anti-Windup,
Hysterese, deterministischer Reset, PathSim-Ereignisse und verworfene Schritte
sowie Vergleich der verbesserten Suche mit dem allgemeinen Suchpfad.
Ruff und Formatprüfung bestehen (149 Python-Dateien). Die YAML-Validierung,
die synthetische thermische Schleife und die bestehende Pelletkaskade bestehen
mit erfolgreichen Bilanzprüfungen. `git diff --check` besteht.

Der erste Gesamtlauf scheiterte ausschließlich an fehlenden lokalen
Wetterdateien im isolierten Worktree. Für den erfolgreichen Wiederholungslauf
wurden die bereits vorhandenen Dateien im ignorierten `data/`-Verzeichnis
verknüpft; keine Daten oder Verknüpfungen werden eingecheckt. Alle 16
Vergleichskonfigurationen mit je drei Wiederholungen schließen ihre Bilanzen;
Quell-, YAML- und Lockfile-Hashes stimmen mit dem gemessenen Stand überein.
Produktionsruntime, Standard-YAML, Abhängigkeiten und TES-1D bleiben unverändert.

# C2a: Modulare und effiziente numerische Ausführungsgruppen

Stand: 13.12.2026. Integrationsbasis `62a6e3e` aus Task 0;
Branch `develop/execution-groups`, Worktree `/tmp/enersyslab-c2a`.
Unabhängig von D2. Keine Änderung der Produktionsruntime, ihrer numerischen
Standardwerte, Konfiguration, Modellregistrierung oder Tempelhof-Anlage.

**Ergebnis: Die explizite Trennung logischer Komponenten und numerischer
Auswertung ist für den abgegrenzten Referenzfall tragfähig.** Die direkte Gruppe
entfernt einen wesentlichen Teil des nativen Schleifenaufwands. Auch eine Gruppe
mit bestehendem nichtlinearem Root-Solver reduziert den Aufwand. Zwei tatsächlich
thermisch gekoppelte TES-1D-Instanzen können mit einem gemeinsamen Residual und
einer gemeinsamen Akzeptanzbarriere betrieben werden. Das ist eine experimentelle
Grundlage für C2b, keine Freigabe zur Produktionsmigration.

## Ausgangslage und Umsetzung

Berücksichtigt wurden Architektur, C1-Lifecycle und Kopplungsverträge,
ThermalJunction-Untersuchung, TES-Kopplungsbericht, vorhandene Produktionskopplung
und deren Newton-Verfahren. C1 zeigte etwa Faktor 57 zwischen nativer Schleife
und kompakter Referenz. Diese historische Zahl wird nicht als neue Messung
übernommen: Alle C2a-Varianten und die kompakte Referenz werden erneut gemessen.

Die Implementierung bleibt unter `enersyslab.experiments`:

- `execution_groups`: `AlgebraicGroup` mit expliziten Callback-Verträgen für
  Residual und direkte Elimination; `HeaderCircuit` komponiert vorhandene
  physikalische Junctions und unabhängig austauschbare Temperaturkomponenten.
- `execution_pathsim`: wiederverwendbarer speicherloser `Function`-Adapter.
  Native Blöcke bleiben eine explizite Alternative. Der bestehende PathSim-Graph
  erkennt äußere Schleifen; native ODEs besitzen weiterhin die Integration.
- `interval_group`: geordnete Gruppe privater externer Kandidaten. Erst nach
  erfolgreicher gemeinsamer Vorbereitung aller Mitglieder erfolgt die reine
  Zustandszuweisung.
- Erweiterter C1-Intervallvertrag: gruppierte gehaltene Randbedingungen und
  geordnete Beobachtungs-/Austauschvektoren. Der vorhandene Coordinator schließt
  jetzt auch vier statt zwei Interface-Unbekannte. Zwischenkandidaten werden
  explizit verworfen; `buffer` verwirft auch einen noch ausstehenden Kandidaten.

Die Installation wird weiterhin explizit in Python wie bei C1 aufgebaut;
kein neuer allgemeiner YAML-Compiler wird vorweggenommen. Das bestehende
Produktions-YAML bleibt separat validiert und ausgeführt. Eine native
`Subsystem`-Verpackung allein würde die internen Schleifeniterationen erhalten;
für die gemeinsame algebraische Auswertung eignet sich hier eine einzelne
PathSim-Funktion. Es gibt keinen zweiten Scheduler, Integrator, generischen
numerischen Solver, Multirate-Betrieb oder automatische Graphpartitionierung.

## Referenzanlagen und physikalische Gleichungen

**Hydraulische C1-Anlage, 150 s:** zwei unabhängige Flussvorgaben c/d,
Speicherfluss q=c−d, zwei ThermalJunction-Header, Quelle mit 12 K Hub und
Verbraucherrücklauf `303.15 + 0.5*(T_supply−303.15)`.
Der 1-m³-Mischspeicher und die Energieintegrale bleiben native PathSim-ODEs.
Die fünf Betriebszweige wechseln an 30-s-Ereignissen. Verglichen werden einzelne
native Blöcke, modulare direkte Gruppe, modulare Root-Gruppe und die bestehende
kompakte C1-Referenz.

Quelle und Verbraucher verwenden in allen drei modularen Varianten dieselbe
Komponentenimplementierung. Auch die native Anlage akzeptiert dieselben
ersetzbaren Komponenten und Junctions. Direkte und Root-Auswertung überprüfen
beide die vorhandenen `two_header_storage`-/`ThermalJunction`-Gleichungen.
Die analytische Formel eliminiert die deklarierten affinen Koeffizienten;
sie implementiert kein zusätzliches physikalisches Mischmodell. Eine singuläre
Elimination scheitert explizit. Ein nichtaffiner Beispielverbraucher ist mit der
Root-Gruppe getestet; eine analytische Auswertung wird dafür nicht behauptet.
Die Root-API ist nichtlinear, das hydraulische C1-Referenzresidual selbst affin.

**Ein TES mit separaten Headern:** Das unveränderte ausführbare C1-Beispiel C
wird mit explizitem Einzelstep und iterativer Intervallkonsistenz wiederholt.
Die explizite Strategie bleibt auf die dort nachgewiesenen punktförmigen,
zusammenfallenden Anschlüsse, konstante Stoffwerte und tatsächlich genau einen
internen expliziten Schritt beschränkt. Keine automatische Rückfallstrategie.

**Zwei thermisch gekoppelte TES, 90 s:** Jeder Speicher besitzt sechs Schichten,
1 m³, 2 m Höhe, initial 60→30 °C, gleiche konstante Stoffwerte/Leitfähigkeit wie
C1 und keine Außenverluste. Jeder hat eigene obere/untere Header. Ein gemeinsam
vorgegebener Transferstrom entnimmt dem heißen Header von Speicher 1 und
speist Speicher 2; dessen kalter Laderücklauf schließt den Entladekreis von
Speicher 1. Die lokale Quelle lädt Speicher 1 mit 3 kg/s, der lokale Verbraucher
entlädt Speicher 2 mit 0,5 kg/s. Transfer 1/4/0 kg/s wechselt bei 30/60 s und
setzt sich bei 90 s auf den Anfangszweig zurück. Dadurch ändern beide Speicher
ihre Nettoflussrichtung. Eine Temperaturänderung in Speicher 2 verändert nachweislich
auch die private Antwort von Speicher 1; es sind keine unabhängigen Parallelfälle.

Vier Header-Temperaturen bilden einen gemeinsamen Residualvektor. Jede Auswertung
berechnet beide vollständigen privaten Intervallantworten vom selben akzeptierten
Zeitpunkt. Der Transfer erscheint in den Komponentenansprüchen einmal positiv und
einmal negativ; zusätzliche Prüfungen schließen jeden Speicher und jeden Kreis
separat. Das verhindert auch Fehler, die sich nur in der Gruppensumme aufheben.

## Transaktionsvertrag und Absicherung

`ExternalTES.prepare_commit` prüft Besitzer/Generation/Aktivität, endliche
Zeitpunkte, dt, alle Massen- und Enthalpieaustauschgrößen, positive endliche
Entnahmemittel und die innere Energiebilanz. Die vollständige Vorbereitung beider
Mitglieder findet vor jeder Übernahme statt. Erst danach führt `_install_commit`
reine Attributzuweisungen ohne Callback, weiteren Solver oder Validierung aus.
Eine gescheiterte Vorbereitung invalidiert die gesamte Transaktion.
Diese Atomarität gilt für die explizit auditierten Adapter im einzelnen
PathSim-Thread; Prozessabstürze, nebenläufige Zugriffe oder beliebige fremde
Commit-Callbacks sind nicht abgedeckt. Unbekannte Adapter werden abgewiesen.

Eine wichtige Regression betrifft scheinbar lesende Energieberechnungen:
`get_stored_energy` kann externe Modellcaches ändern. Die Akzeptanzprüfung führt
deshalb auch diese Berechnungen ausschließlich auf dem privaten Kandidatenmodell
aus. Fingerprints umfassen das komplette akzeptierte Modell samt Caches, Zustand
und kumulierten Energien. Fehler im zweiten Mitglied dürfen auch das erste
Mitglied nicht verändern.

Bilanzgrenzen bleiben `1e-3 J + 1e-8 * Energieskala`; Interface-Temperaturabschluss
höchstens 1e-10 K. Die Junctions behalten 1e-12 kg/s Massen- und 1e-7 W
Enthalpietoleranz. Unabhängige Einzelinterface-Prüfungen werden zusätzlich zur
Gruppenbilanz ausgeführt. Keine Bilanzkorrektur und keine Abschwächung der Gates.

Regressionen prüfen unter anderem private Kandidaten ohne gemeinsame Arrays oder
Modelle, deterministische Wiederholung, Reset, Betriebspunktwechsel nach Verwerfen,
keine Advances in `update`, nur eine physikalische Fortschreibung je akzeptiertem
Intervall, fremde/verbrauchte/veraltete Tokens, defekte zweite Mitglieder und
gleiche entgegengesetzte Port- beziehungsweise Interfacefehler. Ein ungeeigneter
zweiter expliziter Einzelstep verwirft auch den bereits berechneten ersten Trial.

## Messungen

Die [archivierte Messdatei](execution_groups_measurements.json) enthält alle
Laufzeiten, Quell-/Lockhashes, Versionen, Spuren, akzeptierte Zeiten/dt,
Betriebswechsel, Bilanzfehler und Arbeitszähler. Drei serielle Wiederholungen im
selben Prozess; Median der Simulation einschließlich Reset, Diagnose und Gates,
ohne Imports, Aufbau und Dateiexport. Keine gleichzeitig gestarteten Benchmarks
oder Tests dieser Untersuchung. Zähler beziehen sich auf die erste Wiederholung. Auswertungen und
native Loop-Iterationen sind verschiedene Arbeitsmaße; jede Gruppenauswertung
prüft beide Header. Kleine Laufzeitunterschiede sind keine belastbare Prognose
für Jahresläufe.

| Hydraulik, 59 akzeptierte Intervalle | Median s | Algebraische Auswertungen | Native Loop-Iterationen | Absolute Interfaceenergie J |
| --- | ---: | ---: | ---: | ---: |
| Einzelne native Blöcke | 1.159337 | 27756 | 13878 | 3.57e-05 |
| Modulare direkte Gruppe | 0.027220 | 284 | 0 | 1.46e-08 |
| Modulare Root-Gruppe | 0.075005 | 2304 | 0 | 2.57e-08 |
| Kompakte C1-Referenz | 0.018998 | — | 0 | 2.68e-08 |

Direkte Gruppe: **Faktor 42.6 schneller** als die native Schleife;
Root-Gruppe: Faktor 15.5. Die direkte Gruppe benötigt noch Faktor
1.43 der kompakten Referenz; bezogen auf deren Laufzeit werden
99.3 % des nativen Mehrkostenanteils beseitigt. 284 gemeinsame
Auswertungen ersetzen 27.756 einzelne Headerauswertungen. Der Root-Pfad benötigt
2.304 Residualauswertungen für ebenfalls 284 Gruppenaufrufe. Der verbleibende
Aufwand besteht insbesondere aus Komponentenaufrufen, der unabhängigen
Junction-Prüfung und im Root-Fall Solveraufbau und mehrfacher Residualauswertung.

Alle Varianten treffen dieselben Schaltzeiten; die finalen Speichertemperaturen
weichen höchstens 3e-13 K ab. Die vollständige Temperaturtrajektorie wird zusätzlich
an den nativen Zeitpunkten verglichen (Testgrenze 1e-7 K bei interpolierten
adaptiven Gittern). Die größte native Inventarbilanzabweichung bleibt unter
1e-6 J, die absolute Interfaceenergie unter 4e-5 J. Alle Junction-Aufrufe prüfen
Masse und Enthalpie unabhängig.

| Ein TES, gleiche 150 Intervalle | Median s | Advances / vollständige Kopien |
| --- | ---: | ---: |
| explicit-single | 0.211751 | 150 / 150 |
| iterative | 0.460812 | 1242 / 1242 |

Die Einzelstep- und iterativen Profile stimmen auf dem gleichen Zeitgitter
überein. Das ist weiterhin eine begrenzte numerisch-geometrische Freigabe und
kein allgemeiner Ersatz für die iterative Kopplung.

| Zwei TES, 90 s | Median s | Gemeinsame Auswertungen | Advances / Kopien je TES | Akzeptierte Intervalle |
| --- | ---: | ---: | ---: | ---: |
| explicit-10 s | 0.066123 | 92 | 92 / 92 | 9 |
| explicit-5 s | 0.133477 | 187 | 187 / 187 | 18 |
| explicit-2.5 s | 0.264043 | 369 | 369 / 369 | 36 |
| explicit-1.25 s | 0.502901 | 752 | 752 / 752 | 72 |
| implicit-10 s | 0.065653 | 101 | 101 / 101 | 9 |
| implicit-5 s | 0.111515 | 187 | 187 / 187 | 18 |
| implicit-2.5 s | 0.253316 | 379 | 379 / 379 | 36 |
| implicit-1.25 s | 0.547279 | 771 | 771 / 771 | 72 |

Die akzeptierten internen Teilschritte beider Modelle zusammen betragen hier
18/36/72/144 für 10/5/2,5/1,25 s. Der 40-kg/s-Referenzvergleich prüft zusätzlich
echte explizite interne Unterteilung. Alle Massenfehler sind null. Der größte
Inventarfehler eines Mitglieds beträgt 1,21e-6 J, die größte akkumulierte absolute
Einzelinterfaceenergie 1,91e-8 J. Der größte konvergierte Temperaturresidualbetrag
beträgt 5,69e-14 K. Die archivierten Summenfehler ersetzen keine Einzelgates.

| Maximale finale Schichtabweichung zur 1,25-s-Referenz, K | 10 s | 5 s | 2,5 s |
| --- | ---: | ---: | ---: |
| explicit | 0.253477 | 0.106778 | 0.033351 |
| implicit | 0.169201 | 0.063250 | 0.019936 |

Die Fehler sinken bei Verfeinerung beider Verfahren. Die feine Lösung ist eine
numerische Referenz, keine exakte Lösung; explizite und implizite Zeitfehler sind
nicht identisch. Trotz praktisch geschlossener Bilanz kann ein 10-s-Intervall
hier rund 0,25 K Schichtfehler gegenüber dem feineren Lauf verursachen.

**Produktions-Newton-Referenz:** Acht Einintervallfälle (30 s, Transfer
0/1/4/40 kg/s, explizit und implizit) komponieren zwei vorhandene Vierportresiduen
und erben unverändert das bestehende gedämpfte Newton-Verfahren. Die maximalen
Schichtabweichungen zur gemeinsamen externen Gruppe betragen 5,69e-14 K.
Die archivierten Einzellaufzeiten sind nur diagnostische Einzelmessungen,
keine Dreiwiederholungsmediane. Die Produktionsreferenz benötigt je Mitglied
1–16 Modellkopien, die gemeinsame Root-Gruppe 10–17. Es gibt keinen universellen
TES-Geschwindigkeitsgewinn: Im bereits konsistenten expliziten Nulltransferfall
benötigt Newton nur einen Advance je Modell, die generische Root-Gruppe zehn.
Das verbietet die Schlussfolgerung, ein Root-Gruppenadapter sei stets effizienter
als die vorhandene spezielle Newton-Kopplung.

**Echte PathSim-Ablehnungen:** Der native Testtreiber erzwingt je zwei reale
LTE-Ablehnungen mit RKBS32 und ESDIRK32. Sämtliche Fingerprints und akzeptierten
Integrale bleiben dabei identisch; es gibt keinen erfundenen Reject-Rückgabewert.
RKBS32 akzeptiert anschließend 40, ESDIRK32 63 Intervalle bis 2 s; die
Arbeitszähler einschließlich verworfener Trials betragen 464 beziehungsweise
726 Advances je TES. Der implizite PathSim-Stageablauf verwendet den einmal
berechneten Intervallkandidaten mehrfach, ohne ihn erneut physikalisch
fortzuschreiben. Bekannte 30-s-Ereignisse treffen die akzeptierten Endpunkte;
Reset reproduziert Spuren und Zähler exakt.

## Grenzen und Empfehlung für C2b

Die direkte Eliminierung lohnt sich für explizit bekannte, geeignete algebraische
Teilsysteme. Ein allgemeiner Root-Solver ist ein wiederverwendbarer Mittelweg und
unterstützt auch nichtlineare austauschbare Komponenten. Native Blöcke bleiben
für einfache Pfade, geeignete Schleifen und dynamische Zustände sinnvoll.
Keine Strategie wird automatisch aus der Topologie abgeleitet.

Die gemeinsame externe Gruppe spart nicht automatisch TES-Kopien: Jede iterative
Residualauswertung benötigt weiterhin einen isolierten Advance je Speicher.
Eine echte vorbereitende Commit-Schnittstelle ist wichtiger als eine beliebige
Folge fremder `commit`-Aufrufe. Die volle Kopie ist bewusst konservativ;
C2a führt keine ungeprüfte Teilkopie oder gemeinsamen veränderlichen Cache ein.

Zeitliche Konvergenz bleibt eine eigenständige Voraussetzung. Die Temperaturfehler
des 10-s-Falls zeigen, warum Energieerhaltung allein keinen Kommunikationsschritt
rechtfertigt. PathSims LTE-Regler kennt keinen TES-Kommunikationsfehler. Die
explizite Einzelstep-Freigabe bleibt lokal und nachweispflichtig; die Referenz mit zwei Speichern verwendet ausdrücklich die gemeinsame iterative Strategie.

C2b sollte logische Komponenten-IDs und explizite numerische Gruppen getrennt
konfigurieren, eindeutige Zustands-/Flusseigentümer prüfen, stabile Interface-IDs,
Zeitsemantik und unabhängige Energieansprüche verlangen sowie jede externe
Prepare-/Install-Fähigkeit vor dem Lauf prüfen. Native Events müssen die gehaltenen
Betriebszweige begrenzen; Änderungen innerhalb eines Trials invalidieren dessen
Kandidaten. Der [englische Schnittstellenvorschlag](execution_groups_contract.md)
enthält die konkreten Gates. Andere Düsenhöhen, Stoffwert-/Flussänderungen,
Bodenmodelle und Produktions-Active-Sets benötigen zusätzliche Nachweise.

## Reproduktion und Gesamtvalidierung

```bash
uv sync --locked --extra tes-1d
uv run --locked python examples/execution_groups/reference.py
uv run --locked --extra tes-1d python examples/execution_groups/reference.py --coupled
uv run --locked --extra tes-1d python scripts/investigate_execution_groups.py \
  --output /tmp/execution-groups-repeat.json --repeats 3
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked pytest
uv run --locked enersyslab validate examples/thermal_loop/scenarios/synthetic.yaml
uv run --locked enersyslab simulate examples/thermal_loop/scenarios/synthetic.yaml \
  --output /tmp/execution-groups-thermal-loop
```

Für die Ausführung wurden `UV_CACHE_DIR=/tmp/uv-cache` und
`MPLCONFIGDIR=/tmp/mpl-c2a` verwendet. TES-1D wurde zuerst mit dem gesperrten Extra
installiert; `uv run --locked pytest` führt damit auch die optionalen TES-Tests aus.
Die bestehenden integrierten Tests benötigen weiterhin Git-ignorierte lokale
Wetterdateien. Sie wurden ausschließlich lokal aus dem Integrationsworktree
kopiert; neue Beispiele und Tests verwenden kleine synthetische Zustände und
keine privaten Daten. Diese bereits bestehende Einschränkung eines frischen
Checkouts wird nicht durch öffentliche Wetterkopien kaschiert.

Abschließende Prüfung: **1028 Tests bestanden, 1 übersprungen**, einschließlich
33 neuer C2a-Regressionen und aller installierten TES-1D-Tests. Drei bestehende
Warnungen betreffen ausschließlich das Plot-Downsampling. Ruff und vollständige
Formatprüfung bestanden. Die synthetische Thermal-Loop-YAML wurde validiert und
über ihren YAML-Einstieg ausgeführt; sämtliche Energiebilanzprüfungen bestanden.
Alle archivierten Quell-/Lockhashes stimmen mit dem final geprüften Stand überein.
Produktionsruntime und `uv.lock` sind unverändert. Kein Push oder Merge nach
`main`; D2 wurde nicht einbezogen.

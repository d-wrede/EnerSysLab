# C2d: Robuste und verhältnismäßige numerische Kopplung

**Ergebnis:** A und C absolvieren die vollständige C2c-Wetterwoche mit maximal
75 s. Für die geprüfte Zweiknotenanlage ist die vorhandene konservative
`explicit-single`-Strategie die einfachste hinreichend genaue Wahl. Die iterative
Kopplung bleibt Referenz und Alternative für andere Speicher und Zeitschritte.
Eine neue approximative Strategie, gelockerte Energiegates oder Energiekorrekturen
sind nicht erforderlich.

Basis: P1 `5388f78e87a2ec9144695bd7e85f7630674e75c9`, auf C2c `65b7c36`.
Branch `fix/modular-coupling-robustness`, Worktree `/tmp/enersyslab-c2d`.
Produktionsruntime und deren Konfiguration, physikalische Modelle, Controller,
Wetter und Anlagenparameter bleiben erhalten. Nur die numerische Headergruppe
der C2c-Vergleichsanlage erhält ausdrücklich `temperature_tolerance_k: 0.001`.
Kein Merge nach `main`, keine Tempelhof-Migration.

## Reparatur und numerische Einstellungen

Die [C2c-Fehlerdiagnose](solar_tes_c2c.md) wurde wiederverwendet. Erneute lokale
Auswertung der gespeicherten ursprünglichen Fehlerinputs, ohne deren Wetterzeilen
zu veröffentlichen:

| Variante | Ursprünglicher Residualbetrag K | Neuer Abschluss K | Größter Komponentenfehler W |
| --- | ---: | ---: | ---: |
| A | 2,359e-10 | 2,359e-10 | 3,115e-7 |
| C | 3,13724 | 1,535e-11 | 2,111e-8 |

0,001 K und 0,01 K liefern in diesen beiden Fällen dieselben Betriebspunkte.
0,001 K wird gewählt; eine weitere Lockerung hat keinen erkennbaren Nutzen.
SciPy löst weiterhin mit `xtol=1e-10`; die Engineering-Einstellung ist das
anschließende absolute Temperaturgate, kein vorzeitiger Solverabbruch.
Alle bestehenden Komponenten-, TES-internen, Intervall- und Gesamtenergiegates
bleiben bei ihren bisherigen Grenzen. Ein Temperaturabschluss allein reicht
weiterhin nicht zur Akzeptanz.

Validierte bisherige Headerlösungen dienen als numerische Startwerte; bei Bedarf
stehen drei feste alternative Startwerte bereit. Jeder Versuch prüft die aktuellen
Randbedingungen erneut. Numerische Startwerte sind kein physikalischer Zustand,
dürfen über verworfene Versuche bestehen bleiben und werden beim Reset gelöscht.

Die Lieferfreigabe wird aus dem Heizungszweig herausgenommen und nach dessen
Abschluss mit der ursprünglichen Mindestliefertemperatur, positivem Nutzwärmestrom
und Quellenmaximum geprüft. Ein erster Reparaturversuch ohne Zweigtrennung ließ A
bereits durchlaufen, C scheiterte später bei 289575 s erneut an der Freigabe.
Die getrennte Lösung behebt auch diesen Fall. Existiert kein aufgelöster zulässiger
Lieferbetrieb beim gehaltenen Fluss, schließt das ideale Solarventil; Verbraucher
und TES werden mit geschlossenem Solarzweig gelöst. Kein fiktives Warmup, keine
zusätzliche Flusssuche und kein Eintrag abgeregelter Wärme in den Speicher.
Dies berücksichtigt die Produktionsruntime-Erfahrung mit getrennten Betriebszweigen,
übernimmt aber keine anlagenspezifische Regelung.

Die lokale Zweigvorgabe wird auch bei Fehlern gelöscht. Externe Modellkopien,
physikalischer Zustand, Controller und akzeptierte Energiezähler bleiben an die
bisherige PathSim-Akzeptanz gebunden. Synthetische Regressionen reproduzieren die
beiden Fehlertypen sowie den späteren unzulässigen Lieferzweig einschließlich
Verwerfen und erneuter Auswertung ohne Zustandsfortschritt.

Optionales `temperature_tolerance_k` ist über die vorhandenen YAML-Ausführungsgruppen
wählbar, endlich und positiv. Ohne Angabe bleiben für beide Gruppen 1e-10 K
bestehen. Die äußere Intervallgruppe nutzt auch in C2d diese bisherige Grenze.
Die generische experimentelle Gruppe und die Produktionsdefaults werden nicht
global gelockert.

## Vollständige Wochenläufe

Unveränderte C2c-Woche: 12.–19. Juli, festes MEZ, TRY2015, 38,303 kWh/m².
200 m² Kollektor, 100 m³ TES, sechs Schichten, identische A/C-Reglerparameter,
75-s-Abtastung und unveränderte vorbereitete Wetterreihe. Die Quelle und ihre
Einschränkungen sind in [C2c](solar_tes_c2c.md) beschrieben.
Alle folgenden Wochenläufe enden bei 604800 s mit 8064 akzeptierten Intervallen;
keiner hat verworfene PathSim-Schritte oder Lieferung unter 70 °C.

| Woche, Strategie | Laufzeit s | Solar nutzbar kWh | Verbraucher kWh | Fehlbedarf kWh | TES laden / entladen kWh | TES Ende kWh |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| A, iterativ/implizit | 62,017 | 2682,671 | 2248,099 | 271,901 | 1837,868 / 1403,296 | 6530,405 |
| C, iterativ/implizit | 65,541 | 2683,045 | 2249,791 | 270,209 | 1835,796 / 1402,542 | 6529,088 |
| A, explicit-single/explizit | 48,946 | 2682,659 | 2248,377 | 271,623 | 1837,883 / 1403,601 | 6530,115 |

Angefordert werden jeweils 2520 kWh. Die Verbraucherabgabe enthält anfängliches
TES-Inventar und ist kein Solarherkunftsnachweis. Nutzbarer Solarertrag ist die
Lieferung nach Rohrverlusten; bei A iterativ stehen 2779,254 kWh Kollektorwärme
96,583 kWh Rohrverlusten gegenüber. TES-Be-/Entladung zählt positive/negative
**tatsächliche Netto-Portenergie je Intervall**, keine Bruttoumströmung der Header.
Die Inventare verwenden das bestehende TES-1D-Energiereferenzniveau.

TES-Endtemperaturen oben/unten: A iterativ 61,748/54,529 °C,
C iterativ 61,773/54,521 °C, A explizit 61,739/54,530 °C.
Vollständige Profile, Temperaturbereiche, Energien und Arbeitszähler stehen in der
[Messdatei](modular_coupling_c2d_measurements.json).

| Woche | Äußere Residualauswertungen | Innere Headerresiduen | TES-Advances | Modellkopien |
| --- | ---: | ---: | ---: | ---: |
| A iterativ | 58163 | 1127419 | 66227 | 66227 |
| C iterativ | 58321 | 1164399 | 66385 | 66385 |
| A explicit-single | 56448 | 968976 | 8064 | 8064 |

Alle Arbeitszähler enthalten auch verworfene numerische Versuche. Die äußeren
Residualzähler schließen die abschließende Kandidatenauswertung aus;
`interval_evaluations` in der Messdatei enthält sie. Innere Zähler zählen die
Residualaufrufe der Headergruppe. Die explizite Strategie vermeidet TES-Advances
innerhalb der äußeren Suche, nicht die hydraulische Headerauswertung.
`curtailed_solves` ist ein Arbeitszähler über alle Auswertungen, keine Anzahl
akzeptierter Abregelungsintervalle. C hat 4131 solcher Auswertungen und 50325 s
gehaltenen Flusswunsch ohne Lieferung; A hat jeweils null.

A und C unterscheiden sich im nutzbaren Wochensolarertrag nur um 0,014 %,
bei der Verbraucherabgabe um 0,075 %. C ist in dieser Einzelmessung etwas
langsamer; ein relevanter Laufzeitvorteil des C-Reglers ist nicht belegt.
Keine Regleroptimierung oder allgemeine Rangfolge wird daraus abgeleitet.

## Vereinfachte Kopplung und Speichergröße

Die hydraulische Vermischung bleibt unmittelbar und wird weiterhin über
ThermalJunction berechnet. Davon getrennt verwendet `explicit-single` die zuletzt
akzeptierten Schichttemperaturen für das nächste zeitliche TES-Intervall.
Die **tatsächlichen** TES-Entnahmemittel und Portenergien werden nach dem privaten
Advance unabhängig geprüft. Bei explizitem Upwind und genau einem internen Schritt
passen die Entnahmen zur Anfangsschicht; das Verfahren ist im auditierten Adapter
konstruktiv konservativ. Es ersetzt Entnahmemittel nicht durch Endtemperaturen.

Für 100 m³ besitzt jede Schicht 69,67 MJ/K Wärmekapazität. Selbst beim maximalen
Lade-Nettofluss 1,6 kg/s werden in 75 s höchstens 0,72 % einer Schicht ausgetauscht;
bei reinem Verbraucherfluss 0,4 kg/s sind es 0,18 %. Der tatsächliche Fluss variiert
mit dem gehaltenen Reglerkommando. Diese kleinen Anteile motivieren die explizite
Prüfung; die Energiegates und Ergebnisvergleiche entscheiden über ihre Eignung.

| Vergleich mit impliziter iterativer Referenz | Solarabweichung % | Abgabeabweichung % | Größte Endprofilabweichung K | Laufzeit iterativ / explizit s |
| --- | ---: | ---: | ---: | ---: |
| 100 m³, erster vollständiger Tag | −0,01026 | +0,02937 | 0,00438 | 7,768 / 5,731 |
| 100 m³, vollständige Woche | −0,000435 | +0,01240 | 0,00822 | 62,017 / 48,946 |
| 10000 m³, erster vollständiger Tag | −0,000181 | +0,000327 | 0,00000825 | 7,866 / 5,849 |

Der erste Tag enthält Nacht, Solarstart, nutzbare Solarwärme und echte
Speicherbe-/entladung; er ist kein bloßer Nachtvergleich. Die saisonale Skalierung
ändert ausschließlich TES-Volumen auf 10000 m³ und Höhe auf 10 m; Schichtzahl,
Anfangsprofil, Kollektor, Wetter und Regler bleiben erhalten. Pro Schicht gelten
dann 6,967 GJ/K und maximal 0,0072 % ausgetauschter Volumenanteil je 75 s.
Die beiden Verfahren liefern dort 73,289 kWh Solarwärme und rund 359,397 kWh
Verbraucherwärme. Dies prüft die Kapazitätsskalierung, keine vollständige saisonale
Tempelhof-Anlage oder Jahresdynamik.

Explizite Kopplung **und** explizite TES-Integration werden mit iterativer Kopplung
und impliziter Integration verglichen. Die Unterschiede bewerten die praktische
Gesamtwahl; sie isolieren nicht den Zeitdiskretisierungsfehler eines einzelnen
Verfahrens. Wegen der bereits deutlich unter den Engineering-Zielen liegenden
Energie- und Temperaturunterschiede war für diese begrenzte Entscheidung kein
zusätzlicher feinerer Lauf erforderlich. Eine konvergierte kontinuierliche Lösung
oder validierte Jahresgenauigkeit wird daraus nicht behauptet.

## Getrennte Fehlerbudgets

| Woche | Schnittstellenfehler signiert J | Kumuliert absolut J | Absolut / Netto-TES-Durchsatz % | Gesamtinventarresiduum J |
| --- | ---: | ---: | ---: | ---: |
| A iterativ | −1,662e-5 | 4,095e-5 | 3,51e-13 | −0,00918 |
| C iterativ | −1,648e-5 | 4,213e-5 | 3,61e-13 | −0,00905 |
| A explicit-single | −1,778e-5 | 4,138e-5 | 3,55e-13 | +0,00192 |

Nenner ist die Summe der absoluten **Netto-TES-Intervallenergien**, bei A iterativ
3241,164 kWh. Brutto-Headerumlauf zählt nicht als Energiedurchsatz. Bei null
Durchsatz ist die relative Ausgabe `null`; absolute Fehler bleiben verfügbar.
Zusätzlich bleiben die kumulierten absoluten Fehler jeder einzelnen Komponenten-
identität erhalten. Gegenläufige Fehler können sich deshalb nicht im signierten
Gesamtsaldo verstecken. Alle Massenresiduen sind null.

Die maximalen algebraischen Wochenresiduen betragen 6,82e-12 K (A) und
6,59e-11 K (C); die Engineering-Grenze wird nicht ausgeschöpft. Das äußere
Intervallresiduum bleibt unter 1e-10 K. Komponenten-/Intervallenergiegates nutzen
weiterhin 1e-3 J + 1e-8 · Energieskala, TES-1D prüft sein Inventar unabhängig.
Das Gesamtinventarresiduum enthält auch aufsummierte interne numerische Rundung
und ist nicht mit dem Schnittstellenfehler gleichzusetzen; selbst die saisonale
Referenz bleibt bei rund −0,0425 J. Keine Bilanz wurde nachträglich korrigiert.

Die 0,5-%-Orientierung für künstliche Schnittstellenfehler wird sehr deutlich
unterschritten. Ebenso liegen die beobachteten Kennzahlenunterschiede deutlich
unter dem vorläufigen 1–2-%-Ziel und die Temperaturunterschiede unter 0,1 K.
Das begründet die begrenzte Verfahrenswahl, keine Modellvalidierung oder
Jahresgrenzwerte.

## Empfehlung, Reproduktion und Prüfstatus

Für diesen auditierten Adapter mit großen Schichtkapazitäten und 75 s wird
`explicit-single` bevorzugt: rund 21 % weniger Laufzeit im Wochenvergleich,
8,2-mal weniger TES-Advances und praktisch gleiche entscheidungsrelevante Energien.
Die Einsparung ist kleiner als die Advance-Reduktion, weil Header-, Regler-,
Aufzeichnungs- und PathSim-Arbeit bestehen bleiben. Eine reine Hochrechnung auf
365 Tage ergäbe etwa 43 statt 54 Minuten ohne Export/Audithistorien; das ist nur
eine Größenordnung für identische Arbeit pro Tag, kein Jahresbenchmark.

Kleine Puffer können große Schichtanteile pro Intervall austauschen und dürfen
nicht dieselbe Empfehlung übernehmen. `explicit-single` lehnt tatsächliche interne
Substeps oder implizite Integration ausdrücklich ab. Dann kleinere Intervalle
oder die erhaltene iterative Strategie wählen. Es gibt keine automatische
Solver-/Strategiewahl, keine TES-1D-Neuimplementierung und keine neue
Kopplungsarchitektur. Weitere Optimierung ist für die vorliegende Entscheidung
nicht erforderlich.

Reproduktion aus dem Worktree, mit unverändert vorhandenen privaten C2c-Wetterinputs
unter `results/c2d/inputs` (sonst mit dem bestehenden C2c-`prepare` neu erzeugen):

```bash
uv run --locked --extra tes-1d python scripts/compare_solar_tes.py run \
  --inputs results/c2d/inputs --output results/c2d/iterative_week.json \
  --repeats 1 --steps 75
uv run --locked --extra tes-1d python scripts/check_modular_coupling.py \
  --inputs results/c2d/inputs --output results/c2d/short.json --mode short
uv run --locked --extra tes-1d python scripts/check_modular_coupling.py \
  --inputs results/c2d/inputs --output results/c2d/explicit_week.json --mode week
uv run --locked --extra tes-1d python scripts/check_modular_coupling.py \
  --inputs results/c2d/inputs --output results/c2d/seasonal.json --mode seasonal
```

Laufzeiten sind einzelne `Runtime.run()`-Messungen einschließlich Reset, Erfassung
und aller Energiegates, ohne Laden/Aufbau/Export. Wie in C2c ist der quadratisch
wachsende vollständige Audithistorien-Fingerprint des Untersuchungsharness
abgeschaltet; die Default-CLI-Kosten können deshalb größer sein. Die gezielten
Rollbacktests behalten vollständige Zustandsprüfungen. Keine parallelen
Simulationen oder Tests während der Messungen. Quellenchecksummen, Paketversionen,
aufgelöste Einstellungen und numerisch äquivalente abschließende Änderungen an
Defaultabgrenzung/Formatierung sind in der Messdatei festgehalten. Keine Wetterzeilen
oder privaten Messdaten werden committed.

- Ruff und Formatprüfung erfolgreich.
- Vollständige Suite mit TES-1D: 1126 bestanden, ein optionaler Skip
  (`pyinstrument`), drei bestehende Plotbudget-Warnungen; neun neue Regressionen.
- Synthetische Thermal-Loop-YAML validiert und simuliert, Bilanzen OK.
- Alle fünf bestehenden modularen YAML-Beispiele über `simulate-modular`
  erfolgreich ausgeführt; Bilanzen OK.
- Wochenläufe und kurze Kopplungsvergleiche verwenden ausschließlich die bestehenden
  YAML-Loader/Builder, unveränderte Wetterinputs und unveränderte Regler.
- Lockfile und Abhängigkeiten unverändert. Lokale Logs unter
  `/tmp/enersyslab-c2d-pytest.log`; Wetter-/Laufdateien bleiben unter `results/c2d`.

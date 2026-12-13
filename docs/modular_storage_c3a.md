# C3a: Modulare Integration thermischer Speicher

Basis: `5b49c9164016a9023b87fe2c3ae572db8db3b382`.
Branch: `develop/modular-storage-c3a`, Worktree: `/tmp/enersyslab-c3a`.

## Ergebnis und Umfang

Die modulare Runtime kann die vorhandene TES-1D-Physik mit Zylinder oder
Pyramidenstumpf, konstanten Umgebungsverlusten, getrennten Deckel-/Seiten-/
Bodenverlusten und transientem Erdreich verwenden. Wasserprofile und skalare
oder schichtweise Erdreichprofile sind pro Speicher konfigurierbar.
`tes_1d_storage` ist dafür eine registrierte Ober-/Unterport-Sicht auf die
bestehende Schichtspeicherimplementierung, kein neues physikalisches Modell.
Der vorhandene kleine Schichtspeicher nutzt denselben Konstruktionspfad.

Die bisherige Konstruktion einschließlich `SurfaceAmbientLoss` wurde unverändert
nach `adapters/tes_factory.py` verschoben. Produktionsadapter und modularer
Intervalladapter verwenden diese gemeinsame, PathSim-unabhängige Konstruktion;
`PitGroundLoss` bleibt erhalten. Der bisherige verlustlose `tes_1d_two_port`,
Produktionsruntime, Standardkonfiguration, Solar-70-Dateien und Abhängigkeiten
behalten ihre bisherigen Einstellungen.

Die optionale Rolle `layout.buffer` ergänzt eine begrenzte Reihenschaltung im
Speicherzweig des bestehenden Zwei-Header-Kreises:

```text
hot.storage ↔ tes.upper … tes.lower ↔ buffer.upper … buffer.lower ↔ cold.storage
```

Alle Verbindungen stehen mit eindeutigen IDs im Pflanzen-YAML; die beiden
vorhandenen Mischknoten schließen Solar- und Verbraucherkreis. Der bestehende
Flussunterschied bestimmt den gemeinsamen Speicherfluss einschließlich
Richtungswechsel. Die Speicher besitzen unabhängige Größen und Eigenschaften,
jedoch keine unabhängig gerouteten Flüsse. Solar-70-Routing und allgemeine
hydraulische Netzberechnung sind nicht Gegenstand dieser Integration.

Die vorhandene gemeinsame C2a-`IntervalGroup` besitzt beide Speicher in der
Reihenfolge `[storage, buffer]`. Sie bereitet alle Zustandsübernahmen vor, bevor
sie einen Zustand installiert. Vier gekoppelte Intervalltemperaturen, jeder
Speicher-Nettoaustausch und die gemeinsame Verbindung werden separat geprüft.
Auch endliche Erdreichzustände und deren unabhängige Energiebilanz gehören zur
Akzeptanzprüfung. Gegenläufige Fehler können sich nicht durch Summation verbergen.
PathSim behält Zeit, Ereignisse, Verwerfung und Akzeptanz; Energiekorrekturen und
eine zusätzliche Simulationsengine wurden nicht eingeführt.

## YAML und numerische Empfehlung

Die Parameter von `tes_1d_storage` entsprechen `stratified_water_1d`, ergänzt um
`solver: explicit|implicit` mit Default `explicit`. Die vier Portpositionen müssen
an Ober-/Unterkante zusammenfallen. `initial_state.<id>` enthält Wasser- und
gegebenenfalls Erdreichtemperaturen. `storage_inputs.<id>` enthält konstante
Umgebungs- und gegebenenfalls Fernbodentemperaturen. Ein Erdreichprofil hat die
Form Wasserschichten × Bodenzellen. Die vorhandene RC-Zeitschrittgrenze wird vor
Ausführung geprüft. Wettergeführte Speicher-Randbedingungen bleiben hier eine
Einschränkung; das Solar-70-Wetterrouting ist noch nicht migriert.

Die Kopplungsstrategie gilt zunächst für die **gesamte** Intervallgruppe.
Gemischte Strategien würden einen geänderten gemeinsamen Residual- und
Fähigkeitsvertrag erfordern und werden für diesen begrenzten Arbeitsschritt
zurückgestellt. Die externe Integrationsmethode bleibt bei festen Verlusten
unabhängig pro Speicher konfigurierbar.

- **Großer PTES mit festen Verlusten:** `explicit-single` bevorzugt prüfen, wie
  in C2d. Zulässig sind ausschließlich explizite TES-Integration und tatsächlich
  ein interner Schritt je Mitglied und Versuch. Hydraulische Mischung bleibt
  unmittelbar; tatsächliche Entnahmemittel und Portenergien werden nachgerechnet.
- **Solar-70-PTES mit transientem Erdreich:** gemeinsame iterative Kopplung mit
  expliziter TES-Integration verwenden. `explicit-single` wird vor Ausführung
  zurückgewiesen; der feste-Verlust-Vergleich ist dafür kein Eignungsnachweis.
- **Kleiner Puffer:** gemeinsame iterative Kopplung bevorzugen, sobald reale
  Schichtvolumina, Durchfluss und Intervall interne TES-Substeps erfordern.
  Alternativ kann ein ausdrücklich kleineres Kommunikationsintervall die
  Single-Step-Bedingung erfüllen. Es gibt keine automatische Umschaltung.

Diese Regeln erhalten die C2d-Energiegates und Temperaturdefaults. Weder
Bilanztreue noch dieser kurze Vergleich belegen Jahresgenauigkeit.

## Gezielte Validierung

[Referenzanlage](../examples/modular_storage/coupled.yaml): synthetischer
10-m³-Pyramidenstumpf mit sechs Wasserschichten und transientem Erdreich;
0,15-m³-Zylinderpuffer mit fünf Schichten und konstanten Umgebungsverlusten.
90 s mit maximal 5 s: 30 s laden, 15 s Stillstand, 45 s entladen. Beide Speicher
werden anhand ihrer tatsächlichen Portenergien positiv beziehungsweise negativ
beladen; jede gemeinsame Portenergie ist gleich groß und entgegengesetzt.
18 Intervalle werden gemeinsam akzeptiert.

| Bilanz der Referenz | Residuum J |
| --- | ---: |
| Wasser großer Speicher | 1,63e-9 |
| Wasser kleiner Puffer | 4,80e-10 |
| Erdreich: Transfer − Inventarzunahme − Fernverlust | −7,39e-9 |
| Gesamtes Wasserinventar einschließlich Verlusten | 1,96e-7 |
| Kumulierte absolute äußere Schnittstellenfehler | 1,16e-9 |

Der große Speicher nimmt netto 398667 J an seinen Ports auf und verliert
1416412 J über Luft/Erdreich; sein Wasserinventar sinkt deshalb trotz positiver
Netto-Portenergie. Der Erdreichtransfer beträgt 1411548 J, die Inventarzunahme
1335716 J und der Fernverlust 75832 J. Der Puffer gibt netto 22481 J über seine
Ports und 1110 J als Verlust ab. Keine Bilanz wurde nachträglich korrigiert.

Die tatsächlichen großen Schichtvolumina reichen von 0,527 bis 3,091 m³;
im Puffer sind es jeweils 0,030 m³. Beim maximalen Referenzfluss werden in 5 s
höchstens 0,190 % der kleinsten großen Schicht, aber 3,33 % einer Pufferschicht
ausgetauscht. Ein zusätzlicher 0,005-m³-Pufferfall benötigt interne Substeps,
besteht iterativ und wird bei `explicit-single` abgewiesen.

Kurzer Vergleich mit unveränderter großer Solar-70-Geometrie (10500 m³,
52/21 m, zehn Schichten), aber ausdrücklich **synthetischem festen
Oberflächenverlustmodell**, nicht dem Solar-70-Erdreichfall:

| 90 s, max. 5 s, gleicher kleiner Puffer | Iterativ / großer TES implizit | Explicit-single / beide TES explizit |
| --- | ---: | ---: |
| TES-Advances einschließlich numerischer Versuche | 360 | 36 |
| Akzeptierte interne Schritte beider Speicher | 36 | 36 |
| Gesamtinventarresiduum J | 0,00220 | −0,000353 |
| Absolute äußere Schnittstellenfehler J | 1,22e-9 | 1,40e-9 |

Die größte Differenz im großen Endprofil beträgt 3,61e-9 K. Solarwärme und
Verbraucherabgabe sind praktisch identisch. Das ist ein begrenzter Vergleich der
Gesamtwahl von Kopplung und TES-Integration, keine isolierte Fehlerordnung oder
Laufzeitmessung. Der Test deckt zusätzlich konstante Umgebungsverluste ab.
Die **unveränderten** Solar-70-Parameter beider Speicher einschließlich
transientem Erdreich werden separat erfolgreich geladen und 90 s iterativ
simuliert; keine fachliche Parameteranpassung ist für diese Anbindung erforderlich.

19 neue Integrationstests prüfen außerdem deterministischen Reset einschließlich
Bodenprofil, echte PathSim-LTE-Verwerfung ohne Zustandsfortschritt, fehlgeschlagene
Vorbereitung des zweiten Mitglieds, beschädigten Erdreichkandidaten, falsche
Eigentümerschaft, Portpositionen, Gruppenreihenfolge und ungültige Bodenbedingungen.
Alle akzeptierten Zustandszeiten und tatsächlichen dt bleiben erhalten.
Ergebnisse unter `storages.<id>` enthalten unabhängige Inventare, Port-/
Verlustenergien, Temperaturverläufe und Bodenbilanzen; JSON nutzt °C/kWh,
Python-Ergebnisse K/J.

## Reproduktion und Prüfstatus

```bash
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked --extra tes-1d pytest
uv run --locked enersyslab validate examples/thermal_loop/scenarios/synthetic.yaml
uv run --locked --extra tes-1d enersyslab simulate examples/thermal_loop/scenarios/synthetic.yaml --output /tmp/c3a-thermal-loop
uv run --locked --extra tes-1d enersyslab validate-modular examples/modular_storage/coupled.yaml
uv run --locked --extra tes-1d enersyslab simulate-modular examples/modular_storage/coupled.yaml --output /tmp/c3a-coupled
```

Ruff, Formatprüfung, die synthetische Thermal-Loop-Validierung und -Simulation,
die fünf bestehenden modularen YAML-Beispiele und das neue Zwei-Speicher-Beispiel
bestehen. Die vollständige Suite mit TES-1D besteht: **1145 bestanden,
ein optionaler Skip, drei bestehende Plotbudget-Warnungen** (72,23 s).
Das lokale Protokoll liegt unter `/tmp/enersyslab-c3a-pytest.log`.
Der erste vollständige Lauf scheiterte ausschließlich in 14 vorhandenen Tests
am fehlenden ignorierten Wetterdatensatz des neuen Worktrees. Die vorhandenen
vorbereiteten Dateien wurden anschließend ausschließlich lesend aus dem
ursprünglichen Arbeitsverzeichnis in den ignorierten lokalen C3a-Datenbereich
kopiert; weder Eingabedaten noch generierte Ergebnisse werden committed.

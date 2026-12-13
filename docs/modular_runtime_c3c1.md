# C3c.1 – Gemeinsame modulare Konfiguration und Runtime

Basis: `412c7472ab6996ed23acb1cf86fd10ba7e93a8ea`, Branch
`develop/modular-solar70-c3c`, Worktree `/tmp/enersyslab-c3c`.

## Ergebnis

`modular_config.py` enthält jetzt die gemeinsamen Anlagenverträge und die
bisherigen begrenzten Konfigurationen. `heat_supply_config.py` bleibt als
kompatibler Importpfad erhalten. Das neue YAML-Format `plant-1` führt Komponenten,
Medien, Verbindungen und explizite numerische Gruppen in einem Namensraum
zusammen. Benannte Assemblies verwenden die vorhandenen Solar-/Speicher- bzw.
Kessel-/Stationsfähigkeiten; mehrere Instanzen sind möglich. Anlagenparameter,
Reglerkonfiguration, Szenarioeingänge und Anfangszustände bleiben getrennt.
Gemeinsame Modellregistrierung und Einheitenumrechnung werden weiterverwendet.
Komponenten, Ports, Regleraktoren, Gruppen und Zustandseigentümer werden vor
Ausführung geprüft; übergreifende oder unvollständige Zuständigkeiten scheitern.

Die bisherigen Builder liefern jetzt Graphbeiträge ohne eigene Simulation.
`plant_runtime.py` baut daraus einen gemeinsamen PathSim-Graphen. Auch die sieben
alten YAML-Einstiege verwenden diesen Aufbau. Die vorhandenen spezialisierten
algebraischen, TES- und analytischen Kesselteilprobleme bleiben bestehen;
PathSim besitzt weiterhin Uhr, Ereignisse, Integration und Schrittentscheidung.

Eine gemeinsame Akzeptanzbarriere bereitet TES-Zustände einschließlich Erdreich,
`CascadeCandidate`, Reglerübergänge, Beobachtungen und Energiebücher vollständig
vor. Erst danach werden die vorbereiteten Werte installiert. `IntervalGroup`
erhält dafür getrennte Prepare-/Install-Schritte; `commit` bleibt kompatibel.
Fehlerhafte Vorbereitung verwirft alle Kandidaten, ohne andere physische Zustände
oder akzeptierte Bücher zu ändern. Sie bricht den Lauf ab; ein erneuter Lauf
beginnt mit Reset. Native Schrittverwerfungen bleiben PathSim-Aufgabe. Die
Barriere benötigt keine weiteren physischen Zustandskopien und keine historischen
Snapshots; Auditprüfungen behalten Zähler und den letzten Datensatz.

Das vorhandene Vergleichsskript misst akzeptierte Austauschenergien nun an der
vorbereiteten Installation statt am ersetzten direkten Commit-Aufruf. Seine
Regressionstests erhalten die Trennung von akzeptierten Energien und verworfener
numerischer Arbeit.

## Nachweis und Grenzen

Die neue synthetische Referenz `examples/modular_plant/scenario.yaml` betreibt
Solarthermie, Rohre, Mischknoten, zwei unterschiedliche Speicher einschließlich
Erdreich sowie zwei Kessel mit Pumpe und Übergabestation gemeinsam über 60 s.
Beide Teilprobleme akzeptieren dieselben **13 Intervalle**, einschließlich der
zusätzlichen Ereignisgrenze bei 43 s. Der Ergebnisexport enthält die unabhängigen
Speicher-, Wasser-, Bedarfs- und Brennstoffbilanzen. Der gemeinsame
Konfigurationssnapshot ist in kanonischen SI-Einheiten erneut validierbar;
bisherige Exportformate bleiben erhalten.

Die beiden Referenzkreisläufe besitzen eigene physische Rückwege. Es gibt noch
keine hydraulische Verbindung zwischen Speicherzweig und Kesselnetz und keine
vollständige Solar-70-Anlage. Neue unabhängige Speicherströme gehören zu C3c.2,
Speichervorwärmung und Routing-/Netzbilanz zu C3c.3. Ihre konkreten Übergabepunkte
sind im [englischen Schnittstellenvertrag](modular_plant_interfaces.md)
beschrieben: Graphbeiträge, gemeinsame Eigentümerschaft, held boundaries,
tatsächliche Portenergien und Intervallleistungen sowie die gemeinsame
Prepare-/Install-/Discard-Lebensdauer. Ein gekoppeltes Routing benötigt seine
explizite begrenzte Assembly; universelle Topologieanalyse wurde nicht ergänzt.

Produktionsruntime, Speicherphysik, Solarprioritätsregelung, Solar-70-Parameter,
Toleranzen, Abhängigkeiten und Lockdatei sind unverändert. Andere Worktrees
wurden nicht verändert. Es gab keine Jahresrechnung.

## Validierung

- `uv run --locked ruff check .`: bestanden.
- `uv run --locked ruff format --check .`: bestanden.
- `uv run --locked pytest` mit installiertem Extra `tes-1d`:
  **1203 bestanden, 1 optionaler Skip (pyinstrument), 3 bekannte
  Plotbudget-Warnungen**, 91,21 s. TES-1D-Tests wurden ausgeführt.
- Die 23 neuen gezielten Tests prüfen gemeinsame Konfiguration, gemeinsame
  akzeptierte Zeiten, unveränderte Zustände während Vorbereitung, vollständige
  Akzeptanz, native LTE-Verwerfung, Rücknahme und deterministischen Reset.
  Fehler im letzten TES-Mitglied, nichtendliche Kesselzustände, veraltete
  Reglerkandidaten und fehlende Intervallkandidaten werden mit beiden
  Vorbereitungsreihenfolgen geprüft.
- Alle sieben bisherigen modularen YAML-Beispiele wurden mit `validate-modular`
  und `simulate-modular` ausgeführt: fünf thermische Beispiele mit jeweils
  12, Speicherreferenz mit 18 und Kesselreferenz mit 47 akzeptierten Intervallen.
  Die neue gemeinsame Referenz besteht mit 13 Intervallen.
- Die synthetische thermische Schleife wurde über `validate` und `simulate`
  ausgeführt und besteht ihre Bilanzprüfungen.
- `git diff --check`: bestanden. Produktionsadapter,
  `projects/schloss_tempelhof`, `pyproject.toml` und `uv.lock` sind zum Basiscommit
  unverändert.

Lokale Protokolle: `/tmp/enersyslab-c3c1-pytest-final.log` und
`/tmp/enersyslab-c3c1-yaml.log`; YAML-Ergebnisse:
`/tmp/enersyslab-c3c-validation/`. Für bestehende Tests wurden ausschließlich die
bereits lokal vorhandenen Wetter-/Solar-Referenzdateien in das ignorierte
Datenverzeichnis kopiert; sie sind nicht Teil des Commits.

Die Commit-ID dieses Arbeitsstands steht in der Übergabe; im Repository ist sie
mit `git log -1 --format=%H -- docs/modular_runtime_c3c1.md` ermittelbar.

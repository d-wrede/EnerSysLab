# I2: Integration von C2a und D2

> Historical investigation/checkpoint; its original scope and measurements remain.
> See [current architecture](architecture.md) and [accuracy guidance](numerical_accuracy.md)
> for subsequent integration and numerical decisions.


Stand: 13. Dezember 2026. Branch: `develop/modular-runtime`.
Der Mergecommit, der diesen Bericht hinzufügt, ist der gemeinsame
Integrationscommit; seine ID liefert
`git log -1 --format=%H -- docs/integration_i2.md`.

## Git-Zustand und Zusammenführung

Die gemeinsame Basis `62a6e3e` sowie die sauberen Quellworktrees wurden geprüft:
C2a auf `develop/execution-groups` bei `958699a`, D2 auf
`develop/solar-operating-point-d2` bei `d8ee731`.
`develop/modular-runtime` lag sauber in `/tmp/enersyslab-integration`.
C2a wurde mit einem Mergecommit übernommen, danach D2 mit dem gemeinsamen
Integrationscommit. Beide Entwicklungshistorien bleiben vollständig erhalten.

Einziger Merge-Konflikt: Beide Branches ergänzten am Ende von
`docs/architecture.md` einen Abschnitt. Beide Abschnitte sind vollständig und
hintereinander erhalten. Implementierungen, Tests, technische Verträge,
Untersuchungsberichte und Messartefakte wurden unverändert übernommen.

## Schnittstellenprüfung

C2a erweitert den experimentellen Intervallvertrag um geordnete Gruppen und
den gemeinsamen Prepare/Install-Abschluss. D2 nutzt native PathSim-Zustände
und den bestehenden Akzeptanzzyklus, keine externen TES-Gruppenkandidaten.
Die von D2 importierte `AuditSimulation` bleibt durch C2a unverändert;
die zusätzlichen C2a-Graphoptionen sind optional. D2 ergänzt
`NumericalDiagnostics` um einen abschließenden Zähler mit Standardwert null.
Bestehende Aufrufer bleiben kompatibel. Es ergaben sich keine offensichtlichen
Schnittstellenkonflikte und keine notwendigen Codeanpassungen.

Produktionsruntime, Produktionsadapter, Routing, Konfigurationsschemas,
Standard-YAML, Abhängigkeiten und `uv.lock` sind gegenüber `62a6e3e`
unverändert. Die experimentellen Gruppen und die D2-YAML-Referenz bleiben
isoliert. Eine gemeinsame dynamische Solar-/TES-Gruppenassembly wird durch
diese Integration weder eingeführt noch validiert.

## Prüfungen

- `uv run --locked ruff check .`: erfolgreich.
- `uv run --locked ruff format --check .`: 159 Dateien korrekt formatiert.
- `uv run --locked --extra tes-1d pytest`: **1087 bestanden, 1 übersprungen,
  3 Warnungen**, 46,65 s. Der Skip betrifft optionales `pyinstrument`;
  die Warnungen betreffen bestehende Plotbudgets. TES-1D-Tests liefen mit.
- `uv run --locked enersyslab validate
  examples/thermal_loop/scenarios/synthetic.yaml`: erfolgreich,
  5 Komponenten, 6 Verbindungen, 3600 s.
- `uv run --locked enersyslab simulate
  examples/thermal_loop/scenarios/synthetic.yaml
  --output /tmp/enersyslab-i2-thermal-loop`: erfolgreich, Energiebilanzen OK.
- C2a: `examples/execution_groups/reference.py` mit `native`, `direct`, `root`
  sowie mit `--coupled` und TES-1D erfolgreich. Alle eingebauten Bilanzprüfungen
  bestanden; gekoppelt 9 akzeptierte Intervalle, Massenresiduum 0 kg.
- D2: `examples/dynamic_solar/reference.py
  examples/dynamic_solar/reference.yaml --variant A|B|C|D`, jede Variante
  einzeln erfolgreich. Alle Energieprüfungen bestanden, keine unsichere
  Wärmeabgabe. Variante D hatte 114 verworfene numerische Schritte und
  1061 akzeptierte Schritte; das Energieintegral bleibt konsistent.

Die vollständige Suite nutzt die bereits lokal vorhandenen, ignorierten
Wetterdateien im Integrationsworktree. Die in der bisherigen
[Integrationsbasis](integration_modular_runtime.md) dokumentierte Abhängigkeit
einzelner bestehender Tests von lokalen Daten bleibt bestehen. Es wurden
keine Daten ergänzt oder eingecheckt. Ein frischer Worktree enthält diese
lokalen Dateien nicht automatisch.

Logs und Beispielausgaben liegen lokal unter `/tmp/enersyslab-i2-*`.
Keine erneute umfangreiche Benchmarkmatrix, keine fachliche Erweiterung und
kein zusätzliches Refactoring wurden durchgeführt.

## Folgebranch

`develop/modular-runtime-c2b` wird direkt am Integrationscommit mit dem eigenen
Worktree `/tmp/enersyslab-c2b` angelegt. Bestehende Worktrees werden nicht
umgeschaltet. `main` und Remote-Branches bleiben unverändert; kein Push.

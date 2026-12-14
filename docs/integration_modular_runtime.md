# Gemeinsame Integrationsbasis für C2a und D2

> Historical investigation/checkpoint; its original scope and measurements remain.
> See [current architecture](architecture.md) and [accuracy guidance](numerical_accuracy.md)
> for subsequent integration and numerical decisions.


Stand: 13. Dezember 2026. Branch: `develop/modular-runtime`.
Der Commit, der diesen Bericht hinzufügt, ist die gemeinsame Entwicklungsbasis
(ermittelbar mit `git log -1 --format=%H -- docs/integration_modular_runtime.md`).
Er schließt die Dokumentationsauflösung des Integrationsmerges `fa219ad` ab.

## Enthaltene Ergebnisse und Sicherung

- Gemeinsamer Ausgangspunkt: `284e6f982ed97f87b38e6292796995fcee4f1e9b`.
- Task 1: Performanceoptimierungen und Kopplungsdiagnostik in `284e6f9`.
- Task A: TES-Kopplungsuntersuchung in `15dc6e7`.
- Task B: generische thermisch-hydraulische Knoten in `42b7115`.
- C1: `20cecac1ec54c287f6ce193c4dd70d521fc218f0`, sauberer Worktree.
- D: ursprünglich offene Dateien auf dem Ausgangscommit, gesichert als
  `9ab91c8` auf `investigate/solar-operating-point`. Zusätzliche lokale Sicherung
  unter `/tmp/enersyslab-integration-backup` (Patch und Dateiarchiv).

Die Integration erhält die Historie mit Mergecommits. Der einzige Inhaltskonflikt
betraf zwei am Dokumentende eingefügte Architekturabschnitte; beide sind vollständig
enthalten. Quellcode, Tests und Untersuchungsartefakte wurden unverändert übernommen.
Die Sprachkonvention steht verbindlich in `AGENTS.md`; vorhandene englische
Untersuchungsberichte wurden nicht allein aus sprachlichen Gründen umgeschrieben.

## Schnittstellen und Überschneidungen

C1 definiert einen experimentellen externen Intervallvertrag und einen dünnen
PathSim-Koordinator. D definiert eine experimentelle Solar-Betriebspunkt-API mit
explizitem Controllerzustand. Beide unterscheiden Kandidaten und akzeptierte
Zustände; eine gemeinsame produktive Transaktion ist noch nicht implementiert.
C1-Native-Updates sind momentan, TES-Rückgaben können Intervallmittel sein.
Diese Grenze muss in C2a/D2 explizit bleiben.

Die Solar-Betriebspunktsuche existiert absichtlich zusätzlich zur Produktionssuche;
auch C1-Intervallkopplung und Produktionsadapter bleiben getrennt. Dies sind
Untersuchungsalternativen, keine doppelte Registrierung. Keine Vereinheitlichung,
Migration, numerische Änderung oder umfangreiches Refactoring wurde vorgenommen.
Die Architekturergänzungen widersprechen sich nicht, begründen aber noch keinen
stabilen gemeinsamen Produktionsvertrag.

Produktionsruntime, Adapter, Routing, YAML-Standardkonfiguration, Abhängigkeiten
und Lockfile sind gegenüber `284e6f9` unverändert.

## Validierung und Reproduzierbarkeit

- Ruff und Formatprüfung erfolgreich (137 Python-Dateien).
- YAML-Validierung erfolgreich: 5 Komponenten, 6 Verbindungen, 3600 s.
- Synthetische Thermal-Loop-Simulation erfolgreich, Energiebilanzen bestanden.
- C1-Beispiele A/B/C, D-Referenz und gekoppeltes Intervall sowie
  Task-B-YAML-Referenz erfolgreich ausgeführt.
- C1-Messskript mit einer Wiederholung: sämtliche gespeicherten Vergleichswerte
  exakt reproduziert, einschließlich bekannter grober Zeitschrittabweichung.
- D-Messskript mit zwei Wiederholungen und fünf Aufrufen: sämtliche Messwerte
  außer Laufzeiten exakt reproduziert, einschließlich Arbeitszähler und
  gekoppeltem Intervall. Laufzeiten sind keine neue Performancebewertung.
- Task A: kurzer Ladefall, Newton, 75-s-Schritt, 150 s Dauer erfolgreich.
  Keine erneute vollständige Matrix; Quellprüfsummen der A/C1/D-Artefakte geprüft.

Der erste Gesamttestlauf ergab 981 bestanden, 14 fehlgeschlagen und einen Skip.
Alle 14 Fehler betrafen fehlende lokale Wetterdateien: bestehende integrierte
Tests lesen sie vor Erzeugung synthetischer Eingaben. Die vorhandenen ignorierten
Daten wurden ausschließlich lokal in den Integrationsworktree kopiert.
Dies bleibt eine Einschränkung für frische Checkouts; weder Daten noch eine
Teständerung werden eingecheckt. Das Ergebnis des anschließenden Gesamtlaufs
steht unten.

Lokale Logs, Wiederholungsmessungen und Thermal-Loop-Ergebnisse liegen unter
`/tmp/enersyslab-integration-backup`. Historische Artefakte bleiben unverändert.
Es gab keine Jahresvalidierung und keine erneute umfangreiche Benchmarkmatrix.

## Branches und Worktrees

| Zweck | Branch | Worktree |
| --- | --- | --- |
| Gemeinsame Basis | `develop/modular-runtime` | `/tmp/enersyslab-integration` |
| C1 erhalten | `investigate/modular-pathsim` | `/tmp/enersyslab-c1` |
| D erhalten | `investigate/solar-operating-point` | `/home/danie/git/EnerSysLab` |
| Folgeaufgabe C2a | `develop/modular-runtime-c2a` | `/tmp/enersyslab-c2a` |
| Folgeaufgabe D2 | `develop/solar-operating-point-d2` | `/tmp/enersyslab-d2` |

C2a und D2 starten jeweils vom identischen Berichtscommit. Bestehende Worktrees
wurden nicht umgeschaltet. `main`, `native_pathsim` und Remote-Branches bleiben
unverändert; es erfolgte kein Push.

Abschließender Gesamtlauf: `uv run --locked --extra tes-1d pytest`:
**995 bestanden, 1 übersprungen, 3 Warnungen**, 54,41 s. Die Warnungen betreffen
das bestehende Plotbudget. Die Suite wurde vollständig ausgeführt.

# C2b: Minimaler modularer YAML-System-Builder

Stand: 13. Dezember 2026. Branch `develop/modular-runtime-c2b`, Worktree
`/tmp/enersyslab-c2b`, Integrationsbasis `100ba68`.
Die Commit-ID dieses Abschlussstands liefert
`git log -1 --format=%H -- docs/modular_builder_c2b.md`.

## Ergebnis

Ein dauerhaft nutzbarer, bewusst begrenzter Builder setzt vorhandene Modelle
zu einer thermischen Referenzanlage zusammen: stationärer quadratischer
Kollektor, Rücklauf- und Vorlaufrohr, geregelte Pumpe, zwei Mischknoten,
TES-1D mit zwei physikalischen Anschlüssen und einfacher Wärmeverbraucher.
Der lokale Solarregler A verwendet die bestehende inverse Betriebspunktfunktion;
C verwendet den bestehenden abgetasteten Feedforward/PI-Regler. Eine explizite
Temperaturanforderung und Ladefreigabe bilden die einfache übergeordnete Vorgabe.
Gleiche minimale und maximale Reglerflussgrenzen ermöglichen festen Solarfluss.
Verbraucherfluss und Solarpumpenfluss haben unabhängige Eigentümer.

Die Implementierung liegt in `modular_config.py` und `modular_runtime.py`.
Sie erweitert die gemeinsame Modellregistrierung additiv um bidirektionale Ports
und die benannten Kompositionen `tes_1d_two_port`, `thermal_junction` und
`bounded_heat_demand`. Letztere verwendet die vorhandenen Funktionen
`delivered_heat` und `heated_outlet`; sie verändert nicht das bisherige Modell
mit idealer vollständiger Wärmeentnahme. Neue physikalische Gleichungen oder
numerische Solver wurden nicht entwickelt. Der bestehende TES-Adapter erhält
lediglich konfigurierbare SI-Anfangsprofile und einen Arbeitszähler.

Anlage, Regler und Szenario sind getrennt. Schema 0.2 und der bestehende zentrale
Einheitenmechanismus liefern °C/kW am Eingang und kanonische SI-Werte intern.
Die YAML-Dateien enthalten weder Python-Callbacks noch Importausdrücke.

## Ausführen und Modularität

```bash
uv run --locked enersyslab validate-modular examples/modular_thermal/charging.yaml
uv run --locked --extra tes-1d enersyslab simulate-modular examples/modular_thermal/charging.yaml --output /tmp/modular-charging
```

Weitere Einstiegspunkte im selben Verzeichnis:

| YAML | Nachweis |
| --- | --- |
| `discharging.yaml` | Entladen bei ausgeschaltetem Solarzweig |
| `simultaneous.yaml` | Gleichzeitiges Laden und Entladen mit unabhängigen Flüssen |
| `switching_c.yaml` | Wechsel A → C, 5-s-Abtastung, Stillstand und anschließender Lastbetrieb |
| `extended_c.yaml` | 12 statt 10 m² Kollektor, längere Rohre, zusätzlicher realer 3-m-Rohrabschnitt, 1,5 statt 1 m³ Speicher, vier statt sechs Schichten, geänderter Bedarf |

Alle fünf Szenarien laufen 60 s mit 12 akzeptierten Intervallen. Der zusätzliche
Rohrabschnitt besitzt eine eigene Komponenten-ID, zwei reale Portverbindungen,
eine Gruppenzuordnung und eine separat geprüfte Wärmeverlustbilanz. Seine
Entfernung führt zur Basistopologie zurück. Jede Änderung erfolgt ausschließlich
über YAML. Die ausführliche Bedienung und Modellannahmen stehen im
[Beispiel-README](../examples/modular_thermal/README.md).

## Numerik und Validierung

Logischer Anlagengraph und numerische Eigentümerschaft sind getrennt. Unterstützt
werden genau eine explizite Root-Algebraikgruppe für die stationären Komponenten
und ein Einzelintervalladapter für den TES-Zustand. Die bestehenden C1/C2a-Verträge
für private Kandidaten, Portenthalpien, Intervallmittel, Prepare/Install und
Schrittakzeptanz bleiben erhalten. PathSim steuert Zeit, Ereignisse und
Schrittannahme; Regler- und Eingangskandidaten gelten erst nach akzeptiertem
Abschluss für das folgende Intervall. Es existiert kein zweiter Scheduler.

Standard ist die ausdrücklich konfigurierte iterative Kopplung. Die optionale
Strategie `explicit-single` erfordert die explizite TES-Methode und prüft bei jedem
Versuch die tatsächliche einzelne interne Teilstufe. Andernfalls bricht sie ohne
Fallback und ohne Übernahme des Kandidaten ab. Die tolerierte Temperaturabweichung
beträgt 1e-10 K. Komponenten- und TES-Schnittstellen werden unabhängig mit
1e-3 J + 1e-8 · Energieskala geprüft; zusätzlich wird die Inventaränderung mit
separat akkumulierten Komponentenenergien verglichen.

Die Konfigurationsprüfung verwirft doppelte YAML-Schlüssel und Interface-IDs,
unbekannte Ports, falsche Medien oder Flussorientierungen, offene Rückwege,
mehrfache Gruppen-/Zustandseigentümerschaft, ungeeignete Adapter, unzulässige
Regler-Pumpen-Grenzen, falsche Schichtprofile und nicht unterstützte Gruppierungen.
Eine wieder einlesbare Konfigurationskopie sowie Ergebnisdaten in °C/kWh werden
exportiert. Zeitpunkte und tatsächliche Schrittweiten bleiben unverändert.
Arbeitszähler unterscheiden algebraische Auswertungen, Intervallauswertungen,
native Schleifen, externe Kopien/Advances und interne Teilstufen aller Versuche
beziehungsweise akzeptierter Intervalle.

## Prüfungen

- 27 neue Integrationstests: fünf Betriebsfälle, tatsächliche Topologieänderung,
  Schnittstellen- und Gesamtbilanzen, deterministischer Reset, echte native
  LTE-Verwerfungen mit unverändertem TES-/Regler-/Eingangs-/Energiezustand,
  verworfene Kandidaten, nicht rastergebundener Eingangswechsel und geschützte
  explizite Einzelstufe; außerdem negative Konfigurationsfälle und CLI-Export
  einschließlich Einheiten- und Konfigurationsrundlauf.
- `uv run --locked ruff check .`: erfolgreich.
- `uv run --locked ruff format --check .`: erfolgreich, 164 Python-Dateien.
- `uv run --locked --extra tes-1d pytest`: 1114 bestanden, ein Skip wegen
  optionalem `pyinstrument`, drei bestehende Plotbudget-Warnungen.
- Bestehendes `enersyslab validate` und `simulate` mit
  `examples/thermal_loop/scenarios/synthetic.yaml`: erfolgreich, Bilanzen OK.
- Alle fünf neuen Szenarien über `simulate-modular` mit TES-1D: erfolgreich.
  Die Gesamtenergieresiduen liegen deutlich unter 1e-5 J.

Die vollständige Suite wurde mit den bereits lokal vorhandenen Wetterdateien aus
`/tmp/enersyslab-integration/data` geprüft. Dafür wurde im neuen Worktree
vorübergehend ein lokaler Symlink verwendet und danach entfernt. Die bekannte
Datenabhängigkeit einzelner bestehender Tests bleibt bestehen; keine privaten
oder fremden Messdaten werden eingecheckt. Logs und Beispielausgaben liegen unter
`/tmp/enersyslab-c2b-*`.

## Bewusste Grenzen

Unterstützt wird die deklarierte Zweiknotenanlage mit genau einem TES und höchstens
einem zusätzlichen Vorlaufrohr. Die Vorlaufrohre benötigen dieselbe konstante
Umgebungstemperatur, damit Regler A ihre serielle UA exakt zusammenfassen kann.
Jedes Rohr verwendet seine konfigurierte Umgebung; die Szenario-Lufttemperatur
gilt für den Kollektor. TES: konstante Stoffwerte, Upwind, oberer/unterer Punktport,
keine Boden-/Wärmetauscherdynamik und keine Umgebungsverluste. Der Verbraucher
begrenzt die Entnahme über Vorlaufanforderung und Mindestrücklauf; ein vollständiger
Versorgungsbericht mit Fehlbedarf gehört nicht zum Exportumfang.

Bei fehlender stationärer Temperatureignung stoppt die tatsächliche Solarströmung;
ein Warmup-Wunsch von C erzeugt kein fiktives thermisches Inventar. Für Fälle nahe
diskontinuierlicher Freigabegrenzen wird keine allgemeine Konvergenzgarantie
beansprucht: Nichtkonvergenz scheitert an den vorhandenen Prüfungen. Die geprüften
kurzen Referenzfälle bestehen. Die feste Kommunikation besitzt keinen externen
LTE-Schätzer; Erhaltung beweist nicht automatisch zeitliche Genauigkeit.

D2-Dynamikmodelle und die gemeinsame Mehrspeicherkopplung bleiben mit ihren
bestehenden Tests und Python-Assemblies erhalten, sind jedoch nicht Teil dieses
YAML-Teilumfangs. Produktionsruntime und Standard-YAML wurden nicht geändert.
Keine Tempelhof-Migration, automatische Graphzerlegung, allgemeine Hydraulik,
automatische Solverwahl, Multirate-Simulation oder Performance-/Wetterstudie.

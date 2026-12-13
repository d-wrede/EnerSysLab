# C3c.3 – Wiederverwendbare Solarpriorität und thermische Netzbilanz

## Ergebnis und Umfang

Basis: `412c7472ab6996ed23acb1cf86fd10ba7e93a8ea`, Branch
`develop/modular-routing-c3c3`, eigener Worktree `/tmp/enersyslab-c3c3`.

`routing_supervisor.py` stellt die tatsächlich eingesetzten Solar-70-Funktionen
über explizite Rollen und unveränderliche Intervallkandidaten bereit. Es enthält
keine neuen physikalischen Gleichungen, Kollektoroptimierung oder Solver.
`route_heat`, `route_piped_field`, `route_combined_field` und
`route_substation_network` bleiben die Produktionsreferenzen. Die thermische
Netzbilanz verwendet `cascade_interval`, die bestehenden Kesselmodelle und die
vorhandene endliche-UA-Station. `supply_interval` wird nicht verwendet: Dessen
verlustlose direkte Inversion gilt nicht für vorgeschaltete Speichervorwärmung.

Einzige Erweiterung der Produktionsfunktion `route_substation_network` sind
optionale zusätzliche Puffer-/PTES-Entladeleistungsgrenzen. Sie werden bei jeder
Rücklaufauswertung mit den bisherigen Grenzen geschnitten, einschließlich der
PTES-Ventilmodulation an der Schaltgrenze. Ohne diese Argumente bleiben die
bisherigen Berechnungen erhalten. Produktionsadapter, zentrale modulare Builder,
Runtime, TES-Verträge, YAML-Dateien, Abhängigkeiten und Parameter bleiben gleich.

## Nachvollzogene Betriebsstrategie

Der Produktionspfad führt von `RoutedStorage.boundary` über
`route_substation_network` zu `route_heat`; beim gemeinsamen Feld folgen
`route_combined_field`, `route_piped_field` und `piped_operating_point`.

- Direkte Netzwärme hat Vorrang vor solarer Speicherbeladung. Rücklauftemperatur,
  Vorlaufsoll, Direktmarge, Startdifferenz und tatsächlicher Feldbetriebspunkt
  bestimmen die Zulässigkeit. Abschneiden der Kollektortemperatur und
  Leistungsdrosselung folgen unverändert den Produktionsfunktionen.
- Das gemeinsame Feld besitzt **keine rein sequenzielle optimierende
  Puffer-vor-PTES-Regelung**. Sein solarseitiger Pufferanteil folgt dem Verhältnis
  Pufferladepumpen-Auslegungsstrom / Solar-Auslegungsstrom. Beide Rückläufe
  mischen vor der gemeinsamen Rücklaufleitung. Pufferladegrenze oder maximale
  Empfangstemperatur führen zum Pufferbypass und einer erneuten Auswertung;
  dann kann der PTES die Speicherleistung übernehmen. Die gemeinsame
  Empfangstemperatur berücksichtigt bei Pufferbeteiligung beide Speicher.
  Eine gesperrte PTES-Solarladung schließt auch die gemeinsame Pufferladung.
  Dieses vorhandene Verhalten wird erhalten, nicht nachträglich optimiert.
- Bei zwei Feldern gelten deren bisherige direkte Priorität, verbleibende
  Flächenanteile und jeweilige Speicherempfänger. Mit optionalem Rohrpaar
  arbeitet das größere Feld über die bestehende Rohr-/Mischungsfunktion.
- Den nach direkter Solarnutzung verbleibenden Netzstrom erwärmen Puffer,
  anschließend PTES, anschließend Pelletkessel. Temperaturhub, Massenstrom,
  Temperaturmargen und Intervallinventar begrenzen die nutzbare Speicherwärme.
  Unterhalb des Vorlaufsolls darf Speicherwärme vorwärmen.
- Die Pelletkaskade behält feste Führungsreihenfolge, Mindest-/Nennleistungen,
  Wiedereinschalt- und Stufenhysteresen. Der Führungsbedarf berücksichtigt
  tatsächliche mittlere Folgekesselwärme, einschließlich Startende innerhalb
  des Intervalls. Startanforderung ist keine verfügbare Wärme.

## Schnittstellen für C3c.4

Alle numerischen Größen sind intern SI. Die vorhandenen kanonisch validierten
`Component`, `SolarRoutingControl` und `PelletCascadeController` werden benutzt;
keine zweite Modellregistrierung oder YAML-Spezifikation wird eingeführt.

| Vertrag | Bedeutung / Verantwortung |
| --- | --- |
| `RoutingComponents` | Explizit zugewiesene Komponentenobjekte für Solarfeld/-pumpe, Pufferlade-/entladepumpe, Netzpumpe, Station, geordnetes Kesselpaar und optionales Rohrpaar/zweites Feld; gemeinsames cp in J/(kg K). Der Builder löst seine eigenen IDs auf und prüft Topologie/Ownership. |
| `RoutingObservations` | Getrennte PTES-Laderücklauf-, Entnahme- und Empfangstemperatur sowie dieselben drei Puffergrößen in K; Umgebung in K und Einstrahlung in W/m². Empfang bedeutet Ladeeintrittsschicht; Entnahme und Rückläufe müssen zur jeweiligen physischen Intervallauswertung passen. |
| `RoutingRequirements` | Angeforderte Wärme in W und Vorlaufsoll in K. Der vorgegebene Rücklauf dient nur `route`; `network_interval` bestimmt den Rücklauf mit der Station. |
| `RoutingLimits` | Pufferkapazität/Versuchs-dt in W/K, zusätzliche Lade-/Entladeleistungsgrenzen in W sowie PTES-Ladefreigabe. Unendlich ist bei Leistungsgrenzen zulässig; Kapazitätsrate muss endlich sein. |
| `RoutingState` | Vier explizite Betriebsmerker: direkt/laden für Pufferfeld und Hauptfeld. Anfangs alle aus. Beim gemeinsamen Feld gehört dessen Direktmerker zum Hauptfeld. |
| `RoutingSupervisor.route(...)` | Reine Solar-/Speicherverteilung bei vorgegebenem Rücklauf. `remaining_power_w` ist Restanforderung, keine Bilanz über tatsächlich gelieferte Kesselwärme. |
| `RoutingSupervisor.network_interval(..., boiler_states, dt_s)` | Gemeinsame stationäre Wärmebilanz; Kesselzustände stammen ausschließlich aus dem akzeptierten Zustand, dt ist das tatsächlich versuchte Intervall. |
| `RoutingCandidate` | Schreibgeschützte Leistungs-/Betriebsgrößen, zwei ausgeglichene PTES-Strompaare `(kg/s, K)`, neuer Reglerzustand und bei Netzberechnung `CascadeCandidate` plus `NetworkObservation`. Kein Commit und keine Speicherintegration. |

Die Komponentennamen sind beliebig. Der Supervisor kopiert Design und Steuerung
beim Aufbau. Nur eine private Kompatibilitätssicht verwendet alte Rollenlabels,
um die Produktionsfunktionen unverändert aufzurufen; diese Labels wählen keine
Komponenten aus einer Tempelhof-Anlage aus. Pumpen-/Kollektor-/Rohrmodelle,
gemeinsames Medium und Auslegungsgrenzen werden geprüft. Die vollständige
Konfigurations-, Topologie- und Aktuatorbesitzprüfung bleibt beim Builder.

`rates` behält aus Kompatibilitätsgründen die Produktionsgrößen:
`existing_charge` = solare Pufferladung, `new_charge` = solare PTES-Ladung,
`existing_direct + new_direct` = direkte Netzwärme; diese Namen bedeuten beim
gemeinsamen Feld keine zusätzlichen Kollektoren. Rohrbeobachtungen enthalten
Massenstrom, Ein-/Austrittstemperatur und vorzeichenbehaftete Verlustleistung.
`ptes_streams[0]` ist Ladung, `[1]` Entladung; Nullstromtemperaturen sind Proxys.
Pufferladewärme/-austritt und Pufferentladewärme/-rücklauf stehen in `rates`
für die vorhandene ausgeglichene Pufferadapter-Anbindung bereit. Es wird kein
TES-Portvertrag ersetzt oder Nettofluss über unabhängige Kreise erzwungen.

`network` weist angeforderten, gelieferten und nicht gedeckten Bedarf separat
aus, dazu tatsächlichen Vor-/Rücklauf, Massenstrom, Stationskapazität,
Vorlaufdefizit, Kesselanforderung und tatsächlich verfügbare Kesselwärme.
`cascade.states`, `commands_w` und `powers_w` gehören zum selben Versuch.
Startenergie und Verluste bleiben in den bestehenden `BoilerState`-Büchern.

Eine kleine Python-Assembly ist in `tests/test_routing_supervisor.py` vollständig
enthalten. Der Aufrufablauf für C3c.4 lautet:

```python
supervisor = RoutingSupervisor(roles, routing_control, cascade_control)
trial = supervisor.network_interval(
    observations,
    requirements,
    committed_routing_state,
    physical_limits,
    committed_boiler_states,
    attempted_dt_s,
)
# Pass trial.ptes_streams and buffer observations to existing TES candidates.
# Reevaluate with their consistent interval-mean withdrawals as required.
# Prepare all TES, boiler, controller and energy candidates in C3c.1 together.
# Install trial.state and trial.cascade.states only after common acceptance.
```

Für einen gemischten Puffer liefert die Assembly dreimal dieselbe Temperatur.
Die bisherigen Inventargrenzen sind `C * max(Tmax - Tbuffer, 0) / dt` zum Laden
und rücklaufabhängig `C * max(Tbuffer - Treturn - margin, 0) / dt` zum Entladen.
Bei einem geschichteten Puffer sind die drei Beobachtungen getrennt; dessen
Owner muss passende Intervallgrenzen liefern. PTES-Ladung wird weiterhin über
Freigabe, Schichttemperatur, Feldfluss und Empfängermargen begrenzt; ein neuer
allgemeiner PTES-Leistungsbegrenzer ist nicht eingeführt.

## Numerik und Zustandsverantwortung

Die Stationsströmung wird am Sollpunkt bestimmt. Der erste Sollpunkt hält die
Kesselanforderung und wertet genau einen Kesselkandidaten aus; anschließend
schließt die bestehende Rücklaufiteration gegen dessen tatsächliche Wärme.
Bei einem Sprung der PTES-Mindesttemperaturdifferenz moduliert die vorhandene
Ventillösung den Strom zwischen Bypass und zulässigem Maximum. Andere
Konvergenzfehler bleiben Fehler mit Rücklauf-/Leistungsintervall im Fehlertext.
Die vorhandene Stationsbilanzschwelle bleibt `1e-6 W`.

Die inverse Solarbetriebspunktberechnung wird bewusst nicht vorab eingefroren:
Sie hängt im bestehenden gemeinsamen Feld vom aktuell gemischten Rücklauf ab;
eine vorher festgelegte Strömung kann Empfängerfreigabe, Feldaufteilung und
Solarertrag verändern. Diese Extraktion priorisiert die nachgewiesene
Produktionsgleichheit. C3c.4 kann den Supervisor über konsistente
Speicherbeobachtungen auswerten, muss aber keine neue Solarregelung einführen.
Es gibt keinen neuen allgemeinen Solver, Scheduler oder versteckten Zustand.
Ein nicht schließender schaltender Zweig darf nicht nachträglich durch
Energiekorrekturen geheilt werden. Die bestehende Assembly kann eine gemeinsame
Ladesperre als explizites Versuchs-Active-Set über `ptes_charge_enabled` vorgeben;
Fehler werden nicht automatisch verschluckt.

Kandidaten sind privat und unveränderlich. Wiederholung, Fehlversuch und
Verwerfen verändern weder Reglermerker noch Kesselzustände. Die
Prepare-before-install-Barriere für Speicher, Kessel, Regelung und Energiebücher
ist ausschließlich C3c.1-Aufgabe; zwei unabhängige `sample`-Commits reichen nicht.
Dieser Branch implementiert keine zweite Barriere und keinen Runtime-Builder.

## Validierung

35 kleine deterministische neue Referenzen prüfen:

- direkte Solarnutzung, Überschuss mit Pufferladung, PTES-Ladung nach
  ausgeschöpfter Puffermöglichkeit und temperaturbedingte Ladesperre;
- Produktionsgleichheit für gemeinsames Feld, getrennte Felder mit/ohne
  Rohrpaar und linearen sowie quadratischen Kollektor;
- gemeinsame Rohr-/Empfängermassenbilanz, Kollektor-/Rohr-/Nutzwärmebilanz,
  PTES-Portenthalpie und unabhängige Stations- und Bedarfsbilanz;
- Vorwärmung, zusätzliche Pelletwärme, Start ohne Wasserwärme, Intervall über
  das Startende, Teildeckung und erhaltene Kessel-Energiebücher;
- Entladereihenfolge, zusätzliche Inventargrenzen, Hysterese, Standstill,
  PTES-Schaltgrenze, unveränderte Eingaben und verworfene Kandidaten.

Die gezielten Wärme-/Enthalpieprüfungen verwenden `1e-7 W` bis `1e-6 W`, die
Massenbilanz `1e-8 kg/s`. Diese Testschwellen ändern keine Runtime-Toleranz und
belegen keine zeitliche Genauigkeit eines künftig zusammengesetzten TES-Kreises.

Prüfstatus:

- `uv run --locked ruff check .`: bestanden.
- `uv run --locked ruff format --check .`: bestanden.
- `uv run --locked --extra tes-1d pytest`: **1215 bestanden, 1 optionaler
  Skip (pyinstrument), 3 bekannte Plotbudget-Warnungen**. Davon 35 neue
  Referenzfälle; TES-1D ist installiert und seine Tests sind ausgeführt.
- `uv run --locked enersyslab validate` für
  [thermal_loop](../examples/thermal_loop/scenarios/synthetic.yaml): bestanden.
- `simulate` über denselben YAML-Einstiegspunkt und
  [pellet_cascade](../examples/pellet_cascade/scenario.yaml): bestanden,
  alle Energiegates erfüllt. Pelletreferenz unverändert 865 kWh geliefert und
  95 kWh nicht gedeckt bei 960 kWh Anforderung.
- `git diff --check`: bestanden. Änderungen beschränken sich auf Supervisor,
  optionale Netz-Entladegrenzen, Tests und Dokumentation.

Testprotokoll: `/tmp/enersyslab-c3c3-pytest.log`; YAML-Ergebnisse:
`/tmp/enersyslab-c3c3-validation/`. Für bestehende Tests wurden ausschließlich
`weather.csv`, `solar.csv` und `solar.metadata.json` aus dem vorhandenen lokalen
I3-Datenbestand in das ignorierte Datenverzeichnis dieses Worktrees kopiert.
Die neuen Referenzfälle benötigen diese Daten nicht; keine Daten oder Ergebnisse
werden versioniert, keine Jahresrechnung durchgeführt. Andere Worktrees wurden
nicht verändert. Kein Merge nach `main`.

Der Implementierungscommit ist der Commit, der diesen Bericht hinzufügt:
`git log -1 --format=%H -- docs/modular_routing_c3c3.md`.

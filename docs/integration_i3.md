# I3 – Integration von C3a und C3b

> Historical investigation/checkpoint; its original scope and measurements remain.
> See [current architecture](architecture.md) and [accuracy guidance](numerical_accuracy.md)
> for subsequent integration and numerical decisions.


## Integrierter Stand

Gemeinsame Basis: `5b49c9164016a9023b87fe2c3ae572db8db3b382`.
Integriert sind C3a (`365736c824abec99364e22e1825a9784acf5cf7b`) und
C3b (`7b0935b8e42c726a0e2eac9c13a5e78ebc30cdf8`) auf
`develop/modular-runtime-c3`, Worktree `/tmp/enersyslab-c3`.
Der Integrationscommit ist der Mergecommit, der diesen Bericht hinzufügt;
seine ID lässt sich mit `git rev-parse develop/modular-runtime-c3` abfragen.

Die angegebenen Branchspitzen und die gemeinsame Basis wurden vor dem Merge
bestätigt. Der ursprüngliche Arbeitsbaum auf `investigate/solar-operating-point`
war sauber und wurde nicht umgeschaltet. Der einzige textuelle Mergekonflikt
betraf die angehängten Abschnitte in `docs/architecture.md`; beide Abschnitte
bleiben vollständig erhalten. Die automatisch vereinigten Änderungen in
`modular_config.py` und `modular_runtime.py` erhalten den C3a-Speicherpfad und
den C3b-Discriminator samt Runtime-Dispatch. Es waren keine weiteren
Codeänderungen erforderlich. Beide Implementierungen, Tests und Dokumentationen
bleiben erhalten.

Die bestehende Solar-70-Parametrierung ist gegenüber der gemeinsamen Basis
unverändert. Produktionsänderung aus C3a ist ausschließlich die bereits dort
vorgenommene Extraktion der gemeinsamen TES-Konstruktion nach
`adapters/tes_factory.py`; I3 verändert die Produktionsruntime nicht zusätzlich.
Abhängigkeiten und Lockdatei sind unverändert. Es gibt keine neuen Modelle,
Kalibrierungen, numerischen Untersuchungen oder Jahresberechnungen und keinen
Merge nach `main`.

## Voraussetzungen und offene Integrationspunkte für C3c

1. **Gemeinsame Konfiguration und Runtime:** `load_modular` und `build_modular`
   sind gemeinsame Einstiegspunkte, wählen aber zwischen `Configuration` und
   `SupplyConfiguration` sowie zwei getrennten Runtime-Aufbauten. Eine Anlage,
   die Solar, beide Speicher, Kessel und Übergabestation gemeinsam enthält,
   ist noch nicht validierbar oder ausführbar. Integrationspunkte sind die
   Layout-, Verbindungs-, Regler- und Zustandszuständigkeitsprüfungen in
   `modular_config.py` und `heat_supply_config.py` sowie die Assemblierung in
   `modular_runtime.py` und `heat_supply_runtime.py`.
2. **Registrierung und Komponentenverträge:** `config.MODEL_REGISTRY`,
   `Component`, `Water`, Einheitenkonvertierung und die vorhandenen
   Parameterverträge werden bereits gemeinsam verwendet. Eine zweite
   Modellregistrierung ist nicht erforderlich. Noch fehlt ein gemeinsamer
   Runtime-Vertrag für die Zusammensetzung der TES-Intervallkandidaten mit
   `CascadeCandidate`; die Anlagenvalidatoren erlauben jeweils nur ihr
   begrenztes Layout. Die gemeinsamen physischen Parameterverträge allein
   erzeugen noch keine zusammengesetzte ausführbare Anlage.
3. **Unabhängige Speicherströme:** C3a verbindet beide Speicher in Reihe und
   verwendet für beide denselben Nettofluss aus Solar- und Lastkreis.
   `HeldBoundary` stellt je Speicher nur einen vorzeichenbehafteten
   Zweipunktstrom bereit. Unabhängige Lade-/Entladepfade pro Speicher benötigen
   entsprechende Port-/Randbedingungen und eine passende Assembly samt
   unabhängigen Schnittstellen- und Energiegates. Anknüpfungspunkte sind
   `Assembly.__call__`, `HeldBoundary`/`GroupBoundary` und `ExternalTES`;
   die Produktionsseite besitzt bereits die getrennten Strompfade in
   `TwoCircuitStorage` und dem bestehenden Routing.
4. **Gemeinsame transaktionale Akzeptanz:** C3a besitzt mit `IntervalGroup`
   bereits eine Prepare-before-install-Barriere für beide Speicher inklusive
   Erdreich. Die Gruppe erlaubt ausschließlich konkrete `ExternalTES`-Mitglieder.
   C3b übernimmt beide Kessel gemeinsam in `SupplyCoordinator.sample`.
   Eine gemeinsame Vorbereitung und fehlerfreie Installation von Speicher-,
   Kessel-, Reglerzuständen und Energiebüchern existiert noch nicht.
   `cascade_interval` liefert wiederverwendbare reine Kesselkandidaten;
   `IntervalGroup.commit` und die beiden Koordinatoren sind Integrationspunkte.
   Zwei unabhängige `sample`-Aufrufe ersetzen diese gemeinsame Barriere nicht.
5. **Wetterabhängige Speicherumgebung:** `storage_inputs` erlaubt im modularen
   Pfad ausschließlich konstante Umgebung; `ExternalTES` hält sie im Design.
   Der vorhandene Wetterprovider und `TwoCircuitStorage.ambient_at` sind
   Anknüpfungspunkte für zeitabhängige, pro Versuch gehaltene Randbedingungen
   einschließlich Erdreich. Die bestehende Offline-Vorbereitung und ihre
   Zeit-/Interpolationskonventionen können weiterverwendet werden.
6. **Solarpriorität und Netzbilanz:** Die modulare Solarregelung steuert bislang
   einen Zwei-Header-Kreis; sie verteilt keine unabhängigen Empfängerströme.
   Vorhandene Prioritäts-/Verteilungslogik liegt in `solar_routing.route_heat`
   und `route_piped_field`/`route_combined_field`; `route_substation_network`
   schließt die Stationsbilanz mit Speichervorwärmung und tatsächlicher
   Kesselwärme. C3b bietet `cascade_interval` zur Wiederverwendung, während
   `supply_interval` ausdrücklich den verlustlosen Kreis ohne vorgeschaltete
   Speicher voraussetzt. Für C3c fehlen deren gemeinsame Anbindung an die
   modularen Komponentenkennungen, Speicherstromgrenzen und den gemeinsamen
   Kandidatenlebenszyklus. Produktionskennungen und Routingannahmen müssen
   dabei explizit abgebildet werden. Neue Physik ist hierfür nicht erforderlich.

Diese Punkte wurden nur bewertet, nicht implementiert. Die beiden bestehenden
Referenzanlagen sind gemeinsam verfügbar, aber noch keine Solar-70-Gesamtanlage.

## Prüfungen

- `uv run --locked ruff check .`: bestanden.
- `uv run --locked ruff format --check .`: bestanden, 182 Dateien.
- `uv run --locked --extra tes-1d pytest`: **1180 bestanden, 1 optionaler
  Skip (pyinstrument), 3 bekannte Plotbudget-Warnungen**, 84,17 s.
- `validate-modular` und `simulate-modular` mit `uv run --locked --extra
  tes-1d enersyslab`: alle fünf bisherigen Einträge in
  `examples/modular_thermal` (`charging`, `discharging`, `simultaneous`,
  `switching_c`, `extended_c`) sowie `examples/modular_storage/coupled.yaml`
  und `examples/modular_heat_supply/scenario.yaml` bestanden.
  Die neuen Referenzen akzeptieren 18 bzw. 47 Intervalle.
- `validate` und `simulate` über denselben CLI-Aufruf:
  `examples/thermal_loop/scenarios/synthetic.yaml` und
  `examples/pellet_cascade/scenario.yaml` bestanden. Die sechsstündige
  Pelletreferenz liefert weiterhin 865 kWh bei 95 kWh Fehlbedarf.
- Sämtliche ausgeführten YAML-Anlagen bestehen ihre Energiebilanzprüfungen.
- `git diff --check`: bestanden. `projects/schloss_tempelhof`,
  `pyproject.toml` und `uv.lock` sind gegenüber der gemeinsamen Basis identisch.

Lokale Protokolle: `/tmp/enersyslab-c3-pytest.log` und
`/tmp/enersyslab-c3-yaml.log`; YAML-Ergebnisse:
`/tmp/enersyslab-c3-validation/`. Für bestehende Tests wurden ausschließlich
`weather.csv`, `solar.csv` und `solar.metadata.json` aus dem vorhandenen lokalen
Datenbestand in das ignorierte Datenverzeichnis des Integrationsworktrees
kopiert. Eingabedaten und Ergebnisse sind nicht versioniert. Die Datenkopie
führt keine Jahresberechnung aus.

Der vorbereitete Folgebranch `develop/modular-solar70-c3c` mit Worktree
`/tmp/enersyslab-c3c` startet auf dem getesteten Integrationscommit.
Die C3c-Erweiterungen sind dort noch nicht implementiert.

## Fortschreibung C3c.1

Die oben beschriebenen offenen Punkte 1 und 4 werden durch den gemeinsamen
Konfigurations-, Graph- und Akzeptanzaufbau aus C3c.1 bearbeitet. Der historische
I3-Befund bleibt als Beschreibung des Basisstands erhalten. Ausführbarer Umfang,
Grenzen und Validierung stehen im [C3c.1-Ergebnisbericht](modular_runtime_c3c1.md);
die konkreten Übergabeverträge für C3c.2 und C3c.3 im
[gemeinsamen Schnittstellenvertrag](modular_plant_interfaces.md).

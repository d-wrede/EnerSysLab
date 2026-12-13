# C3b – Modulare Wärmeerzeuger und Verbraucher

## Stand und Umfang

Basis: `5b49c9164016a9023b87fe2c3ae572db8db3b382`.
Branch: `develop/modular-heat-supply-c3b`, Worktree: `/tmp/enersyslab-c3b`.

Die modulare Runtime stellt die bestehenden dynamischen Pelletkessel, die
Pelletkaskade und `aggregate_heat_substation` über eine ausführbare, begrenzte
YAML-Anlage bereit. Die bisherigen Modellgleichungen, Startzustandsübergänge,
Leistungsgrenzen, Wirkungsgradinterpolation und Hysteresen werden wiederverwendet.
Die bestehende variable Netzströmungsberechnung der Station bestimmt den
Pumpenbetriebspunkt. Anlagenkennung und Kesselzuordnung sind frei konfigurierbar;
die vorhandene Regelungsstrategie bleibt eine geordnete Zweierkaskade.

`heat_supply.py` komponiert reine Funktionen mit expliziten Parametern,
Beobachtungen, Kesselzuständen und Stellgrößen. Kesselstart, Startenergie,
Brennstoffenergie, tatsächliche Wasserwärme und Verlustzähler bleiben erhalten.
Die Führungsleistung berücksichtigt beim Folgekesselstart dessen tatsächlich
verfügbare Intervallwärme. Tests vergleichen Kandidaten direkt mit der bisherigen
Produktionsmethode, einschließlich Startende innerhalb eines Intervalls.

`heat_supply_config.py` validiert die Trennung von physischer Anlage, lokalen
Regelparametern und Szenario. Das Layout enthält zwei unabhängig parametrierte
Kessel, eine Netzpumpe und eine Übergabestation mit geschlossenem Rücklauf.
Ein separat deklariertes numerisches Intervallausführungssegment besitzt alle
Komponenten genau einmal. Fehlende Verbindungen, falsche Medien/Modelle,
mehrfache Zustandszuständigkeit und falsche Reglerzuordnung werden abgewiesen.
`heat_supply_runtime.py` bildet ausschließlich den PathSim-Lebenszyklus ab.

## Numerik und Grenzen

Die verlustlose Anlage ohne Wasserinventar braucht keine iterative Rückkopplung:
Die vorhandene Stationsgleichung wird bei begrenzter Versorgung algebraisch nach
dem Vorlauf aufgelöst. Die Primärrücklauftemperatur folgt anschließend aus dem
unveränderten UA-Modell und der Enthalpiebilanz. Bei voller Bedarfsdeckung bleibt
der spezifizierte Vorlaufbetriebspunkt erhalten. Die Kesselanforderung wird vor
der Startberechnung am Sollbetriebspunkt ermittelt und gehalten; ein kalter
Kessel kann seine eigene Startanforderung daher nicht durch sinkenden Istvorlauf
aufheben. Die maximale Kesselwassertemperatur begrenzt diese Anforderung nach der
bisherigen Regel. Bei positivem Sollwärmeübergang ohne Wärmebereitstellung entspricht der
stationäre Primärkreis der festen sekundären Rücklauftemperatur; ohne
Sollwärmeübergang oder bei Stillstand sind Temperaturen reine
Sollwert-Platzhalter ohne Energietransport.

PathSim richtet Schritte an den Eingabeereignissen aus und entscheidet über
Annahme oder Verwerfung. Alle RK-Stufen eines Versuchs sehen denselben privaten
Kandidaten. Nur akzeptiertes `sample` übernimmt beide Kesselzustände, Zähler,
Beobachtungen und Energiebücher gemeinsam. Wiederholte Läufe initialisieren
reproduzierbar neu. Anfangsmodi und verbleibende Startdauer stehen im Szenario;
Zähler beginnen bei null, ein vollständiger Betriebsrestart ist nicht enthalten.

Die etablierte Toleranz `1e-3 J + 1e-8 × Energiemaßstab` gilt für Wasser,
Primärenthalpie, Wärmebedarf und Brennstoff. Jede Kessel-Wärmezählerdifferenz wird
zusätzlich gegen ihre tatsächlich publizierte Intervallleistung geprüft.
Die analytische Inversion benötigt keine neue Kopplungsiteration oder gelockerte
Genauigkeitsanforderung. Ein unabhängiger skalarer Brent-Löser bestätigt die
begrenzten Betriebspunkte auf `1e-10 K`; die Enthalpieprüfung erfolgt auf
`1e-7 W`. Das sind numerische Regressionstoleranzen der synthetischen Anlage,
keine Aussage über die Genauigkeit realer Anlagendaten.

Es gibt keinen eigenen LTE-Schätzer für die analytischen Kesselkandidaten.
Startende wird exakt aufgeteilt; die Kaskadenallokation bleibt wie bisher über
das tatsächliche Intervall gehalten. Allgemein kann die Schrittweite daher die
Reglerbeobachtung und Allokation beim Start beeinflussen. Die unten genannte
kleine Schrittweitenprüfung ersetzt keine allgemeine Konvergenzanalyse.

Produktionsruntime, Solar-70-Parametrierung, Standardkonfiguration und andere
Worktrees bleiben unverändert. Es gibt keine Abhängigkeit von C3a, keinen
zusätzlichen Speicher, keine Solarpriorität, neue Verbraucherphysik oder
Gebäudedynamik und keinen Merge nach `main`. Die vorhandenen Heizkurvenparameter
der Station werden validiert; diese Referenz gibt Bedarf und Sollvorlauf explizit
vor. Brennstoffverbrauch wird als Energie ausgewiesen, nicht ohne Heizwert als
Masse. Hydraulikdruck, Pumpenstrom und Wasser-/Kesselmetallinventare fehlen wie
in den wiederverwendeten Teilmodellen.

## Referenz und gezielte Prüfung

[Referenzanlage und Aufruf](../examples/modular_heat_supply/README.md):
`modular_version: heat-supply-1`, Laufzeit 310 s, Maximalschritt 7 s. Startzeiten
12/17 s und Startenergien 0,1/0,15 kWh sind ausdrücklich synthetisch und ändern
keine Produktionsannahmen. Die Lastfolge prüft Start, Zuschaltung, Hysterese bei
240 kW, Abschaltung bei 230 kW, Unterlast 20 kW, ausbleibenden Neustart bei
79 kW, Neustart bei 150 kW, Begrenzung bei 1000 kW und Stillstand. Positive
Netzströmung variiert zwischen 0,5 und 8 kg/s.

Ergebnis: 47 akzeptierte Intervalle, je zwei Starts, 16,008333 kWh gelieferte
Wärme, 9,409722 kWh Fehlbedarf und 19,124648 kWh Brennstoffenergie. Der größte
Gesamt-/Einzelbilanzrest liegt unter `1e-6 J`. Maximalschritte 1/7/19 s liefern
für diese Referenz dieselben Wärme-, Fehlbedarfs- und Brennstoffenergien bis auf
Rundung (`1e-6 J` Testtoleranz). Die Netztemperaturen sind Betriebspunkte aus
Intervallmittelwärme; die Kesselmodi gelten am Intervallende.

Die 35 neuen Tests prüfen außerdem reale native LTE-Verwerfungen mit einem
zusätzlichen Test-ODE, vollständige Zustandsrücknahme, verworfene Startversuche,
frische Wiederholung, Anfangsmodi, Startabbruch, unabhängige Kesselparameter,
freie Kennungen, deaktivierte Kaskade, Temperaturdeckel, kleine UA, kalten
Vorlauf, separate Einheitenumrechnung sowie revalidierbare Exporte.
Die bestehenden Pelletkaskaden- und Verbrauchertests laufen unverändert mit.

## Validierungsstatus

- `uv run --locked ruff check .`: erfolgreich.
- `uv run --locked ruff format --check .`: erfolgreich.
- `uv run --locked pytest` mit installiertem `tes-1d`-Extra:
  **1161 erfolgreich, 1 übersprungen**, 64,57 s. Ausschließlich der optionale
  `pyinstrument`-Test wurde übersprungen; sämtliche TES-1D-Tests liefen.
  Drei bestehende Warnungen betreffen die Reduktion von Plot-Schaltpunkten.
- 35 gezielte Tests in `tests/test_modular_heat_supply.py`: erfolgreich.
- `validate examples/thermal_loop/scenarios/synthetic.yaml`, dessen Simulation
  und `validate-modular examples/modular_heat_supply/scenario.yaml`: erfolgreich.
- `simulate-modular` für die neue Wärmeversorgung sowie die fünf bestehenden
  Einträge `charging`, `discharging`, `simultaneous`, `switching_c`, `extended_c`:
  erfolgreich, alle Energiebilanzprüfungen bestanden.
- Bestehendes sechsstündiges `examples/pellet_cascade/scenario.yaml` über
  `simulate` mit TES-1D-Extra: erfolgreich, 865 kWh Wärme und 95 kWh Fehlbedarf,
  alle Bilanzprüfungen bestanden.

Der erste Gesamtlauf mit explizitem `--extra tes-1d` meldete 14 Fehler, weil
bestehende integrierte Tests vor der Erzeugung ihrer synthetischen Daten das
lokale Jahreswetter laden. Für den erfolgreichen Wiederholungslauf wurden nur
`weather.csv`, `solar.csv` und `solar.metadata.json` aus dem vorhandenen lokalen
Datenbestand in das ignorierte `data/` dieses Worktrees kopiert. Sie sind nicht
Bestandteil des Commits; andere Worktrees wurden nicht verändert. Es wurde keine
Jahressimulation ausgeführt. YAML-Ergebnisse liegen lokal unter
`/tmp/enersyslab-c3b-validation/` und sind ebenfalls nicht versioniert.

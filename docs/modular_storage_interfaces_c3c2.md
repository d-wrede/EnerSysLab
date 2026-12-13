# C3c.2 – Unabhängige Speicherströme und zeitabhängige Randbedingungen

## Stand und Umfang

Basis: `412c7472ab6996ed23acb1cf86fd10ba7e93a8ea` (I3).
Branch: `develop/modular-storage-interfaces-c3c2`.
Worktree: `/tmp/enersyslab-c3c2`.
Der Ergebniscommit ist über `git log -1 --format=%H` auf diesem Branch bestimmbar.

Die speicherspezifischen Python-Schnittstellen unterstützen unabhängige Lade-
und Entladekreise pro Speicher sowie gehaltene, wetterabhängige Lufttemperatur.
Die bestehende modulare YAML-Reihenschaltung bleibt lauffähig. Zentrale
Konfiguration, Builder und Runtime wurden entsprechend der Zuständigkeitsgrenze
nicht verändert. Die neuen Fähigkeiten werden zunächst durch eine kleine
Python-Assembly ausgeführt; die konkreten Integrationsanforderungen stehen im
[englischen Schnittstellenvertrag für C3c.4](storage_interfaces_c3c2.md).

Produktionsruntime, Solar-70-Parameter, Wetteraufbereitung, Abhängigkeiten und
Lockdatei bleiben unverändert. Andere Worktrees wurden nicht verändert; es gibt
keinen Merge nach main. Es wurden keine Jahres-/Wetterwochenläufe, numerischen
Optimierungen, gemischten Kopplungsstrategien oder Parameterkalibrierungen
vorgenommen.

## Speicherströme und Austauschgrößen

Die bisherige Gleichheit der Nettoströme entsteht in der C3a-Reihen-Assembly,
nicht in `ExternalTES` oder `IntervalGroup`. Die vorhandene Gruppe kann deshalb
mit ihrer Prepare-before-install-Barriere wiederverwendet werden.

`StorageStreams` beschreibt je Speicher zwei unabhängige, nichtnegative
Kreismassenströme und ihre Eintrittstemperaturen. Laden tritt am oberen Header,
Entladen am unteren Header ein. Ihre Differenz bestimmt Betrag und Richtung
des physischen Speicherstroms. Die beiden physischen Anschlüsse oben/unten
bleiben erhalten. Die Gegenrichtung eines Kreises wird durch seine Zuordnung
zum jeweils anderen Header mit neuer stromaufwärtiger Temperatur beschrieben.

`StorageStreams.evaluate` verwendet die bereits vorhandene Headerreduktion
`two_header_storage` und deren `ThermalJunction`-Komponenten. Unmittelbare
hydraulische Mischung und Bypass liegen damit außerhalb der Speicherphysik.
Bei gleich großen positiven Kreisströmen kann Wärme direkt zwischen den Kreisen
fließen, während der Speicher keinen Portenergieaustausch hat. Bei Stillstand
gibt es ebenfalls keinen Porttransport; Wärmeverluste und Erdreich bleiben aktiv.
Die getrennten Kreisströme, der gehaltene Intervallbeginn und die Trennung von
Beobachtungen und Entnahmemitteln orientieren sich an `TwoCircuitStorage` und
seiner bestehenden Produktionskopplung.

`IndependentStorageAssembly` erzeugt pro Speicher ein eigenes Headerpaar und
eine eigene `HeldBoundary`. Die vorhandene Intervallkoordination prüft jede
Kreisleistung und jede Speicher-Nettoleistung getrennt gegen die tatsächlichen
externen Portenthalpien. Gegenläufige Fehler verschiedener Speicher dürfen sich
nicht wegheben. Eine neue hydraulische Drucknetzberechnung oder ein neues
physikalisches Speichermodell ist dafür nicht erforderlich.

Die Unterscheidung der Größen ist explizit:

- Befehle: Lade-/Entladestrom und stromaufwärtige Eintrittstemperatur.
- Physischer Austausch: zwei signierte Portmassen und Portenthalpien je Speicher,
  mit gemeinsamer Referenz `h = cp * T_K`, positiv in den Speicher.
- Entnahme: tatsächliche massengewichtete Intervallmittel aus TES-1D.
- Kreisrücklauf/-vorlauf: daraus berechnete Header-Mischtemperaturen und
  tatsächliche Lade-/Entladeenergien einschließlich externem Bypass.
- Beobachtung: obere/untere Endpunkt-Schichttemperaturen; sie ersetzen keine
  Entnahmemittelwerte.

## Wetter und Transaktionen

`HeldBoundary.ambient_temperature_k` ist optional; ohne Wert gilt weiterhin
die konstante Designumgebung. `GroupBoundary` stellt die Werte in stabiler
Mitgliederreihenfolge bereit und friert seine Mitgliederfolge als Tupel ein.

`StorageEnvironment` fragt den bestehenden `WeatherProvider` ab. Dessen
stündliche Daten, lineare Temperaturinterpolation zwischen Stundenmitten,
Abdeckungsprüfung und Zeitbasis seit 1. Januar 00:00 MEZ bleiben erhalten.
Ein expliziter Offset ordnet die Szenariosekunden dieser Zeitbasis zu.

Die Python-Referenz liest Wetter und Ströme einmal im nativen `buffer`-Hook am
akzeptierten Intervallbeginn und hält die unveränderlichen Werte durch alle
Residualauswertungen und TES-Unterschritte. PathSim setzt weiterhin die Zeit,
Ausrichtung an Eingabewechseln sowie Akzeptanz und Verwerfen fest.
`ExternalTES.trial` reicht Lufttemperatur über die vorhandenen TES-1D-
`StorageInputs` ausschließlich an private Modell-/Zustandskopien weiter.
Fernbodentemperatur, anfängliches Erdreich und Speicherparameter bleiben getrennt.
Die konfigurierte Lufttemperatur des Verlustobjekts ist kein Laufzeitprotokoll;
der tatsächlich verwendete Wert steht im Kandidaten und in der Referenzausgabe.

Verwerfen und Wiederholen verändern weder akzeptiertes Wasser/Erdreich noch
Energiebücher und numerische Caches. Arbeitszähler dürfen verworfene Versuche
mitzählen. Vor gemeinsamer Installation werden weiterhin alle Mitglieder
vorbereitet, einschließlich der unabhängigen Erdreichbilanz.

## Numerik und kleine Referenzen

Transienter Erdreich-PTES und kleiner Schichtspeicher werden gemeinsam iterativ
gekoppelt. Erdreich verwendet weiterhin explizite TES-Integration; die Python-
Adapterschnittstelle weist nun auch direkt eine implizite Erdreichkonfiguration
zurück. `explicit-single` bleibt für geeignete explizite Mitglieder ohne
transientes Erdreich mit genau einem tatsächlichen internen Schritt erhalten.
Es gibt keinen automatischen Strategiewechsel und keine Toleranzlockerung.
Die bestehenden Energiegates verwenden `1e-3 J + 1e-8 * scale`, die
Temperaturkopplung weiterhin `1e-10 K`.

Ausführung:

```sh
uv run --locked --extra tes-1d python examples/modular_storage/independent.py
```

Die synthetische Referenz verwendet die validierten C3a-Entwürfe mit einem
explizit auf fünf Liter verkleinerten Testpuffer, um tatsächliche interne
Unterschritte zu prüfen. Produktionsparameter werden dadurch nicht angepasst.
50 Sekunden mit fünf Betriebsphasen und zehn akzeptierten 5-s-Intervallen:

| Zeit [s] | PTES Lade-/Entladestrom [kg/s] | Puffer Lade-/Entladestrom [kg/s] |
| --- | --- | --- |
| 0–10 | 0,3 / 0 | 0 / 0 |
| 10–20 | 0 / 0 | 0,2 / 0 |
| 20–30 | 0,3 / 0 | 0 / 0,1 |
| 30–40 | 0,1 / 0,3 | 0,25 / 0,05 |
| 40–50 | 0,2 / 0,2 | 0 / 0 |

Synthetische Stundenwerte liefern einen kleinen zeitabhängigen Luftverlauf über
die vorhandene Wetterinterpolation. Fernboden bleibt konstant bei 10 °C.
Die JSON-Ausgabe enthält reale Zeiten/Schrittweiten, physische Portmassen und
-enthalpien, Kreisenergien, Entnahmemittel, Endpunktbeobachtungen und gehaltene
Luft sowie getrennte Wasser-/Erdreich-/Schnittstellenbilanzen.

Ergebnis der kleinen Referenz:

| Unabhängige Prüfung | Residuum/Betrag [J] |
| --- | ---: |
| Wasserinventar PTES | 9,96e-7 |
| Wasserinventar Puffer | -2,48e-10 |
| Erdreich: Gesamtverlust minus Luft, Inventar und Fernrand | -8,76e-9 |
| Schnittstelle, kumuliert absolut | 1,54e-9 |
| Vier einzelne Kreis-Schnittstellen, jeweils kumuliert absolut | 0 |

Das Erdreich nimmt rund 743,04 kJ auf; rund 42,18 kJ verlassen den Fernrand.
Die Luftverluste betragen rund 3,37 kJ. Diese Größen werden aus dem vorhandenen
Erdreichledger ermittelt, unabhängig vom Wasserinventar. Es erfolgt keine
nachträgliche Energiekorrektur. Die kleinen Fälle belegen die Schnittstellen-
und Bilanzverträge, keine zeitliche Genauigkeit für Wetterwochen oder Jahresläufe.

## Regressionen und Prüfstatus

17 neue Tests prüfen unabhängige Betriebsarten, tatsächliche Kreis-/Portenergien,
Bypass, Mittelwerte gegenüber Endpunkten, reale interne Unterschritte,
Wetterinterpolation/Offset/Abdeckung, konstante und Oberflächenverluste,
transientes Erdreich, Strategiebegrenzungen sowie ungültige Randbedingungen.
Das gezielte Verwerfen und Wiederholen eines Kandidaten liefert identische
Wasser-/Bodenfelder und Austauschenergien. Ein wärmerer Neuversuch beeinflusst
nur den privaten Kandidaten. Native LTE-Verwerfungen einer gemeinsamen Gruppe
lassen deren vollständigen akzeptierten Fingerabdruck unverändert. Eine
Manipulation gegenläufiger Mitgliederleistungen scheitert am einzelnen Gate.
Die bestehenden C3a-Tests prüfen zusätzlich fehlerhafte gemeinsame Vorbereitung
und Erdreichkandidaten ohne partielle Installation.

- `uv run --locked ruff check .`: bestanden.
- `uv run --locked ruff format --check .`: bestanden, 187 Dateien.
- `uv run --locked --extra tes-1d pytest`: 1197 bestanden, 1 optionaler Skip
  für pyinstrument, 3 bekannte Plotbudget-Warnungen.
- `validate-modular` und `simulate-modular` mit TES-1D: C3a
  `examples/modular_storage/coupled.yaml` (18 akzeptierte Intervalle),
  `examples/modular_thermal/simultaneous.yaml` (12) und C3b
  `examples/modular_heat_supply/scenario.yaml` (47) bestanden.
- `validate` und `simulate` des synthetischen Produktions-Thermalkreises:
  bestanden; Energiebilanzen bestanden.
- `git diff --check`: bestanden.

Lokale Protokolle: `/tmp/enersyslab-c3c2-pytest.log`,
`/tmp/enersyslab-c3c2-yaml.log`; neue Referenzausgabe:
`/tmp/enersyslab-c3c2-reference.json`; YAML-Ergebnisse:
`/tmp/enersyslab-c3c2-validation/`.
Für bestehende Tests wurden nur die drei vorhandenen vorbereiteten Dateien
`weather.csv`, `solar.csv`, `solar.metadata.json` aus dem I3-Worktree in das
ignorierte lokale Datenverzeichnis kopiert. Sie sind nicht Teil des Commits.
Neue Tests und die neue Referenz verwenden ausschließlich kleine synthetische
Eingaben.

## Übergabe an C3c.4

Der [kompakte Schnittstellenvertrag](storage_interfaces_c3c2.md) beschreibt
Aufrufreihenfolge, Reihenfolge und Vorzeichen der Größen sowie die konkreten
Erweiterungen für Konfiguration, Builder und Runtime. Dort müssen insbesondere
unabhängige Header-/Rücklaufverbindungen, Stromzuständigkeiten und Grenzen,
Wetterbindung sowie getrennte Austauschaufzeichnung integriert werden.
Für verbundene Anlagenkreise ist `StorageStreams.evaluate` innerhalb der
Anlagen-Assembly mit deren stromaufwärtigen Temperaturen wiederzuverwenden;
beide Seiten gemeinsamer Verbindungen müssen separat geprüft werden.

Die aktuelle zentrale YAML-Validierung weist wetterabhängige Speicherumgebung
weiterhin zurück. Die gemeinsame atomare Akzeptanz von Speicher-, Kessel- und
Reglerkandidaten bleibt ebenfalls eine Integrationsaufgabe. Solarprioritätsregelung
und vollständige Solar-70-Migration sind nicht Bestandteil dieses Ergebnisses.

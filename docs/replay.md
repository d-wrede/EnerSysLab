# Offline PTES-Jahresfilm

Der Viewer zeigt gespeicherte Tempelhof-Simulationen. Er startet keine Simulation
und benötigt nach dem Export weder Python noch einen Server oder Internetzugang.
Unterstützt werden die Tempelhof-Schaltung mit einem Speicher und Solarfeld
sowie `direct_buffer_ptes` mit zwei Solarfeldern und dem 15-m³-Bestandspuffer.
Die Solarfelder erscheinen gemeinsam; ihre direkten Wärmelieferungen und
Ladungen der beiden Speicher bleiben im Export getrennt nachvollziehbar.
Andere Schaltungen und mehr als ein Zusatzpuffer werden abgewiesen.
Auch Solar-70 mit gemeinsamem quadratischem Solarfeld, Wärmeübergabestation
und zwei dynamischen Pelletkesseln wird unterstützt. Beide Kessel erscheinen
als ein gemeinsames Symbol: Wärmeleistung und Wärmesumme stammen aus dem
gesamten Routingintegral, die Flammenauslastung aus der summierten Nennleistung.
Anfahr- und Verbrennungsverluste sind keine gelieferte Wärme.
Für geänderte Simulationsergebnisse die HTML-Datei erneut exportieren.

## HTML exportieren

```bash
uv run --locked enersyslab replay results/schloss_tempelhof/solar_70
```

Die erzeugte `replay.html` im Laufverzeichnis direkt im Browser öffnen.
`--output /pfad/film.html` wählt einen anderen Zielpfad; `--step-s 900`
ist das standardmäßige Viertelstundenraster. Stundenkanten bleiben auch bei
einer davon abweichenden Schrittweite erhalten. Die Datei enthält React, CSS,
SVG-Szene und gzip-komprimierte Laufdaten als Base64. Ein moderner Browser mit
`DecompressionStream` wird benötigt (beispielsweise aktuelles Chromium oder
Firefox). Es gibt keine CDN-, Schrift-, Bild- oder Laufdatenabrufe.
Der lokale Jahreslauf erzeugt etwa 20 MiB HTML aus deutlich größeren CSVs.
Keine Laufdaten werden in das Repository aufgenommen.

Die Standortvorgabe des Tempelhof-Layouts ist 49.12812418° N, 10.20565679° E;
`--latitude` und `--longitude` überschreiben sie. Die gemeinsame NOAA-Funktion
`solar.sun_vector` dient sowohl der bestehenden POA-Vorbereitung als auch dem
Film. Ost-, Nord- und Höhenkomponente der Sonnenvektoren werden auf dem
Wiedergaberaster exportiert und dazwischen interpoliert. Die Szene projiziert
Azimut und Höhe auf einen nach Süden gerichteten Himmel; die Ostkomponente
allein würde nahe Sonnenaufgang/-untergang ihre Bewegungsrichtung umkehren.
Die Sonne liegt hinter den undurchsichtigen Hügeln und Anlagensymbolen. Sie
wird am Horizont nicht per Deckkraft ausgeblendet. Alte Replay-JSONs ohne
Nordkomponente verwenden eine monotone Uhrzeitprojektion; erneuter Export aus
dem Lauf liefert die vollständige Sonnengeometrie. Der Anzeigekalender ist **2015**, passend zur Bezeichnung **TRY2015**, mit
fester MEZ ohne Sommerzeit. TRY steht für **Testreferenzjahr** (englisch
Test Reference Year). Der verwendete mittlere TRY2015-Datensatz bildet eine
repräsentative Wetterfolge aus Witterungsabschnitten des Bezugszeitraums
1995–2012 ab; er ist keine Messreihe des Kalenderjahres 2015. Die frühere
Anzeige 2001 war lediglich ein Hilfskalender. Die Änderung der Anzeige
verändert weder Simulationszeiten noch Sonnenbahn, Zustände oder Energien.

Die optionale ursprüngliche `weather.csv` wird über den gespeicherten
Manifest-Pfad gefunden und nur bei passender SHA-256-Prüfsumme eingelesen.
Sie muss den ganzen Lauf abdecken. Danach ist sie zum Abspielen nicht mehr
nötig. Ohne diese Datei bleiben Globalstrahlung und Wolkendichte unbekannt;
die Datenhinweise zeigen dies ausdrücklich. POA wird unabhängig davon aus
`incident_energy_j_per_m2` bestimmt. Wolkendämpfung ist
`clamp(1 - GHI / GHI_clear, 0, 1)` mit Haurwitz-Referenz
`1098 * cos(zenith) * exp(-0.059 / cos(zenith))`. Referenz und GHI beziehen
sich auf die gleiche Stundenmitte und werden stündlich gehalten. Unter
20 W/m² Referenz wird keine neue Dämpfung aus dem Strahlungsverhältnis
abgeleitet. Stattdessen bleibt die Wolkenschicht über Nacht erhalten:
Ihre Dichte verläuft zeitlich linear vom letzten auswertbaren Abendwert zum
ersten Morgenwert. Dazwischenliegende Wiedergabepunkte werden linear
überblendet. Zu Laufanfang/-ende wird der nächstgelegene Tageswert gehalten;
gibt es überhaupt keinen auswertbaren Tageswert, bleibt die Dichte unbekannt.
Die Wolken werden nachts dunkler, verschwinden aber nicht am Horizont.
Dies ist eine visuelle Annahme, keine nächtliche Bewölkungsmessung. Formen, Drift und Überdeckung hängen nur von absoluter
Simulationszeit und Strahlungsdämpfung ab; sie sind keine Wolkenmessung.

## Lokale Entwicklung

```bash
uv run --locked enersyslab replay results/schloss_tempelhof/solar_70 \
  --data-only --output viewer/public/replay.json
cd viewer
npm ci
npm run dev
```

Vite zeigt die Entwicklungsseite unter der ausgegebenen lokalen Adresse.
`npm run build` prüft TypeScript und erneuert das mit Python ausgelieferte
`src/enersyslab/viewer_assets/replay.js`. Dieses Bundle samt eingebetteten
Drittanbieter-Lizenzen gehört zu den Quellen: Der normale Python-Export
benötigt kein Node/npm. Nach Änderungen an der Szene Bundle neu bauen und
HTML erneut exportieren. Der Build nutzt Vites
[Library-Modus](https://vite.dev/guide/build#library-mode) und bündelt React.

`Scene({data, time})` in `viewer/src/Scene.tsx` besitzt keine laufende Uhr und
keine zufälligen oder CSS-basierten Animationen. `Player` steuert die Uhr über
`requestAnimationFrame`. Der logarithmische Tempo-Schieberegler reicht von
**15 Minuten / Sekunde** bis **14 Tage / Sekunde**. Die Vorgabe von
**3 Tagen / Sekunde** spielt ein Jahr in etwa zwei Minuten ab. Tempo ändert
die Simulationszeit, nicht nur die Animation. Der Kalender, die Zeitleiste,
Monatsmarken und alle Sprünge setzen dieselbe Uhr. Pausieren friert auch
Flusspunkte und Wolken ein. Eine spätere Remotion-Komposition kann dieselbe
Szene mit `time = frame / fps * simulationSecondsPerVideoSecond` verwenden.
Klickdetails, Kapitel, MP4-Export und automatisches Layout sind spätere Stufen.
Das handgesetzte Layout befindet sich separat in `tempelhof-layout.ts`.

## Datenvertrag Replay 1.0

Eingabe: `manifest.json`, `energy_balance.json` und die im Manifest deklarierten
CSV-Dateien. Der bestehende Leser `plotting.load_run` validiert Version,
Komponenten-IDs, Dateipfade, akzeptierte Zeitpunkte und Schrittweiten.
Der Export importiert weder PathSim noch TES-1D und löst keine Anlagen-YAML auf.

Das JSON enthält:

- `replay_version`, `time_s`, ursprünglichen `time_reference`, Anzeige-Kalender,
  Standort und Inventar-Bezugstemperatur;
- `graph.components` mit IDs, Modellen und Designparametern,
  `graph.ports` mit verbundenen Anschluss-IDs, `graph.connections` mit
  gerichteten `from`/`to`-Anschlüssen sowie `roles` für das Tempelhof-Layout;
- `traces[id].channels[name]` mit SI-Einheit, Signalart, Zeitkonvention,
  Werten und gegebenenfalls `derived_from`; `layers` in Reihenfolge von
  oben nach unten, einschließlich ursprünglicher Höhenmetadaten;
- Sonnenvektoren, optionale prüfsummenverifizierte GHI-Werte, Energiebilanz,
  Modellannahmen und Hinweise auf fehlende Daten;
- optional `metrics` mit konservativen Anzeigesummen für die Zwei-Feld-Schaltung,
  deren `sources` die ursprünglichen Routingintegrale benennen; `roles.solar_fields`
  erhält beide Komponenten-IDs. `roles.buffer` und `buffer` beschreiben den
  tatsächlichen Puffer einschließlich Volumen und Wärmekapazität.
- optional `roles.boilers` mit allen gemeinsam dargestellten Kessel-IDs;
  `roles.boiler` bezeichnet bei der Kaskade den letzten Kessel vor der Last
  und damit den gemeinsamen Vorlauf. Ältere Exporte mit nur `roles.boiler`
  bleiben darstellbar. Fehlende Kesseltemperaturen nutzen die gespeicherte
  tatsächliche Netzvorlauftemperatur der Last.

Alle Arrays teilen `time_s` einschließlich Anfang und exaktem Laufende.
Kontinuierliche Zustände und kumulierte Integrale werden linear interpoliert;
bei doppelten Ereigniszeiten gilt der letzte gespeicherte Zustand.
NaN wird zu JSON `null`, nicht zu einer erfundenen Temperatur.
Diskrete Signale behalten ihre deklarierte Zeitkonvention.
Gespeicherte Intervallmittel werden über ihre nativen Intervalle integriert
und konservativ auf die Wiedergabeintervalle verteilt. Leistungsanzeigen haben
Vorrang aus Energieintegralen: Erst vollständige Integrale interpolieren,
dann `diff(E)/diff(t)` bilden, niemals Endpunktleistungen integrieren.
Die abgeleiteten `:mean`-Kanäle gelten auf `[time[i], time[i+1])`;
am letzten Zeitpunkt wird das letzte Intervallmittel wiederholt.
Das Raster glättet kurzfristige Spitzen; `--step-s` erlaubt feinere Auflösung.
Die Rendergeschwindigkeit verändert weder Raster noch Energiebilanz.

Benötigte Speicherkanäle sind `solar_energy_j`, `boiler_energy_j`,
`delivered_energy_j`, `unmet_energy_j` und `stored_energy_j`.
Für die Schichtung dienen `layer_<index>_temperature_k` und bevorzugt die
Höhenmetadaten, sonst die exportierte Indexreihenfolge. Optionale Felder sind
`incident_energy_j_per_m2`, `top_temperature_k`, `temperature_k`,
`lid_ambient_temperature_k`, `ground_near_wall_<index>_temperature_k` sowie
Komponenten-Vorlauftemperaturen. Fehlende Anzeigen erscheinen als „—“ oder
schraffierte Bodenfelder. `stored_energy_j` ist das sensible Wasserinventar
bezogen auf 0 °C, **keine Aussage über vollständig nutzbare Wärme**.
Jahressummen zeigen Energiezuwachs seit Laufanfang, nicht das Anfangsinventar.
Unmet-Anzeigen ignorieren numerisches Rauschen unter 1 W momentan bzw.
0.000001 MWh kumuliert. Alle passenden Endenergien werden beim Export gegen
die Energiebilanz geprüft (`rtol=1e-10`, `atol=0.001 J`).

Für `direct_buffer_ptes` ist die angezeigte Solarwärme die Summe aus
`routing_existing_direct_energy_j`, `routing_new_direct_energy_j`,
`routing_existing_charge_energy_j` und `routing_new_charge_energy_j`.
Biomasse und Hausversorgung stammen aus `routing_pellet_energy_j` bzw.
`routing_delivered_energy_j`, nicht aus den auf den PTES begrenzten
Elternkanälen. PTES- und Pufferladung/-entladung sowie direkte Solarwärme
steuern getrennte Leitungen. Endwerte werden, wenn vorhanden, zusätzlich mit
`routing_summary.json` verglichen. Derselbe vorbereitete POA-Kanal gilt in der
bestehenden Zwei-Feld-Schaltung für beide Felder; unterschiedliche
Feldtemperaturen werden nicht zu einer fiktiven Vorlauftemperatur gemittelt.

Der Bestandspuffer erscheint als deutlich kleinerer Kreis. Seine Temperatur
kommt aus `buffer.csv`; sein Wärmeinventar bezogen auf 0 °C ist
`volume * density * specific_heat * (T_K - 273.15)` anhand der gespeicherten
Anlagendaten. Bei alten Läufen ohne Puffer zeigt die Szene das geplante
15-m³-Symbol mit „noch nicht im Lauf enthalten“ und unbekannter Temperatur;
es werden keine Pufferwärme oder Flüsse erfunden. Die Symbolgrößen sind
schematisch und nicht proportional zum Volumen.

Neue Simulationen mit `transient_ground` speichern jede Erdzelle als
`ground_layer_<Wasserschicht>_cell_<Bodenzelle>_temperature_k` in K.
Das optionale `results[id].ground` beschreibt die Kanalmatrix (oben nach unten,
Zellen vom Wasser zum Fernfeld), Zellmittelpunkt-Abstände in m, Höhen und
aktive Bodenketten. Der Replay-Export reicht diese Metadaten durch. Die
bestehenden `ground_near_wall_<index>_temperature_k` bleiben kompatibel erhalten.

Die Darstellung bildet lückenlose Streifen direkt an den Böschungen und über
der gesamten Sohle. Der helle Speicherrand trennt Wasser und Erde, Leitungen
liegen über den Erdzellen. Mit der Maus über eine Zelle wird ihre Temperatur
angezeigt. Das Bild ist ein Schema unabhängiger Bodenketten, kein
zweidimensionales Erdreichmodell und keine maßstäbliche Darstellung der
Boden-Schichtdicken. Bei `upper_side_boundary: air` wird die inaktive oberste
Kette neutral als Luftgrenze dargestellt. Die unterste Kette umfasst Böschung
und Sohle; ihre beiden Darstellungen zeigen dieselben Modellwerte.

**Bestehende Läufe** wie `results/tempelhof_solar_70/year-4` enthalten nur
wandnahe Erdzellen. Ihre fehlenden tiefen Zellen bleiben schraffiert; ein
Hinweis erklärt das im Player. Erneuter HTML-Export aktualisiert Gestaltung
und Bedienung, kann aber keine fehlenden historischen Werte ergänzen.
Für vollständige Erdreihen die Simulation mit dem neuen Export in ein neues
Laufverzeichnis ausführen, anschließend `enersyslab replay` aufrufen. Ein
`restart_state.yaml` enthält nur den Endzustand und ersetzt keine Zeitreihe.

## Abnahme und reproduzierbare Prüfungen

```bash
uv run --locked python scripts/verify_replay.py results/schloss_tempelhof/solar_70
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked pytest
cd viewer
npm test
npm run build
npx playwright install chromium   # nur wenn noch kein Browser installiert ist
npm run test:browser
```

Der Browser-Test öffnet die exportierte Datei per `file://` bei abgeschaltetem
Netzwerk. Er prüft identisches SVG nach Vor-/Zurückspringen, Datum, Zeitleiste,
alle Sprungweiten, Play/Pause, langsames/schnelles Tempo und fehlende
Netzabrufe/JavaScript-Fehler. Bei vorhandenem `replay_verification.json`
vergleicht ein zweiter Test die tatsächlich gerenderten Leistungen, alle
Schichttemperaturen und Energiesummen mit dem unabhängigen Quelldaten-Audit. `REPLAY_HTML` wählt eine andere Testdatei;
`PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH` einen vorhandenen Chromium-Browser.

Am 7. Dezember 2026 wurde der echte gespeicherte **Simulationslauf**
`results/schloss_tempelhof/solar_70` geprüft (keine Standortmessungen):

| Prüffall | Zeit seit Jahresbeginn | Solar | Biomasse | Geliefert | Obere Schicht |
| --- | ---: | ---: | ---: | ---: | ---: |
| Sonniges Laden | 11 018 700 s | 1917.897 kW | 0 kW | 51.867 kW | 61.415 °C |
| Kalte Wärmeabgabe, außen −1.540 °C | 25 164 000 s | 0 kW | 0 kW | 302.230 kW | 63.305 °C |

Die Leistungen sind Mittelwerte der folgenden 900 Sekunden. Alle fünf
Schichttemperaturen, Inventar und kumulierte Energien wurden am jeweiligen
Zeitpunkt direkt mit den nativen CSV-Daten verglichen (`rtol=1e-12`,
`atol=0.000001` in der jeweiligen SI-Einheit). Die über alle Film-Intervalle
integrierten Leistungen stimmen mit den vollständigen Energieintegralen und
der Schlussbilanz überein: Solar **990.247260 MWh**, Biomasse
**798.584653 MWh**, geliefert **1289.000000 MWh**. Das Prüfsystem schreibt
Details nach `replay_verification.json` im Laufverzeichnis.

Der historische Jahreslauf belegt keine vollständigen tiefen Bodenprofile.
Der erweiterte Export wird mit synthetischen Profilen gegen den vollständigen,
akzeptierten Modellzustand geprüft, einschließlich Reihenfolge und Einheiten.
Die getrennte Sohlentemperatur ist auch im Modell nicht unabhängig aufgelöst.
Der Film behauptet keine physikalische Validierung gegen Standortmessungen.


## Modular Solar-70 saved runs

New modular routed runs use the same offline React/TypeScript renderer, replay
JSON contract and `enersyslab replay` command. Explicit saved component roles
replace assumptions about production component IDs. PTES layers, full ground
cells, buffer state, solar split and actual cascade/network delivery come from
the common accepted-step CSVs. The existing symbols still show one aggregate
cascade and one buffer. Replay supports one routed assembly; the short modular
solar/storage/supply references have no matching fixed layout.

CSV times remain scenario-relative; replay applies the saved source offset to
its display grid, source-hour boundaries, weather and sun. Missing or modified
original weather disables cloud evidence with a data notice. Saved POA and
thermal channels remain available. Newly exported HTML plays without source data
or a server. Older JSON-only modular runs must be rerun for missing historical
profiles. See the [complete usage sequence](../projects/schloss_tempelhof/README.md#modular-solar-70-entry-points).

### Regression checks for modular result tools

The player clamps all controls to the saved start/end, including nonzero seasonal
source offsets. The buffer symbol uses the saved top-to-bottom layer profile for
a stratified model and a uniform temperature for the analytical mixed model.
Its inventory prefers the exported physical inventory. A mixed adapter's single
`layer_0_temperature_k` alias remains available in the data but does not imply
stratification. Missing optional measurements remain unknown.

Replay retains native discrete transition edges in addition to the requested
playback grid and source-hour edges. Interval-end commands change at the start
of their original interval; endpoint modes change at their accepted timestamp.
Discrete values are held, never interpolated. The requested regular grid is
limited to 200,000 intervals; retained switching/hour edges can increase that
count and the exported file size. Cumulative energy interpolation and subsequent differencing
still supply conservative playback-bin means; these means can smooth physical
peaks. Continuous endpoint states are only visually interpolated. Reducing the
playback step does not improve the underlying simulation accuracy.

Generate the small synthetic Solar-70 matrix through regular YAML/CLI entry
points and retain its local outputs for Chromium assertions:

```bash
export RESULT_TOOLS_OUTPUT="$PWD/results/result-tools"
uv run --locked --extra tes-1d pytest tests/test_result_tools_regression.py
cd viewer
npm test
npm run build
npm run test:browser -- result-tools
```

Build the bundle **before** generating replay HTML when changing the viewer.
Set `PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH` if using an existing local Chromium.
Without `RESULT_TOOLS_OUTPUT`, the generated-run browser tests explicitly skip;
Python tests use temporary directories. Browser screenshots are saved as
`<case>/browser-{0,1,2}.png`, alongside native exports, replay JSON/HTML, plots,
physical restart files and independent native-value references. The optional
seasonal-start browser check also accepts a local `spring/replay.html` and JSON.

Cases A/B/C/D cover stratified/iterative at 75 s and mixed/explicit at
75/300/900 s. A fifth case introduces forcing changes between communication
boundaries. Tests check actual accepted times, SI versus portable units,
conservative playback powers, profiles, model-dependent channels, both plot
renderers, reduction/windowing/full resolution, input-file immutability and
physical restart round trips with short follow-up runs. Incompatible water/soil
profiles are rejected. The physical restart restores water and soil state;
controller memory, solver state, clocks and energy books are not a checkpoint.
The browser checks numeric displays and profile colours against native data,
flow activity/width, seeking, physical playback speed, pause, coverage limits,
missing-channel behaviour and offline initialization errors. Screenshots support
local visual review; assertions do not depend on pixel equality.

# Untersuchung der TES-1D-Kopplung

Stand: 10. Dezember 2026. Die Prototypen sind ausschließlich ein synthetisches
Numeriklabor. TES-1D bleibt das physikalische Speichermodell. Produktionsrouting,
Produktionssolver, Konfigurationen und Erhaltungsgates werden durch diese
Untersuchung nicht geändert.

**Empfehlung:** Den vorhandenen gemeinsamen Newton-Solve vorerst als
Produktionsstandard behalten. Ein geeigneter späterer schneller Pfad ist eine
separate, konservative Berechnung der momentanen Header-Mischung mit anschließend
je einem TES-Advance, **wenn TES-1D explizit genau einen internen Schritt nimmt**.
Diesen Pfad nur bei geschlossenem hydraulischem Betriebszweig und nach Prüfung
der tatsächlichen TES-Portenergien akzeptieren. Bei veränderlichen
Intervallauslässen ist weiterhin eine implizite Kopplung oder ein kleineres
Kommunikationsintervall erforderlich. Das ist eine bedingte Empfehlung, keine
Freigabe einer Umstellung des Tempelhof-Runtimes.

## Quellen und historischer Zusammenhang

Gelesen wurden [Architektur](architecture.md),
[Tempelhof-Kopplung](ptes_1d_tempelhof.md),
[Performanceuntersuchung](performance_2026-12-09.md), beide TES-Adapter,
die gemeinsame Vier-Auslass-Kopplung in `solar_routing.py` sowie die vorhandenen
TES-, Buffer-, Boden-, Balance- und Rollback-Regressionen. Der Arbeitsbaum enthielt
bereits Änderungen, unter anderem an Kopplung, Architektur und Abhängigkeiten.
Diese bleiben bestehen; die Messdatei enthält Hashes der tatsächlich benutzten
Quellen. Der Benchmark ist keine Messung eines unveränderten historischen HEAD.

Die historischen Änderungen erklären, welche Fehler nicht zurückkehren dürfen:

| Commit | Relevante Änderung |
| --- | --- |
| `1dcc4f58` | Transaktionaler Speicher mit anfangs gehaltenen Schichtbeobachtungen; noch keine konsistenten Intervallauslässe. |
| `89ef485b` | Newton schließt die tatsächlichen TES-Auslässe; Kreisleistung und TES-Portenergie werden unabhängig verglichen. Getrennte absolute Fehler verhindern verdeckte Kompensation. |
| `979bdcf6` | An Solareintrittsschwellen kann ein unstetiger Betriebszweig ohne Nullstelle entstehen. Ein definierter Retry mit geschlossenem Ladezweig ersetzt dort den erfolglosen Solve. |
| `36e9ef9a` | Der geschichtete Buffer erweitert das Problem auf vier gemeinsam gelöste Auslässe. Jeder Residualaufruf integriert beide Speicher erneut. |

Die tatsächlich installierte Bibliothek wurde direkt gelesen, insbesondere
`config.py`, `state.py`, `solver.py`, `losses.py`, `diffusors.py`, `_kernels.py`
und die verwendeten Fluid-/Geometrieklassen. `direct_url.json` bestätigt TES-1D
2.1.0 am gepinnten Commit
[`870aaf25273b488cbe8723ef658f590373b6d3d8`](https://github.com/JonasPfeiffer123/thermal-energy-storage-1d/tree/870aaf25273b488cbe8723ef658f590373b6d3d8).
Die Messdatei archiviert SHA-256 aller installierten Python-Quelldateien.
Es wurden weder Bibliotheksdateien geändert noch ein Fork angelegt.

## Tatsächliches numerisches Verhalten

### Verfahren und Optionen

`StorageConfig.solver` bietet `explicit` und `implicit`:

- Explizites Euler mit `upwind` oder Van-Leer-TVD. Standard ist `tvd`,
  die Produktionsadapter wählen `upwind`.
- Implizites Euler: implizite Upwind-Advektion und Wärmeleitung, tridiagonaler
  Solve; bei aktiven Wärmetauschern ein dichtes System. TVD ist optional eine
  aus dem Anfangsprofil berechnete explizite Korrektur. Der Faktor `1-CFL`
  schaltet diese bei großen Courantzahlen ab.
- Wandverluste bleiben auch im impliziten Verfahren explizit aus dem
  Anfangszustand ausgewertet. Die Bezeichnung „implizit“ garantiert daher
  keine beliebig große stabile Schrittweite für alle Verlustmodelle.
- `auto_substep=True` betrifft nur das explizite Verfahren. Die Anzahl gleicher
  Substeps folgt aus dem Maximum von `ceil(CFL/0.9)` und dem kombinierten
  Stabilitätslimit für Advektion, Leitung, Wärmetauscher und Headspace.
  Verluste/Bodensteifigkeit sind in diesem Wasser-Limit nicht enthalten.
- `auto_substep=False` nimmt einen einzelnen expliziten Schritt. Eine
  Überschreitung des kombinierten Limits erzeugt eine Warnung, keinen Abbruch.
  Eine geschlossene Energiebilanz macht diesen Schritt nicht stabil oder genau.
- Weitere relevante Optionen sind `buoyancy`, Fluidmodell, effektive Leitfähigkeit,
  Geometrie, Diffusor, Verlustmodell, Headspace und Wärmetauscherports.
  Auftrieb mischt instabile Nachbarschichten nach jedem internen Schritt
  massengewichtet; bei konstanten Stoffwerten ist das energieerhaltend.

`max_stable_dt(m_dot_max)` ist ein orientierendes advektives Limit. Die tatsächlich
benötigte Substepzahl berechnet die private Methode `_required_substeps` unter
Berücksichtigung der konkreten Nettoflüsse und weiteren Leitwerte. Bei fast
gegengleichen Kreisen ist der interne advektive Fluss klein, obwohl der
Headerdurchsatz groß bleibt.

### Auslasstemperaturen sind keine austauschbaren Beobachtungen

| Betriebsart | Basis des ausströmenden Speicheranteils |
| --- | --- |
| Expliziter Einzelstep | Anfangsprofil des Intervalls |
| Explizit mit Substeps | Anfangsprofil jedes Substeps; arithmetisches Mittel der Substepauslässe |
| Impliziter Step | Numerisches Endprofil **vor** der Auftriebskorrektur |

`_port_temperatures` wird vor der Auftriebskorrektur aufgerufen. Ein expliziter
Auslass ist somit auch bei stark verändertem Endprofil ein Anfangswert. Ein
impliziter Auslass muss nicht mit der anschließend veröffentlichten Endschicht
übereinstimmen. Einlassports melden die lokale Anfangsschicht, nicht `Port.T_in`.
Die Portliste von `two_port` lässt inaktive Kreise weg; Zuordnung muss über
Labels erfolgen.

Bei automatischen Substeps summiert `step` die Auslässe und `Q_loss` aller gleich
langen internen Schritte und dividiert durch ihre Anzahl. Bei konstanten
Massenströmen und konstantem cp sind diese Werte genau die zur diskreten
Portenergiebilanz passenden Intervallmittel. Sie sind keine kontinuierlich
exakten Zeitmittel. Bei veränderlichem cp ist eine Temperatur allein kein
allgemeiner Enthalpiekontrakt. Die hier gemessenen Erhaltungsaussagen gelten
für konstante Stoffwerte des Wassers. Bei `WaterProperties` berechnet
`get_stored_energy` näherungsweise `sum(rho(T)*V*cp(T)*(T-T_ref))`,
kein integriertes Stoffenthalpiemodell. Gleichzeitig verwendet die Advektion
ein repräsentatives mittleres cp. Ein daraus entstehender Bilanzfehler darf
nicht dem Kopplungssolver zugeschrieben oder durch Portkorrekturen versteckt
werden; dieses zusätzliche Stoffwertproblem ist hier nicht numerisch vermessen.

### Sofortige Header-Mischung

TES-1D verteilt Ports über Diffusorgewichte auf Zellen. Pro Zelle werden
Nettozufluss `S`, positiver Zufluss `S_in` und dessen Mischtemperatur `T_src`
berechnet. Ein Auslass in derselben Zelle entnimmt zuerst den unmittelbaren
Einlassstrom:

```text
T_header = T_src                                  für S >= 0
T_header = (S_in*T_src - S*T_storage)/(S_in - S)   für S < 0
```

Für die untersuchten Punktports mit Ladefluss C oben hinein/unten hinaus und
Entladefluss D unten hinein/oben hinaus ergibt das mit `b=min(C,D)`:

```text
T_charge_out    = (b*T_cold + (C-b)*T_bottom)/C   wenn C > 0
T_discharge_out = (b*T_hot  + (D-b)*T_top)/D      wenn D > 0
```

Nur der Nettofluss `C-D` durchströmt den Speicher. Bei C=D verbinden die Header
die Kreise direkt; deren Auslässe können völlig unabhängig vom Wasserprofil
sein. Ein positiver Wärmeeintrag in einen solchen geschlossenen Kreis ohne
Wärmesenke hat keine endliche stationäre Lösung. Ein kleineres dt repariert
diese fehlende algebraische Lösung nicht.

Die Abhängigkeit ist auch für dt gegen null vorhanden. Explizite Kopplung über
reine Schichtbeobachtungen kann deshalb einen endlichen Schnittstellenfehler
behalten, selbst wenn ihre Wassertemperaturen konvergieren. Nahe C=D wird eine
Fixpunktiteration besonders langsam, wenn gleichzeitig Quellen und Senken ihre
Einlasstemperatur nahezu unverändert vom eigenen Auslass ableiten. Nähe der
Flüsse allein beweist weder Singularität noch schlechte Konditionierung; die
thermischen Rückkopplungsgewinne sind ebenso entscheidend.

### Auswertung ohne Advance und öffentliche APIs

`StorageState.T_top`, `.T_bottom`, `.T_mean` und `.temperatures` sind öffentlich,
aber Schichtbeobachtungen. Die Bibliothek bietet keinen öffentlichen
`observe_ports(state, inputs)`-Aufruf mit Header-Semantik und keinen öffentlichen
Intervallantwort-/Sensitivitätskontrakt. `_port_weights`, `_port_flows` und
`_port_temperatures` erlauben eine momentane Auswertung ohne Speicherintegration,
sind aber private APIs. Sie ersetzen keinen zeitabhängigen Intervallmittelwert.

Der Prototyp benutzt für seine eng begrenzte Punktportgeometrie die obige
analytische Referenz, keinen neuen Junction-Baukasten. Sie wird gegen die
Bibliotheksausgänge getestet. Headergleichungen und momentane Kreiskennlinien
können mit SciPy geschlossen werden, bevor TES einmal integriert. Das beseitigt
mehrfache Speicheradvances nur, wenn die Anfangsauslässe bereits die diskret
korrekten Intervallauslässe sind oder deren Speicheranteil verschwindet.

## Isolierte Prototypen und Versuchsaufbau

Ausführbar ist [scripts/investigate_tes_coupling.py](../scripts/investigate_tes_coupling.py).
Es importiert Produktionsadapter, wird selbst jedoch nirgends vom Runtime
importiert. Es registriert kein Pflanzenmodell und verändert kein Routing.

| Bezeichnung | Implementierung und Bedeutung |
| --- | --- |
| A `newton` | Unveränderte geerbte Produktionsmethode `TwoCircuitStorage.step`, auf einen synthetischen gemeinsamen Vier-Auslass-Residual angewendet. |
| B `committed` | Ein Advance pro Speicher mit gehaltenen committed Schichtbeobachtungen für die Kreise. |
| C `energy-output` | Ein Advance bei vorgegebenen Einlasstemperaturen; ideale Reservoirquellen/-senken übernehmen die tatsächlich ausgetauschte Portenthalpie als ihre physikalische Kennlinie. Nur im Reservoirfall zulässig. |
| Ergänzung `header` | SciPy `hybr` schließt nur die analytischen momentanen Header und Kreiskennlinien; danach ein Advance pro Speicher. |
| D `pc2`, `pc3` | Zwei beziehungsweise drei Fixpunktauswertungen des ganzen Intervalls, jeweils erneut vom committed Zustand. Kein Weiterintegrieren bereits fortgeschrittener Prädiktoren. |
| E `anderson`, `hybr` | `scipy.optimize.root`, frische Solverhistorie je Intervall. Nach dem Solve erneute Residualauswertung am zurückgegebenen Punkt und Prüfung gegen 1e-10 K. |

SciPy ist bereits Projektabhängigkeit. Untersucht wurde auch das installierte
PathSim 0.32.1: `optim.Anderson`, `NewtonAnderson` und `solve_root` sind vorhanden.
`Anderson.solve` ist dort ausdrücklich als Testhilfsfunktion beschrieben;
`solve_root` verwendet gedämpfte Newtonrichtungen und gegebenenfalls zentrale
numerische Jacobis. Für den Vergleich wurden bewusst die bereits vorhandenen
SciPy-Implementierungen verwendet. Keine eigene generische Löserimplementierung
wurde hinzugefügt. Das Rückgabeflag eines Solvers ersetzt nicht die Prüfung
des letzten physikalischen Residuals.

Jede Auswertung beginnt mit privaten Kopien desselben Anfangszustands. Der
Newton-Residual wird im Labor gemeinsam aus zwei gewöhnlichen TES-Adaptern
gebildet. Der erste Speicher hat 15 m³ und 3 m Höhe, der zweite 5000 m³ und
10 m Höhe; im Fall `seasonal` sind beide groß. Beide haben fünf Schichten,
Punktports an Deckel/Boden, rho=1000 kg/m³, cp=4180 J/(kg K), effektive
Leitfähigkeit 0.6 W/(m K), Upwind und aktive Auftriebskorrektur.
Anfangsprofil oben/unten: 80/35 °C, im Kaltfall 40/15 °C.

Die Standardkreise halten Flüsse von 8 und 5 kg/s. Die Quelle erhöht ihren
Rücklauf um 12 K, mit zusätzlicher Abhängigkeit von 0.1 mal der Differenz des
anderen Speicherrücklaufs. Der Verbraucher gibt 70 % seiner Übertemperatur
über 30 °C zurück. Dadurch entsteht ein echter gemeinsamer Vier-Auslass-Solve,
aber keine Nachbildung der Tempelhof-Anlage. Im Reservoirfall sind die
Einlasstemperaturen unabhängig vorgegeben: 90 und 30 °C. Alle
Kreisleistungen werden aus der jeweiligen Kennlinie berechnet. Die lineare
Verbraucherkennlinie ist reversibel: Unter 30 °C kann sie den Speicher erwärmen.
Sie modelliert weder eine vorgegebene positive Heizlast noch die
Produktions-Substation.

C ist keine nachträgliche Bilanzkorrektur: Für einen idealen
Temperaturreservoiranschluss ist die zurückgegebene Energie die tatsächlich
von der Quelle gelieferte beziehungsweise von der Senke aufgenommene Energie.
Der Prototyp verweigert C bei auslassabhängigen Quellen oder vorgegebener
Nutzwärme. Ein nachträgliches Umbenennen einer Solarproduktion, einer Heizlast
oder eines Buffer-Transfers wäre unzulässig.

Die 15 Fälle umfassen reine Ladung/Entladung, Stillstand, simultane Kreise,
D=7.999 und D=8 kg/s, kalte Schichtung, große Speicher, transiente
Bodenverluste, aktivierte interne Substeps (C=40 kg/s), deaktivierte Substeps,
implizite Integration, Reservoirrandbedingungen sowie Controller- und
Admissionsschwellen. Der Bodenfall verwendet den bestehenden `PitGroundLoss`
mit 2 m Bodendicke, vier Zellen, lambda=1.5 W/(m K), rho=1800 kg/m³,
cp=1000 J/(kg K), Anfangsboden 12 °C und Fernrand 10 °C. Er prüft auch
Bodenspeicherung und Fernrandfluss unabhängig. Der native `TransientGroundLoss`
wurde ebenfalls im Quellcode geprüft: Seine eigenen Boden-Substeps halten
die Wassergrenze fest, während die Wasserverluste am Anfang ausgewertet werden.
Eine Wasserbilanz allein beweist daher bei solchen zusätzlichen Boden-Substeps
keine gemeinsame Wasser-Boden-Erhaltung. `PitGroundLoss` verhindert diese
Entkopplung durch seinen separaten RC-Schrittweitengrenzwert.

Kommunikationsintervalle: 37.5, 75, 150 und 300 s, Dauer jeweils 2400 s.
Newton bei 2.34375 s dient als zeitliche Referenz, zusätzlich gegen 1.171875 s
geprüft. Verglichen werden ausschließlich gemeinsame native Endpunkte.
Im Schaltfall beginnt die Ladung bei 600 s und endet bei 1800 s; die
Entladung hängt zusätzlich an einer committed Toptemperaturschwelle von
342 K. Die exogenen Zeiten liegen auf allen Gittern, die thermische Schwelle
kann erst an einer Kommunikationsgrenze erkannt werden. Die Admission bei
315 K Rücklauf ist absichtlich ein unstetiger Gegenfall ohne geschlossenen
fließenden Betriebszweig. Das Labor implementiert dafür keinen Produktionsretry.

## Fehlermaße und Grenzen ihrer Aussage

Für jeden Speicher und jeden Kreis werden unabhängig gemessen:

```text
E_port,i    = sum(dt * m_i * cp * (T_in,i - T_out_mean,i))
D_i         = sum(E_port_interval,i - E_circuit_interval,i)
A_i         = sum(abs(E_port_interval,i - E_circuit_interval,i))
R_storage   = delta_E_storage - sum(E_port,i) + E_loss
R_system    = delta_E_storage - sum(E_circuit,i) + E_loss
            = R_storage + sum(D_i)
```

Die Messdatei enthält D und A für beide Kreise beider Speicher; Fehler zwischen
Speichern, Kreisen und Intervallen werden nicht vor der Absolutbildung
verrechnet. Fehlerhafte explizite Varianten werden ausschließlich im Labor
zur Diagnose weitergerechnet und mit `conservation_pass=false` gekennzeichnet.
`accepted_intervals` zählt hier abgeschlossene Laborintervalle, keine Freigaben
durch Produktionsgates. Das Labor verwendet diagnostisch dieselbe Form der bestehenden
Toleranz `1e-3 J + 1e-8 * scale`; kein Produktionsgate wird geändert. Auch das
Maximum der laufenden internen Bilanzabweichung und die Bodenbilanz werden
berichtet. Das vereinfachte „Gesamtsystem“ sind hier die beiden Speicher und
ihre kapazitätslosen Quellen/Verbraucher; es beinhaltet keine Produktionsrohre,
Kessel oder Gebäudekapazität.

- **Schnittstellenfehler:** D/A und Abweichung zur Newton-Lösung bei gleichem dt.
- **Zeitdiskretisierung:** Schichtabweichung zu feinerem Newton bei identischer
  Modellkonfiguration; darin enthalten sind gehaltene Steuerung, TES-Integration
  und gegebenenfalls unterschiedliche interne Substeps.
- **Physikalischer Modellfehler:** Mit synthetischen Daten nicht quantifizierbar.
  Keine Validierung gegen Messungen, keine Aussage über reale Vermischung,
  Wärmeübergänge oder die Angemessenheit von fünf Schichten. Eine Änderung von
  Eulerverfahren, TVD, Schichtzahl oder Verlustmodell wäre ein eigener Vergleich.

Finite und bilanzierende Resultate werden nicht automatisch als stabil oder
zeitlich aufgelöst eingestuft. Das Labor archiviert Stabilitätswarnungen,
Schrittänderungen der Schichten und bricht bei nichtendlichen beziehungsweise
synthetisch extremen Wassertemperaturen ab. Dieses Kriterium ist kein Beweis
numerischer Stabilität. Maßgeblich sind zusätzlich Verfeinerung und die
Stabilitätsbedingungen des konkreten Teilmodells.

## Messergebnisse

Die vollständigen [Messdaten](tes_coupling_measurements.json) enthalten
848 Kombinationen aus Fall, Verfahren, Intervall und Kopierart, jeweils mit
drei Wiederholungen. Alle Wiederholungen liefern identische Temperaturen,
absolute Schnittstellenfehler und Fehlerstatus. Vollständiges und eingeschränktes
Deepcopy liefern in allen verglichenen Kombinationen dieselben physikalischen
Ergebnisse. Die nativen Spuren liegen lokal unter
`results/tes-coupling-final/`; die portable Messdatei enthält deren Dateinamen
für die Reproduktion, nicht eingebettete Temperaturspuren.

Gemessen wurden Python 3.13, TES-1D 2.1.0, PathSim 0.32.1, NumPy 2.5.5 und
SciPy 1.18.1; genaue Plattform und Quellhashes stehen in der Messdatei.

### Erhaltung und Aufwand

Der simultane Standardfall bei 300 s umfasst acht abgeschlossene Intervalle,
beide Speicher und vollständige Modellkopien. „A maximal“ ist das größere
`A_charge + A_discharge` der beiden Speicher, nicht ihr vorzeichenbehafteter
Gesamtfehler. „Schichtfehler“ betrifft den kleinen Speicher gegenüber Newton
bei identischem Kommunikationsintervall.

| Verfahren | Modelladvances und Modellkopien jeweils | Median (ms) | A maximal (J) | Schichtfehler (K) |
| --- | ---: | ---: | ---: | ---: |
| Newton | 176 | 30.39 | 3.58e-6 | 0 |
| Committed Schichten | 16 | 5.44 | 3.091e9 | 2.491 |
| Momentane Header | 16 | 7.30 | 5.59e-7 | 2.84e-14 |
| PC2 | 32 | 9.92 | 2.001e9 | 3.825 |
| PC3 | 48 | 14.48 | 1.265e9 | 1.163 |
| SciPy Anderson | 208 | 78.31 | 2.69e-3 | 6.49e-12 |
| SciPy hybr | 180 | 29.01 | 0 | 2.84e-14 |

Der Headerpfad reduziert hier die Modellarbeit um Faktor 11 und die gemessene
Laborlaufzeit um ungefähr Faktor 4.2. Das ist keine prognostizierte
Produktionsbeschleunigung. Die drei Newtonzeiten sind 28.97–31.87 ms,
die Headerzeiten 7.23–8.09 ms. Andere Fälle und das reale Routing haben andere
Kosten. SciPy `hybr` ist beispielsweise im Substepfall günstiger als Newton,
aber kein durchgehend schnellerer Ersatz. Anderson benötigt hier zusätzliche
Auswertungen und erzeugt teilweise Konditionierungswarnungen; die letzten
Residuen und Energiebilanzen schließen trotzdem. Alle Warnungen bleiben in
den Messdaten sichtbar.

Ohne Beschränkung auf eine Kopierart ergeben sich keine zusätzlichen
physikalischen Unterschiede. Für die vollständigen Modellkopien gilt:

| Verfahren | Fälle × Intervalle | Abgeschlossen | Erhaltung bestanden |
| --- | ---: | ---: | ---: |
| Newton / Anderson / hybr, jeweils | 60 | 56 | 56 |
| Committed Schichten | 60 | 60 | 12 |
| Momentane Header | 60 | 56 | 48 |
| PC2 / PC3, jeweils | 60 | 60 | 16 |
| Tatsächliche Reservoirenthalpie | 4 | 4 | 4 |

Die vier nicht abgeschlossenen Root-Fälle sind die absichtlich unlösbare
Admission bei allen vier dt. Die Bilanzfehler des Headerpfads liegen bei
aktivierten Substeps (150/300 s), impliziter Integration (alle dt) und im
Reservoirfall mit Substeps. Dessen tatsächliche Energieausgänge schließen
dagegen mit einem Advance pro Speicher. PC2 genügt bei vorgeschriebenen
Einlässen, weil bereits die erste Auswertung die endgültige Speicherantwort
kennt; das ist kein Nachweis für rückgekoppelte Kreise.

Der Gleichstromfall zeigt die Grenze reiner Trajektorienvergleiche:
Committed und Newton haben exakt dieselben Wasserschichten, aber Committed
akkumuliert bei 300 s bis zu **5.056 GJ absolute Schnittstellenfehler** je
Speicher. Im simultanen Fall betragen die signierten Fehler des kleinen
Speichers −500.0 MJ und +521.8 MJ; seine absoluten Integrale sind dagegen
541.8 MJ und 558.3 MJ. Der signierte Systemfehler von nur 21.76 MJ verschleiert
diese wesentlich größeren Einzelabweichungen. Die interne Wasserbilanz ist
zugleich bis auf Rundung geschlossen.

Über sämtliche Laborvarianten liegt das Maximum der laufenden internen
Wasserbilanzabweichung bei 0.001655 J; das Bodenbilanzmaximum ist 7.46e-6 J.
Diese kleinen absoluten Werte sind vor dem großen saisonalen Energieinventar
zu beurteilen. Sie machen die teilweise riesigen Schnittstellenfehler der
expliziten Näherungen nicht akzeptabel.

### Zeitliche Genauigkeit und Schalten

Maximale Abweichung einer Schicht des ersten Speichers von Newton bei
2.34375 s, jeweils mit Newton-Kopplung am gröberen Intervall:

| Fall | 37.5 s (K) | 75 s (K) | 150 s (K) | 300 s (K) |
| --- | ---: | ---: | ---: | ---: |
| Reine Ladung | 0.480 | 0.786 | 1.478 | 4.005 |
| Simultan | 0.163 | 0.311 | 0.596 | 1.364 |
| Hochdurchsatz mit Substeps | 1.620 | 3.964 | 2.637 | 3.537 |
| Implizites TES | 0.156 | 0.316 | 0.618 | 0.946 |
| Controllerwechsel | 0.577 | 0.485 | 1.089 | 2.744 |
| Beide Speicher saisonal groß | 1.41e-5 | 2.91e-5 | 5.91e-5 | 1.19e-4 |
| Reservoir, Hochdurchsatz | 2.317 | 6.120 | 6.033 | 5.621 |
| Hochdurchsatz ohne Stabilitätssubsteps | 1.620 | 3.964 | 8.809 | 21.618 |

Nichtmonotone Abweichungen sind hier relevant: Substepzahl und gehaltene
Kreisrandbedingungen ändern sich diskret, ebenso die temperaturabhängige
Schaltung. Interne Stabilitätssubsteps machen aus einem grob gehaltenen
Kreis keine zeitlich fein aufgelöste gemeinsame Simulation. 37.5 s ist in den
Hochdurchsatzfällen noch keine hinreichend feine Referenz.

Die zusätzliche Halbierung von 2.34375 auf 1.171875 s ändert die kleinen
Speicherschichten maximal um 0.073 K, im Reservoirfall um 0.067 K. In den
übrigen stetigen Fällen bleibt sie unter 0.017 K. Im Schaltfall beträgt sie
0.023 K. Beide feineren Lösungen bestehen die Erhaltungsgates in allen
lösbaren Fällen. Diese Differenzen sind eine verbleibende Referenzunsicherheit,
keine mathematische Fehlerschranke.

Auch die Energiedifferenzen sind separat archiviert. Im Hochdurchsatzfall
weicht die kleine Speicher-Ladeenergie bei 300 s um +6.089 MJ vom 2.34375-s-
Lauf ab, obwohl die Schnittstelle konservativ geschlossen ist. Die weitere
Referenzhalbierung ändert diese Energie noch um 0.252 MJ. Der große Speicher
im Reservoirfall hat bei 300 s +20.58 MJ Ladeenergieabweichung, gegenüber
noch 0.081 MJ zwischen den beiden feinsten Referenzen. Diese zeitlichen
Abweichungen werden nicht als Schnittstellenfehler verbucht.

Im Controllerfall endet die Entladung des kleinen Speichers mit 2.34375 s
bei 609.375 s, mit 1.171875 s bei 610.546875 s. Bei 37.5 s geschieht das erst
bei 637.5 s, bei 75/150/300 s bereits bei 600 s. Gleiche Schaltzahlen würden
diese Zeitfehler nicht zeigen. Die exogenen Ladestarts/-stopps bei 600/1800 s
werden auf allen Gittern exakt getroffen. Im Admissionsgegenfall existiert
auch bei feineren Intervallen keine gemeinsame Lösung; blindes Verkleinern
der Schrittweite ersetzt keinen definierten Betriebszweig.

### Kosten der geprüften Klonoptimierung

Median der Newton-Laborschleife bei 75 s über dieselben 2400 s:

| Fall | Vollständiges Deepcopy (ms) | Geprüftes Teilen (ms) |
| --- | ---: | ---: |
| Simultan | 113.70 | 103.05 |
| Transienter Boden | 143.09 | 130.67 |
| Implizites TES | 89.05 | 79.25 |
| Hochdurchsatz | 116.09 | 103.16 |

Die Einsparung beträgt hier etwa 9–11 % der instrumentierten Laborschleife.
Das ist eine überschaubare Ergänzung zur Reduktion der Residualauswertungen,
kein Ersatz dafür. Eine anfängliche Variante fragte die installierte Version
bei jedem Klon über Paketmetadaten ab und war dadurch deutlich langsamer;
die finale Messung prüft die Version einmal beim Laden. Kopier- und
Advancezähler sowie die physikalischen Ergebnisse sind durch diese Änderung
unverändert. Zeitspannen und alle Wiederholungen stehen in den Rohmessdaten;
für eine Produktionsfreigabe fehlen weiterhin dessen vollständige Betriebszweige.

## Zustandsbesitz und sichere Trialbehandlung

| Kategorie | Gepinnte Implementierung | Konsequenz für Trials |
| --- | --- | --- |
| Physikalischer Zustand | `StorageState.temperatures`, `time`, `T_headspace`, `loss_state` | Vollständig privat halten; ein abgelehnter Trial darf nichts davon übernehmen. `StorageState.copy()` kopiert beide Arrays. |
| Boden und Verlustintegrale | Native Bodentemperaturen in `loss_state`; `PitGroundLoss` legt zusätzlich kumulierte Luft-/Fernrandenergien dort ab. | Auch diese Zellen gehören zum Commit; nicht nur Wasser rollbacken. |
| Verlustmodell | Typ, Parameter, Anfangsfelder, Flächen; `config.loss_model` und `_loss_model` können dasselbe Objekt referenzieren. | Aliasbeziehung im privaten Klon erhalten. Benutzerdefinierte `advance`-Modelle können dagegen ihren Zustand im Objekt halten (`_loss_kind="legacy"`). |
| Numerische Caches | `_fluid_cache`, `_fluid_const_cache`, `_K_cond_cache`, `_soc_cache`, `_port_weight_cache`; in `_FluidState` kann `C_array` lazy entstehen. | Keine beliebigen flachen Kopien dieser Objektgraphen. Auch `get_stored_energy()` und Beobachtungsberechnungen können Caches füllen. |
| Diagnostik | `_mass_balance_warned`, Arbeitszähler im Adapter | Von physikalischem Commit unterscheiden; bei vollständigem Modellfingerprint trotzdem private Warnflags nötig. |
| Design | Geometrie, Stoffwerte, Diffusor, vorab berechnete Flächen/Volumina/Leitwerte | Im Standard-Step nur gelesen, aber Python-Objekte und Arrays sind technisch veränderbar. Teilen nur unter ausdrücklich eingefrorenem Design. |

Die Bibliothek garantiert und die Regression prüft, dass `step` den übergebenen
Standardzustand nicht verändert. Für geprüfte Standardmodelle ist deshalb ein
vollständiger Modell-Deepcopy nicht grundsätzlich physikalisch erforderlich.
Ein zusätzlicher `state.copy()` ist beim Standard-Step häufig redundant;
der bestehende Adapter belässt ihn bewusst als Schutz am externen Vertrag.
Die Behauptung „step ist rein, daher genügt state.copy“ wäre für den gesamten
Modellgraphen dennoch falsch: Caches und Legacy-Verlustmodelle sind Gegenbeispiele.

Der isolierte `audited_clone` benutzt weiterhin `deepcopy`, teilt jedoch per
Memo nur die ausdrücklich geprüften Geometriearrays sowie die exakten Klassen
`CylinderGeometry`, `ConstantFluidProperties` und `PointDiffusor`. Konfiguration,
Loss-Objekt, dessen Anfangsfelder, alle Dictionaries, Caches und Listen bleiben
privat. Akzeptiert werden nur `ConstantAmbientLoss` und der bestehende
`PitGroundLoss`; unbekannte Mitarbeiterklassen werden zurückgewiesen. Interne
Aliasbeziehungen bleiben durch einen gemeinsamen Deepcopy erhalten.

**Sicherheitsurteil:** Für genau den geprüften Pin und eingefrorenes Design
ist dieses eingeschränkte Teilen numerisch äquivalent und transaktional
prüfbar. Es ist kein allgemeiner öffentlicher Klonvertrag. Die Versionsprüfung
allein erkennt keine lokal veränderte Bibliothek; die archivierten Quellhashes
sind zusätzlich zu prüfen. Produktionsreife erfordert eine explizite Allowlist
pro Bibliotheksrevision oder eine öffentliche Snapshot-/Clone-API des Anbieters,
Schreibschutz für geteilte Designarrays und Tests für alle dort zugelassenen
Mitarbeiterklassen. Nicht geprüft: andere Geometrien, temperaturabhängige Fluide,
Uniform-/kundenspezifische Diffusoren, Legacy-Verluste und aktive Wärmetauscher
oder Headspace im optimierten Klon. Keine Freigabe für parallele Zugriffe auf
ein gemeinsam mutierbares Modell.

Die Tests vergleichen committed Modell- und Zustandsfingerprints vor/nach
Auswertung und Verwerfen, wiederholen denselben Trial einschließlich
Bodenfeld und stellen nach Commit durch Reset beide Ausgangsspeicher wieder
her. Zusätzliche Tests verändern private Konfiguration, Cache und
Loss-Anfangsfelder und prüfen deren Isolation. Die bestehenden echten
PathSim-LTE-/Event-Rollbacks bleiben als Integrationsregression erhalten;
das neue Labor erzeugt selbst keine PathSim-Akzeptanzentscheidungen.

## Entscheidungskriterien für eine spätere Integration

1. **Explizite Einzelsteps, geschlossene momentane Hydraulik:** Header und
   kapazitätslose Kreiskennlinien getrennt lösen; TES einmal fortschreiben.
   Inaktive Auslässe und Eingangsschichtbeobachtungen getrennt behandeln.
   Tatsächliche Portenergien unabhängig mit den Kreisenergien prüfen.
2. **Bekannte Einlasstemperaturen ohne rückgekoppelte Leistungsanforderung:**
   Ein TES-Advance kann genügen, wenn die Gegenseite die tatsächliche
   ausgetauschte Enthalpie physikalisch übernimmt. Nicht auf Solarleistung,
   geforderte Verbraucherleistung oder einen bereits bilanzierten
   Speichertransfer übertragen.
3. **Interne Substeps, implizites TES oder andere dynamische Auslassabhängigkeit:**
   Intervallkonsistenz iterativ schließen. Alternativ Kommunikationsintervalle
   soweit reduzieren, dass die expliziten Einzelstepbedingungen nachweislich
   gelten und die Zeitverfeinerung bestanden wird. Die bloße Größe eines
   saisonalen Speichers reicht als Begründung nicht, weil Header kopplungsstark
   bleiben können.
4. **Gegengleiche Flüsse mit schwacher thermischer Dämpfung:** Einen etablierten
   Root-Solver oder den Referenz-Newton verwenden. Ein fixes Budget von zwei
   oder drei Korrekturen bietet keine Erhaltungsgarantie. Bei Budgetende
   Residual prüfen und gegebenenfalls zurückfallen beziehungsweise dt verkleinern.
5. **Controller-/Admissionswechsel:** Betriebszweig explizit festlegen und
   diskreten Zustand erst gemeinsam committen. Eine fehlende Nullstelle am
   Schalter ist kein gewöhnlicher Genauigkeitsfehler. Vorhandenes geschlossenes
   Ladezweig-Retry beibehalten; eine neue Strategie muss diesen Fall erneut
   im tatsächlichen Routing bestehen. Ereignisse an bekannten Zeiten weiterhin
   durch PathSim treffen lassen. Kleinere Intervalle dienen zusätzlich der
   Auflösung von Temperaturhysterese und können erforderlich bleiben, selbst
   wenn alle Energiegates schließen.
6. **Zeitliche Güte:** 300 s sind keine allgemeine Freigabe für kleine Buffer
   oder Schaltregelungen. Temperatur- und Energiereferenz sowie Schaltzeiten
   getrennt beurteilen. Ein Verfahren mit null Schnittstellenfehler kann
   trotzdem große zeitliche Fehler haben.

Eine spätere adaptive Auswahl darf diese Kriterien nur auf den gesamten
gekoppelten Betriebszweig anwenden. Zwei getrennt „konservative“ Speicher-
advances erzeugen noch keinen gemeinsamen konservativen Speichertransfer.
Ein automatischer Fallback ist hier nur vorgeschlagen, nicht implementiert.

## Vorgeschlagener generischer Vertrag für externe Modelle

Dies ist ein Vorschlag, keine Änderung der aktuellen Architekturinterfaces.
Zeitsteuerung, Ereignisse und Akzeptanz verbleiben bei PathSim.

| Operation / Daten | Erforderliche Semantik |
| --- | --- |
| Designbeschreibung | Unveränderliche Parameter mit Einheiten, Fluid-/Enthalpiereferenz, Geometrie und Revisionsfingerprint. |
| Vollständiger Zustand | Uhr, physikalische Felder, verlustmodellinterne Zustände und gegebenenfalls für Reproduzierbarkeit nötige numerische Historie; unabhängig kopier-/serialisierbar. |
| `observe(state)` | Momentane Speicherbeobachtungen; ausdrücklich keine Intervallmittel. |
| `observe_ports(state, boundary)` als optionale Fähigkeit | Momentane tatsächliche Portenthalpien einschließlich unmittelbarer Mischung, ohne dynamischen Advance; Abhängigkeit von aktuellen Einlässen und Flüssen explizit. |
| `trial(state, t_start, dt, held_boundary)` | Privates Kandidatenobjekt, Endzustand und tatsächlicher Endzeitpunkt; committed Modell, Eingaben und Zustand bleiben unverändert. Kein verstecktes Akzeptieren. |
| Austauschresultat | Pro Port signierte integrierte Masse und Enthalpie, ggf. Verlust-/Quellenenergien; zusätzliche Mitteltemperaturen nur mit definierter Gewichtung. Inaktive Ports besitzen stabile IDs. |
| Numerical capabilities | Verfahren, Substeps, Gültigkeits-/Stabilitätsgrenzen und Auslasssemantik; optionale Fehlerschätzung/Sensitivität separat. „Keine Fehlerschätzung“ explizit melden. |
| Commit / Discard | Beide Speicher, externe Modellinternas, Controller und Energieintegrale atomar übernehmen oder verwerfen; Kandidat gehört genau zu Zustand, Randwerten, Betriebszweig und dt. |
| Clone / Snapshot | Herstellerdefinierte Teilung unveränderlicher Daten; private Caches und Aliasregeln dokumentiert. Unbekannte Erweiterung fällt auf vollständige Isolation zurück. |
| Diagnose | Tatsächliche Advances/Substeps/Kopien und Solverkosten getrennt von physikalischen Integralen. Fehlversuche dürfen Arbeitszähler erhöhen. |

Ein integriertes Energiepaket ist ein tatsächlicher physikalischer Austausch,
keine nachträgliche Bilanzkorrektur. Die angeschlossene Komponente muss genau
diesen Austausch in ihrer eigenen Dynamik verwenden oder eine gemeinsam
konsistente Lösung finden. Bei wechselnden Stoffwerten und Flüssen ist
`dt*m_dot*cp*T_mean` kein allgemeiner Ersatz für das Enthalpieintegral.

## Reproduktion und verbleibende Grenzen

```bash
uv run --locked --extra tes-1d python scripts/investigate_tes_coupling.py \
  --output results/tes-coupling-repeat --repeats 3
uv run --locked pytest tests/test_tes_coupling_investigation.py
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked pytest
```

Das Ausgabeverzeichnis muss neu sein. `measurements.json` enthält Parameter,
Versions-/Quellhashes, alle drei Laufzeiten je Vergleich, Zähler (Modellkopien, nicht die zusätzlich intern angelegten
Zustandsarrays),
Bilanzabweichungen, zeitliche und gleichschrittige Referenzvergleiche,
Schaltzahlen und Warnungen. Je Methode/Intervall/Kopierart bleibt eine native
Temperaturspur erhalten. Die feineren Referenzen werden neu berechnet und
ihre gegenseitige Temperaturabweichung archiviert. Die feine Lösung ist eine
numerische Referenz, keine exakte physikalische Lösung. Das Datum der Datei
ist kein Ergebnis eines neuen Jahreslaufs.

Keine privaten Wetter- oder Betriebsdaten sind erforderlich. Laufzeiten messen
die synthetische Intervallschleife einschließlich Instrumentierung und
Bilanzierung, ohne Imports, Modellaufbau und Dateiexport. Drei serielle
Wiederholungen im selben Prozess sind keine unabhängigen neuen Prozesse und
keine belastbare Prognose der Tempelhof-Jahreslaufzeit. Die Unterzeiten `copy_s`/`advance_s` stammen aus der ersten Wiederholung,
die Gesamtlaufzeit besitzt alle Wiederholungen und ihren Median.
Warnungserfassung und zusätzliche Substepdiagnostik verursachen Overhead; besonders kleine
Zeitunterschiede sollten nicht überinterpretiert werden.

Offen bleiben insbesondere die Übertragung des schnellen Headerpfads auf alle
Produktionsbetriebszweige, echte Collector-/Netzflusskennlinien, Kesselstarts,
Limitierung der Speicherentnahme, langfristige Schichtung und eine
Jahres-/Saisonvalidierung. Der unabhängigen Junction-Untersuchung wird keine
Implementierung vorweggenommen. Eine allgemeine öffentliche TES-Portbeobachtung
oder ein vollständiger Snapshot-/Restore-Vertrag würde die vorgeschlagene
Trennung wesentlich erleichtern.

Abschließende Prüfung im vorhandenen Arbeitsbaum: `uv run --locked ruff check .`
und `uv run --locked ruff format --check .` bestanden; `uv run --locked pytest`
meldet **868 bestanden**, einschließlich **46 neuer Untersuchungsregressionen**.
Drei erwartete Warnungen betreffen bestehendes Plot-Downsampling.
Die synthetische Thermal-Loop-YAML wurde zusätzlich validiert und über
`enersyslab simulate` ausgeführt; alle Bilanzprüfungen bestanden.
Die Benchmarks liefen vor diesen Tests, ohne parallel von dieser Untersuchung
gestartete Tests oder Simulationen. `UV_CACHE_DIR` und `MPLCONFIGDIR` wurden
auf beschreibbare Verzeichnisse unter `/tmp` gesetzt. Quellen-/Lockhashes der
finalen Messung stimmen mit den anschließend geprüften Dateien überein.

## C1 follow-up: native lifecycle and the external interval contract

The separate [C1 architecture investigation](pathsim_architecture_investigation.md)
uses this proposed contract as its starting point. Its isolated executable
adapter separates immutable design, committed model/state, instantaneous layer
observations, held net-port boundaries, private candidates, withdrawal means,
signed mass/enthalpy integrals, capabilities, commit and discard. It preserves
full model isolation and the unchanged production Newton reference.

C1 verifies that native PathSim algebraic iteration has instantaneous semantics;
a thin adapter must coordinate external communication-interval trials through
`buffer/step/revert/sample`. It demonstrates externally mixed explicit single
steps, iterative substep/implicit TES responses and real native step rejection.
These experiments do not authorize replacing the production strategy, collapsing
arbitrary nozzles, relaxing conservation gates or choosing strategies adaptively.

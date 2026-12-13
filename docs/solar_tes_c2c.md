# C2c: Inverse und abgetastete Solarregelung mit TES

**Ergebnis: Der Wochenvergleich ist durch algebraische Nichtkonvergenz blockiert.**
A und C scheitern in der unveränderten C2b-Anlage am ersten Tag; 30 s statt
75 s beheben das Problem nicht. Deshalb liegt weder ein gültiger Wochenlaufzeit-
noch ein Wochenertragsvergleich vor. Ein relevanter Laufzeitvorteil von C bei
hinreichend vergleichbarem Solarertrag ist **nicht nachgewiesen**.

Stand: 13. Dezember 2026. Basis: C2b `7cbc3d5`; eigener Branch `investigate/solar-tes-c2c`, Worktree
`/tmp/enersyslab-c2c`. Produktionsruntime, physikalische Modelle, Kopplung,
Solver und bestehende Konfigurationsverträge wurden nicht geändert.

## Versuchsaufbau

Die vorhandene modulare Zweiknotenanlage wird ausschließlich über
[Anlagen-YAML](../examples/solar_tes_comparison/plant.yaml),
[Regler A](../examples/solar_tes_comparison/controls_a.yaml),
[Regler C](../examples/solar_tes_comparison/controls_c.yaml) und eine
[Szenariovorlage](../examples/solar_tes_comparison/scenario_template.yaml)
konfiguriert. Keine zusätzliche Python-Referenzanlage.

- 200 m² Apertur; provisorische Solar-70-Koeffizienten η₀=0,78,
  a₁=3,5 W/(m² K), a₂=0,015 W/(m² K²); IAM=1.
- TES: 100 m³, 5 m hoch, sechs Schichten, implizites TES-1D, Upwind,
  Anfangsprofil oben nach unten 65/60/55/50/45/40 °C.
- Je 50 m Vor-/Rücklaufrohr, 0,3 W/(m K), konstante Umgebung 20 °C.
- Verbraucher: 15 kW, eigener Fluss 0,4 kg/s, Anforderung 65 °C,
  Mindestrücklauf 40 °C. Untertemperatur reduziert die tatsächliche Abgabe.
- Solaranforderung 70 °C, Ladefreigabe durchgehend wahr; Zielreserve 5 K,
  Quellenmaximum 95 °C, Flussgrenzen 0,05–2 kg/s, Reglerabtastung 75 s.
  C: vorhandene Vorsteuerung + PI, Kp=0,004 kg/(s K), Ki=0,000004 kg/(s² K).
  Keine Parametrierungsserie; die A/C-Reglerdateien unterscheiden sich nur
  im Variantenfeld. Keine Änderung von Wetter, Anfangszustand oder Verbraucher.

Diese Größenordnung erzeugt solarrelevante Temperaturhübe, eigenständige
Verbraucherströmung sowie tatsächliche Speicherentnahme und -beladung.
Sie bildet keine vollständige Tempelhof-Anlage nach. TES-Wärmeverluste sind im
begrenzten C2b-Adapter null; Rohrverluste werden separat bilanziert.

Wetter: vorhandenes DWD TRY2015 für Tempelhof, vorbereitete Süd/30°-Einstrahlung,
**12. Juli 00:00 bis 19. Juli 00:00 MEZ**, abstraktes Nichtschaltjahr ohne
Sommerzeit. Die zentrale Juliwoche wurde vor der Simulation festgelegt.
38,303 kWh/m² Wocheneinstrahlung, Tageswerte 3,196–7,756 kWh/m²;
Tagesmittel 5,472 gegenüber 5,070 kWh/m² im gesamten Juli (+7,9 %).
Damit sind schwache und starke Tage enthalten; eine statistische
Repräsentativität für Jahresertrag oder reale Einzeljahre ist nicht belegt.

Die Offline-Vorbereitung erhält stündliche Einstrahlungsmittel exakt.
Die bestehende lineare Temperaturinterpolation wird offline an den Mittelpunkten
von 300-s-Intervallen abgetastet und darin gehalten. Beide Varianten und beide
Schrittweiten erhalten dieselbe Reihe. Das ist eine deklarierte Approximation
auch im 30-s-Lauf, keine neu implementierte Wetterverarbeitung im Runtime.
Quellenchecksummen, Geometrie, Paketversionen und Konfigurations-/Codehashes stehen
in den [Wochenversuchen](solar_tes_c2c_measurements.json) und den
[gemeinsamen Anfangsläufen](solar_tes_c2c_common_prefix.json); Wetterzeilen und vollständige Abbruchinputs bleiben lokal.

## Messung und Ergebnisse

[Reproduktion und Befehle](../examples/solar_tes_comparison/README.md).
Der Messadapter ruft ausschließlich `load_modular` und `build_modular` auf.
Gemessen wird `Runtime.run()` inklusive Reset, Aufzeichnung, leichter Zähler und
aller Bilanzprüfungen, ohne YAML-Laden, Aufbau oder Export. Der vollständige
Rollback-Fingerprint des C1-Auditharness ist ausgeschaltet: Er speichert wachsende
Historientupel quadratisch. Numerik, native PathSim-Ereignisse und physikalische
Akzeptanzprüfungen bleiben aktiv. Die Werte sind deshalb nicht direkt mit einer
CLI-Laufzeit inklusive vollständiger Audit-Snapshots vergleichbar.

Jede Konfiguration wurde dreimal ausgeführt, Reihenfolge A/C abwechselnd.
Alle zwölf Wochenversuche scheitern reproduzierbar mit
`Algebraic group did not converge`. Die Werte bis zum Abbruch sind
**Teilergebnisse mit unterschiedlichen Zeitgrenzen**, keine Wochenkennzahlen.

| Variante/max. s | Abbruch nach h | Zeit bis Abbruch s, Median (Spanne) | Solar kWh | TES laden / entladen kWh | Rohre kWh |
| --- | --- | --- | --- | --- | --- |
| A/75 | 12.08333 | 4.175 (4.087–4.208) | 34.126470 | 2.876470 / 136.934418 | 3.239028 |
| C/75 | 10.04167 | 3.146 (3.008–3.240) | 0.317163 | 0.004663 / 137.192588 | 0.031739 |
| A/30 | 12.08333 | 12.488 (12.420–12.793) | 34.125906 | 2.875906 / 136.951623 | 3.239044 |
| C/30 | 10.04167 | 8.999 (8.706–9.131) | 0.317168 | 0.004668 / 137.209828 | 0.031739 |

Ein zusätzlicher, für alle vier Konfigurationen vollständig erfolgreicher Lauf
endet an derselben Grenze **36 150 s = 10 h 2 min 30 s**; auch dieser wurde
je dreimal gemessen. Er enthält fast ausschließlich Nacht und den ersten
Solarstart, ist also kein Ersatz für die Juliwoche. Über identische Zeitgrenzen:

| Gemeinsame Grenze 36 150 s | A/75 | C/75 | A/30 | C/30 |
| --- | --- | --- | --- | --- |
| Solar nutzbar kWh | 0.653009 | 0.317163 | 0.653000 | 0.317168 |
| Kollektorwärme kWh | 0.715984 | 0.348902 | 0.715975 | 0.348907 |
| TES laden kWh | 0.028009 | 0.004663 | 0.028000 | 0.004668 |
| TES entladen kWh | 136.934418 | 137.192588 | 136.951623 | 137.209828 |
| Rohrverluste kWh | 0.062975 | 0.031739 | 0.062975 | 0.031739 |
| Verbraucher geliefert kWh | 137.559418 | 137.505088 | 137.576623 | 137.522328 |
| Verbraucher angefordert kWh | 150.625000 | 150.625000 | 150.625000 | 150.625000 |
| Laufzeit Median s (3 Wdh.) | 2.798 | 2.877 | 8.415 | 8.917 |

Im gemeinsamen Anfangsfenster ist C bei 75 s rund 2.8 % und bei 30 s
rund 6.0 % langsamer. Diese kurzen Nacht-/Anlaufläufe erlauben keine
Hochrechnung auf die vollständige Woche.

Nutzbarer Solarertrag bezeichnet die tatsächliche Lieferung des Solarzweigs an
die Header: Kollektorwärme minus beide Rohrverluste. TES-Be-/Entladung ist der
positive/negative **Netto-Portenergieaustausch je akzeptiertem Intervall**.
Direktverbrauch und gleichzeitige Kreislaufströmungen werden nicht als fiktive
TES-Beladung gezählt. Verbraucherwärme enthält Anfangsinventar und ist kein
Solarherkunftsnachweis.

| Gemeinsame Grenze 36 150 s | A/75 | C/75 | A/30 | C/30 |
| --- | --- | --- | --- | --- |
| Solarlieferung aktiv s | 150.0 | 75.0 | 150.0 | 75.0 |
| Flusswunsch ohne Lieferung s | 0.0 | 3675.0 | 0.0 | 3675.0 |
| Solar unter 70 °C bei Lieferung s | 0.0 | 0.0 | 0.0 | 0.0 |
| Solarlieferung min.–max. °C | 79.088–79.090 | 80.472–80.472 | 79.087–79.089 | 80.470–80.470 |
| Verbrauchervorlauf unter 65 °C s | 36000.0 | 36075.0 | 36000.0 | 36075.0 |
| Ladefreigabe wahr s | 36150.0 | 36150.0 | 36150.0 | 36150.0 |

Die kleinere Schrittweite ändert den Solarertrag auf der gemeinsamen Anfangszeit
um weniger als 0,00001 kWh, die Verbraucherabgabe um etwa 0,017 kWh.
Die Abbruchzeitpunkte bleiben identisch. Das spricht gegen eine bloße Heilung
über die grobe Schrittweite; es beweist weder Wochenkonvergenz noch allgemeine
zeitliche Genauigkeit. Die Reglerabtastung bleibt 75 s, die tatsächlichen Schritte
im feineren Lauf sind 15–30 s.

## Arbeitszähler und Bilanzen

| Gemeinsame Grenze 36 150 s | A/75 | C/75 | A/30 | C/30 |
| --- | --- | --- | --- | --- |
| Kollektorauswertungen | 1482 | 8701 | 2434 | 24171 |
| Äußere Residualaufrufe | 3374 | 3374 | 10122 | 10122 |
| Innere Header-Residualaufrufe | 65722 | 65637 | 197166 | 196911 |
| TES-Advances | 3856 | 3856 | 11568 | 11568 |
| TES-Modellkopien | 3856 | 3856 | 11568 | 11568 |
| Akzeptierte Intervalle | 482 | 482 | 1446 | 1446 |

**C führt keine inverse Massenstromsuche aus. A führt sie ebenfalls nicht in der
äußeren Speicherkopplung aus:** Die inverse Funktion wird nur an Reglerzeitpunkten
aufgerufen, einschließlich Initialisierung beim Reset. Ein instrumentierter
Aufrufwächter zählt bei beiden Varianten null inverse Aufrufe innerhalb der
Assembly-Auswertung. Bei A sind es im gemeinsamen Zeitfenster 483 Aufrufe am
Regler, bei C null. Die Entkopplung ist bereits Teil von C2b.

Die TES-Advances und äußeren Residualaufrufe sind auf der gemeinsamen Anfangszeit
identisch. C benötigt hier sogar mehr Kollektorauswertungen: Die stationäre
Prüfung des gehaltenen Flusses erfolgt auch für später abgewiesene
Warmup-/Lieferwünsche; A kann einen Nullfluss halten. Der erwartete große Vorteil
durch Entfernen einer inversen Suche aus jedem TES-Residual ist somit in dieser
Arbeitsbasis nicht verfügbar. Die gemessenen kurzen Anfangslaufzeiten begründen
keine relevante Wochenbeschleunigung.

Über alle protokollierten akzeptierten Teilläufe beträgt das maximale absolute Gesamtenergieresiduum 0.000823438 J, die maximale kumulierte absolute TES-Schnittstellenabweichung 8.17264e-06 J und die maximale kumulierte absolute Einzelkomponentenabweichung 7.79937e-06 J.

Alle akzeptierten Intervalle bestehen weiterhin die vorhandenen unabhängigen
Komponenten-, TES-Port- und Gesamtenergiegates; Massenresiduum null.
Toleranzen: 1e-3 J + 1e-8 · Energieskala, Temperaturabschluss 1e-10 K.
Nichtkonvergierte Versuche gehen nicht in die akzeptierte Energie-/Zeitbilanz ein;
ihre Arbeit geht in die Zähler ein. Erfolgreiche Erhaltung bis zum Abbruch ist
kein Nachweis eines vollständigen oder zeitlich genauen Wochenlaufs.

## Abbruchdiagnose und Folgeaufgabe

Die [Abbruchdiagnose](solar_tes_c2c_root_diagnosis.json), gespeicherten Zustände
und das reproduzierbare `diagnose`-Kommando prüfen
lediglich den fehlgeschlagenen algebraischen Teilabschluss bei festen
TES-Entnahmemitteln. Alternative Startwerte sind eine Diagnose, kein Fallback
und keine fortgesetzte integrierte Lösung.

- A/75 s: letzter Headerresidualbetrag 2.359e-10 K; 1 weiterer/erneut auffindbarer algebraischer Abschluss bei alternativen Startwerten innerhalb der bestehenden Toleranz.
- C/75 s: letzter Headerresidualbetrag 3.13724 K; 1 weiterer/erneut auffindbarer algebraischer Abschluss bei alternativen Startwerten innerhalb der bestehenden Toleranz.
- A/30 s: letzter Headerresidualbetrag 2.37151e-10 K; 1 weiterer/erneut auffindbarer algebraischer Abschluss bei alternativen Startwerten innerhalb der bestehenden Toleranz.
- C/30 s: letzter Headerresidualbetrag 3.13937 K; 1 weiterer/erneut auffindbarer algebraischer Abschluss bei alternativen Startwerten innerhalb der bestehenden Toleranz.

Bei A liegt der letzte Fehler nur knapp über der Akzeptanzgrenze; bei C ist er
um Größenordnungen größer. Damit sind Initialisierung und Abbruchverhalten
konkrete Ansatzpunkte. Aus der Diagnose folgt keine allgemeine Existenzaussage
für jede Freigabegrenze oder eine geprüfte Reparatur der TES-Kopplung.

Separate Folgeaufgabe vor einem erneuten C2c: robusten algebraischen Abschluss
bei der stationären Lieferfreigabe prüfen, insbesondere Startwertabhängigkeit,
Skalierung/Abbruchkriterien und diskontinuierliche Zulassungszweige. Fehlerfälle
synthetisch isolieren; eine Lösung muss die vorhandenen Bilanz- und
Rollbackverträge erfüllen. Nicht pauschal die Toleranzen lockern oder
Energie-/Zulassungsgates umgehen. Danach dieselben vier YAML-Wochenläufe erneut
messen. Außerdem den vollständigen Audit-Fingerprint für lange Läufe begrenzen;
das ist eine getrennte Diagnose-/Speicherfrage, keine Reglerverbesserung.
Keine dieser größeren Änderungen wurde für die Studie vorgenommen.

## Empfehlung für C3

**Noch keine Freigabe einer bevorzugten Variante für die weitere
Solar-70-Modellierung oder die Tempelhof-Migration.** A als bestehende
Vergleichsreferenz behalten; C vorerst als experimentelle Alternative führen.
Das ist eine Entscheidung aufgrund der tatsächlich gescheiterten integrierten
Läufe, keine Aussage über einen grundsätzlich besseren Regler.

Der Ertragsunterschied ist hinsichtlich Modell-/Parameterunsicherheit **nicht
bewertbar**: Es fehlt der vollständige gemeinsame Sonnenbetrieb. Auch ein kleiner
absoluter Unterschied der Anfangszeit darf nicht zu einem vertretbaren
Wochenertragsverlust erklärt werden. C3 benötigt zuerst den robusten Abschluss
und anschließend den identischen integrierten Wochenvergleich.

Bei Tempelhof bleiben zusätzlich die provisorische Kollektorkennlinie, fehlende
spezifische IAM-Kalibrierung, stationäre Freigabe ohne Warmup-Inventar, fehlende
Boden-/Speicherverluste dieses Adapters, idealisierte Header und Verbraucher,
fehlende Pumpenstrom-/Hydraulikmodelle sowie die noch nicht enthaltene
Mehrspeicher-/Kessel-/Prioritätsregelung zu berücksichtigen. Keine Übertragung
dieser Anfangserträge auf Solar-70-Jahresertrag oder solaren Deckungsgrad.

## Prüfstatus

- `uv run --locked ruff check .`: erfolgreich.
- `uv run --locked ruff format --check .`: erfolgreich.
- `uv run --locked pytest`: **1117 bestanden, 1 optionaler Skip**
  (`pyinstrument`), 3 bestehende Plotbudget-Warnungen; TES-1D installiert.
- Drei neue synthetische Tests prüfen Ertrags-/TES-Abgrenzung, Messzähler,
  Trennung der inversen Suche und Erhaltung des akzeptierten Ledgers bei Abbruch.
- Bestehendes synthetisches Thermal-Loop-YAML validiert und simuliert:
  Bilanzen OK. Alle vier generierten Wetter-YAMLs erfolgreich validiert.
- Direkte `simulate-modular`-CLI mit `a_75.yaml`: dokumentierte algebraische
  Nichtkonvergenz reproduziert (Exit 1). Die zwölf Wochenversuche sind ebenfalls
  erwartungsgemäß fehlgeschlagen; zwölf gemeinsame Anfangsläufe erfolgreich.
- A/C-Konfigurationen maschinell auf Gleichheit außer Variantenfeld geprüft;
  Messdatei-/Codehashes und alle 24 Läufe geprüft.

Die vollständige Suite verwendet die bereits lokal vorhandenen Wetterdateien
über einen temporären `data`-Symlink nach `/tmp/enersyslab-integration/data`.
Er wurde anschließend entfernt. Die bekannte Wetterdateiabhängigkeit bestehender
Tests bleibt bestehen; weder Wetterdaten noch vorbereitete Wetter-YAMLs sind
Teil des Commits. Logs: `/tmp/enersyslab-c2c-pytest.log` und lokale
`results/c2c/`. Keine Abhängigkeiten geändert; `uv.lock` unverändert.

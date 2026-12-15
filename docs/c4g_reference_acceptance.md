# C4g – Abnahme des integrierten Solar-70-Referenzmodells

Stand: 15.12.2026. **Technische Jahresausführbarkeit und Erhaltung bestanden;
Solites-Übereinstimmung und eingeschwungener Zustand nicht nachgewiesen.**
300 s ist für die untersuchten Energiegrößen plausibel, nicht für eine lokale
Puffergenauigkeit von 0,1 K zertifiziert. Es wurde ein TRY2015-Jahr gerechnet,
keine Kalibrierung und kein weiterer physikalischer Jahreslauf durchgeführt.

Die vollständigen Zahlen, Prüfsummen, Anfangszustände, effektiven Einstellungen,
Arbeitszähler und Einzeldefizite stehen in der
[kompakten Evidenz](evidence/solar70_c4g_acceptance.json).
Große CSV-Dateien bleiben lokal unter `/tmp/c4g-acceptance/` (Jahresarchiv 407 MiB).

## Reproduzierbarkeit und Umfang

Laufkern: **`7812b38350b65a7d57241ce036dd8cdb8f8c6356`** (C4f).
Arbeitsbranch: `acceptance/c4g-reference`; eigener Worktree
`/tmp/enersyslab-c4g`, angelegt aus einer lokalen Git-Kopie, da das ursprüngliche
`.git` schreibgeschützt war. Keine Änderung an Modellen, Runtime, Assembly,
Parametern, globaler Architektur, C3-Szenarien oder Referenzgrenzen.

Unveränderte Konfigurationen:
[Anlage](../projects/schloss_tempelhof/plants/solar_70_reference.yaml),
[Regler](../projects/schloss_tempelhof/controls/solar_70_reference.yaml),
[Szenario](../projects/schloss_tempelhof/scenarios/solar_70_reference.yaml).
Engineering: maximal 300 s, tatsächlich 105120 akzeptierte Intervalle à 300 s.
Explizite PTES-Kopplung; ein PTES- und ein analytischer Puffervorschritt pro Intervall.
Temperaturabschluss und native algebraische Toleranz jeweils `1e-10 K`,
Netzabschluss `1e-6 W`, Solarfluss `1e-13 kg/s`, Schnittstellenbudget **0 W**,
PathSim abs/rel `1e-8/1e-8`, Energiegates `1e-3 J + 1e-8 × Bezugsenergie`.
75-s-Fenster verwenden `detailed` bei identischer Physik und strengen Toleranzen.

PTES-Anfangsprofil oben nach unten: 48,4/48,4/48,4/48,4/48,4/48,4/48,3/48,4/
47,8/47,8 °C; Boden homogen 30 °C; Puffer 50 °C. Beide Kessel aus,
Restanfahrzeit null; alle Routing-Latches aus, Lade-Latch aus, Laufalter null,
Sperrzeitalter je 600 s. Herkunftsinventare anfangs vollständig unbekannt.
Das sind übernommene Vergleichszustände, kein periodischer Jahresanfang.

Lokale Quellen unter `data/weather/schloss_tempelhof/dwd_try/prepared/TRY2015_Jahr/`:

| Datei | SHA-256 |
| --- | --- |
| `weather.csv` | `edab4b0a03cc18ed07b946efebb897aba7f4c2ff76e2ec77116f58dc040b0626` |
| `solar_south_30_components.csv` | `d8c497df17acba99a0181bfd5d3a2a22090fff53e49530b67f9146ef51523cc9` |
| `tempelhof_solar_70_demand.csv` | `530dbc12be737d3a0bc87fb2ae009a9443116d29102988ada7582a3ca89fbf7a` |

Zeitbasis: festes MEZ, 365 Tage ohne Sommerzeit; stündliche Strahlungs- und
Bedarfsmittel, zentriert linear interpolierte Lufttemperatur. Solaraufbereitung
offline, Süd/30°, NOAA-Mittelpunktsgeometrie/isotrope Diffusstrahlung.
Der Bedarf ist ein synthetisches TRY-Temperaturprofil mit Solites-Monatsanteilen,
auf 1289 MWh normiert; die Bedarfsübereinstimmung ist keine unabhängige Validierung.
Metadaten- und Konfigurationsprüfsummen sind ebenfalls in der Evidenz enthalten.

Python 3.13.18, EnerSysLab 0.1.0, PathSim 0.32.1, TES-1D 2.1.0
(gesperrte Git-Revision `870aaf25273b488cbe8723ef658f590373b6d3d8`),
NumPy 2.5.5, SciPy 1.18.1, Pydantic 2.14.4, PyYAML 6.0.4, Plotly 6.9.0.
`uv.lock` ist unverändert. Verwendet wurde das vorhandene gesperrte Environment
mit `uv run --locked --no-sync`, `PYTHONPATH=src`,
`UV_CACHE_DIR=/tmp/uv-cache`, `MPLCONFIGDIR=/tmp/c4g-mpl`.
Der ursprüngliche Arbeitsstand des Abnahmetreibers ist separat gehasht;
die finale Reproduktionsfassung ergänzt Auswertung und sonnige Grenzfenster,
ohne die Jahresintegration zu verändern.

```sh
uv run --locked python scripts/accept_c4g.py annual --output /tmp/c4g-reproduction
uv run --locked python scripts/accept_c4g.py windows --output /tmp/c4g-reproduction
uv run --locked python scripts/accept_c4g.py analyze --output /tmp/c4g-reproduction
```

`analyze` nutzt C4e `compare_reference` und den geprüften
[C4f-Adapter](../projects/schloss_tempelhof/reference_data/solites_solar_70_c4f_mapping.yaml).
Es erzeugt auch CSV, Markdown und ein eigenständiges interaktives Monatsdiagramm.
Einzelne Fenster lassen sich mit `windows --seasons hot limit` auswählen.

## Jahresbilanz und Solites-Vergleich

Referenz ist ausschließlich die versionierte
[Solites-Zusammenstellung](../projects/schloss_tempelhof/reference_data/solites_solar_70.yaml):
Simulation eines Anlagenvorschlags, keine Messung. Monatswerte stammen aus Jahr 5;
Verbindungslängen, Verlustgrenzen, Kollektortyp und Hydraulik sind nicht vollständig
identisch belegt. Die Differenzen sind beschreibend, keine kalibrierten Abnahmeschwellen.

| Jahresgröße | Solites | C4g | Einordnung |
| --- | ---: | ---: | --- |
| Bedarf, MWh | 1289 | 1289,000 | Vorgabe des Lastprofils |
| Geliefert / fehlend, MWh | – | 1288,962 / 0,037809 | 99,9971 % energetisch gedeckt |
| Kollektor vor Rohren, MWh | 1367 | 1326,279 | −2,98 % |
| Solare Einspeisung nach Rohren, MWh | – | 1305,169 | 132,147 direkt; 1173,022 in PTES |
| Speicher- und Verbindungsverluste, MWh | 452 | 536,947 | +18,79 %; externe Grenze unsicher |
| Wasserbestandsänderung, MWh | +4 | −2,494 | PTES −2,557; Puffer +0,063 |
| Pelletwärme im Netz, MWh | 378 | 494,273 | +30,76 %, gepoolte Herkunft |
| Pellet-Wassererzeugung / Brennstoff, MWh | – | 497,137 / 553,277 | Erzeugung enthält Pufferladung |
| Solarwärme im Netz, MWh | 911 | 569,315 | Gepoolte Herkunft, erstes Jahr |
| Unbekannte Herkunft im Netz, MWh | – | 225,375 | Separat ausgewiesen |
| Solarer Deckungsgrad am Bedarf, % | 70,7 | 44,167 | Kein belastbarer Jahr-5-Gleichstand |

Die Verlustsumme besteht aus **513,353 MWh PTES-Wasserverlusten**, 2,485 MWh
Pufferverlusten und 21,110 MWh Solarrohren. PTES: 228,544 MWh an Luft,
284,809 MWh in den Boden; davon 236,501 MWh weiter an die Fernrandbedingung
und **48,308 MWh Bodenenergiezunahme**. Bodenaufheizung ist kein Fernverlust.

569,315 MWh solar + 494,273 MWh pellet + 225,375 MWh unbekannt ergeben die
1288,962 MWh tatsächliche Netzlieferung. Die 225,375 MWh unbekannte Lieferung
sind nicht gleichbedeutend mit Nettoentnahme: Der gesamte Wasserbestand sinkt
nur um 2,494 MWh. Gleichzeitig wächst das solar markierte Wasserinventar um
464,224 MWh. Solarer Nettoertrag vor Bestandsänderung ist 1033,539 MWh
(1305,169 abzüglich 271,630 MWh solar zugeordneter Speicherverluste), **keine
Deckungsquote**. Die Herkunft ist ein Energiepool relativ zu 0 °C und keine
schichtaufgelöste Verfolgung der Wärmeherkunft.

Auch die 61,652 % aus Solar- plus unbekannter Lieferung dürfen nicht als erzielte
Solardeckung bezeichnet werden. Als rein algebraische Bilanzdiagnose beträgt
Lieferung minus gesamte Kessel-Wassererzeugung 791,825 MWh statt der externen
911 MWh. Die Differenz von 119,175 MWh erklärt sich rechnerisch durch
40,721 MWh weniger Kollektorertrag, 84,947 MWh höhere Verluste und 6,494 MWh
geringeren Bestandsaufbau; das ersetzt keine Herkunftszuordnung.

Die C4e-Ausgabe übernimmt noch einen veralteten Kalender-Metadatentext
„no solar-origin tracer“. Für C4f gilt stattdessen der explizite Poolvertrag des
Adapters; die ausgewerteten Herkunftskanäle sind vorhanden. Diese Berichtstext-
Inkonsistenz ändert keine Energie, bleibt aber ein offener Integrationspunkt.

| Monat | Kollektor Solites / C4g, MWh | PTES Monatsende oben / unten, °C |
| --- | ---: | ---: |
| Januar | 42 / 37,239 | 46,49 / 42,71 |
| Februar | 54 / 36,805 | 46,85 / 42,19 |
| März | 154 / 145,511 | 56,04 / 46,31 |
| April | 178 / 168,529 | 60,75 / 48,10 |
| Mai | 247 / 242,337 | 69,71 / 53,17 |
| Juni | 212 / 202,112 | 77,29 / 62,59 |
| Juli | 144 / 170,842 | 82,17 / 68,47 |
| August | 102 / 114,195 | 81,77 / 68,48 |
| September | 114 / 110,476 | 80,20 / 60,19 |
| Oktober | 66 / 53,357 | 74,71 / 49,97 |
| November | 33 / 25,914 | 64,78 / 47,66 |
| Dezember | 23 / 18,961 | 49,44 / 46,75 |

Solites-Monatsbalken haben etwa 2 MWh Ableseunsicherheit pro Segment und werden
nicht auf die Jahrestabelle umskaliert. Februar −31,8 % und Juli +18,6 % liegen
klar darüber. Das gemeinsame Feld wird nicht künstlich in Bestands-/Neufeld geteilt.
PTES-Maxima oben/unten: 83,31/70,96 °C gegenüber grafisch etwa 86/68 °C.
Vorlaufmittel 59,990 °C, Rücklaufmittel 48,981 °C; das passt zu etwa 60 °C bzw.
45–55 °C im Referenzbild, verdeckt aber die unten beschriebenen Unterschreitungen.

## Numerische Stichproben

Je Paar dieselben akzeptierten Wasser-, Boden-, Kessel- und Reglerzustände aus dem
Jahreslauf; keine Legacy-Saisoninventare. Energiezähler beginnen bei null,
Herkunftsinventare bei unbekannt; dies beeinflusst die Physik nicht.
Eine synthetische Fortsetzungsprüfung bei beiden Schrittweiten bestätigt
Wasser-/Bodenzustände und Kessel-/Pufferenergien gegenüber ungeteilter Integration.

| 24-h-Fenster | Δ Kesselwärme 300−75 s, kWh | Δ PTES-Ladung, kWh | Max. PTES-/Pufferabweichung, K |
| --- | ---: | ---: | ---: |
| Winter, 01.01. | −2,758 | 0 | 0,00312 / <1e-10 |
| Schaltende Übergangszeit, 10.04. | −3,125 | 0 | 0,000265 / 0,30047 |
| Sommerladung, 01.07. | 0 | −1,965 | 0,00108 / <1e-10 |
| Heißeste reale Ladephase, 22.08. | 0 | +3,497 | 0,00382 / <1e-10 |
| Synthetisch nahe Grenze, 22.08. | 0 | 0 | 0,000807 / <1e-10 |

Temperaturabweichungen vergleichen alle Wasserschichten an gemeinsamen nativen
Endpunkten, ohne Interpolation; feinere Zwischenextrema sind damit nicht begrenzt.
Das letzte Fenster verschiebt ausschließlich das anfängliche Wasserprofil des
heißen Fensters so, dass die oberste Schicht 89,5 °C erreicht; Boden und Regler
bleiben gleich. Es ist kein tatsächlicher Jahreszustand. Die Solarzulassung bleibt
wegen fehlender Temperaturreserve geschlossen, die Spitzentemperatur unter 89,5 °C.
Eine aktiv ladende Grenzüberschreitung bei 90 °C ist damit nicht nachgewiesen.

Winter: Starts 1/1 und Laufzeiten 23,833/22,833 h bei beiden Schrittweiten;
Fehlwärme 3,82968/3,83083 kWh, Vorlauf jeweils 20 Minuten unter Soll.
April: Starts 3/0 bei beiden; Führungskessel 17,667/17,708 h, also 150 s
Laufzeitunterschied; Pufferladung 286,319/286,309 kWh, Entladung
344,408/341,886 kWh. Beide liefern 5716,992 kWh ohne relevante Fehlwärme
oder Vorlaufunterschreitung. Übrige Fenster ohne Kesselstarts und Unterversorgung.

Größte relevante relative Energiedifferenzen: PTES-Winterentnahme 0,851 %,
April-Pufferentladung 0,738 %, April-Kesselwärme 0,235 %.
Sommer-/Heißfenster-Ladung unterscheiden sich um 0,026/0,049 %.
Damit liegen diese Stichproben unter dem 1–2-%-Orientierungsziel; **sie beweisen
keine jährliche Fehlergrenze**. Die lokale 0,1-K-Pufferforderung scheitert erneut,
nun für die geänderte C4-Betriebsführung. 75 s bleibt die numerische Referenz.

## Versorgungsdefizite und Erhaltung

37,809 kWh Fehlwärme entsprechen 26 Intervallen bzw. 13 Anfahrereignissen
von jeweils 600 s, insgesamt 2,167 h. Alle liegen in Kesselanfahrphasen mit
null tatsächlicher Kesselwasserwärme und anfänglich 38,77–50 °C kaltem Puffer,
also ohne nutzbare Reserve über 60 °C. Die Auswertung berücksichtigt ausdrücklich
auch das letzte Anfahrintervall, dessen Endmodus bereits „läuft“ ist.
Davon entfallen 3,830 kWh auf den Jahreskaltstart, 33,980 kWh auf spätere Starts.

Die beobachtete unmittelbare Ursache ist somit Startverzögerung zusammen mit
fehlender Pufferreserve; ihre Energieanteile lassen sich nicht additiv voneinander
trennen. Pumpenbegrenzung: **0 h im ganzen Jahr**. Der unveränderte Wärmetauscher
könnte bei tatsächlichem Durchfluss und 60 °C jede dieser Lasten decken; der
so ermittelte hydraulische Fehlwärmeanteil ist null. Eine fehlende installierte
Dauerleistung ist für diese 26 Intervalle nicht belegt. Mindestleistung,
Mindestlauf-/Sperrzeiten können die Vorgeschichte und Reserve beeinflussen;
ein eigener kausaler Energieanteil lässt sich daraus nicht eindeutig bestimmen.
Kein Hinweis auf einen Erhaltungs-/Kopplungsfehler als Fehlwärmequelle.

Vorlauf unterschreitet das Soll insgesamt **14 h**, maximal um 14,007 K
(Minimum 45,993 °C). Davon haben 11,833 h keine relevante energetische Unterdeckung:
Wärmemenge und Temperaturniveau bleiben getrennte Versorgungsanforderungen.
Jährlich 140/41 Kesselstarts, 2667,0/743,667 Betriebsstunden; 8,592 MWh
Pelletpufferladung und 6,044 MWh Pufferentladung.

Alle unabhängigen Wasser-, Brennstoff-, Kessel-, Port-/Kreis- und Bodengates
bestanden. Größter Jahres-Systemrest 1,692 J; Bodenrest −0,00964 J.
Schnittstellenfehler separat: signiert +0,019893 J, kumulativ absolut 0,031540 J;
Summe der kreisweise absoluten Fehler 0,025386 J bei 1849,884 MWh Speicherumsatz.
Konservative gemeinsame Massen-/Enthalpieströme und feste Wasservolumina bleiben
erhalten; keine Bilanzkorrektur, keine Toleranzlockerung.

## Performance, Restart und Entscheidung für C5

Aufbau 0,316 s, **Integration einschließlich Jahresgates 178,831 s**,
**Export 30,720 s**. Nachträgliche Diagnostik, Imports und C4e-Auswertung liegen
außerhalb dieser beiden Zeitmessungen. Ein Einzelwert auf gemeinsam genutztem
Rechner, kein isolierter Vorher-/Nachher-Speedup. Zwei kurze synthetische Tests
liefen am Ende der Jahresarbeit; spätere Fensterzeiten ebenfalls nur indikativ.

Numerische Arbeit: 215359 Residuen, 198877 Routing-Auswertungen, 1382 Newton-
Updates, 1396 Jacobi-Auswertungen; 105120 PTES-Kopien/-Vorschritte/-Subschritte
und 105120 analytische Puffervorschritte ohne Pufferkopien. 14 lokal aufgefangene
Konvergenz-/Active-Set-Wiederholungen, **keine verworfenen PathSim-Intervalle**.
Keine zusätzliche Speicherintegration durch Abnahme oder Tages-Snapshots.
Die 14 Wiederholungen bleiben ein Robustheitsbefund, keine unbeobachtete Heilung.

Physischer Restart: `/tmp/c4g-acceptance/annual/restart_state.yaml`, SHA-256 in der
Evidenz; enthält Wasser und vollständigen Bodenzustand. Jahresende Wasser
−2,494 MWh, Boden +48,308 MWh: annähernd gleicher Wasserbestand genügt nicht
für Periodizität. Boden am Ende 12,40–52,71 °C statt homogen 30 °C.
Für einen belastbaren Jahr-5-/Gleichgewichtsvergleich ist mindestens ein gezielt
beauftragter weiterer Jahreslauf erforderlich; ein zweiter Lauf allein garantiert
noch keinen eingeschwungenen Zustand. Er wurde nicht automatisch gestartet.
Der vorhandene physische Restart setzt Reglerhistorie und Herkunft zurück;
die zusätzlichen Tages-Snapshots des Treibers bewahren Reglerzustände, ersetzen
aber keinen vollständigen Herkunfts-Checkpoint für einen Folgejahresvergleich.

Prioritäten für C5:

1. Vollständigen, geprüften Jahres-Checkpoint einschließlich Regler und Herkunft
   ermöglichen; danach Wasser-/Bodenperiodizität und Solites-Vergleich erneut bewerten.
2. PTES-/Bodenverluste und externe Verlustgrenzen anhand belastbarer Geometrie,
   Dämmung und Mess-/Referenzdaten prüfen; die Mehrverluste nicht auf Zieldeckung fitten.
3. Reservehaltung und vorausschauende Kesselzuschaltung für die realen
   600-s-Anfahrphasen prüfen; Vorlauftemperatur als eigenes Gütekriterium führen.
4. 75 s für schaltkritische Reglerentwicklung beibehalten; 300 s für Energieplanung
   mit ausgewiesener Stichprobenbegrenzung. Herkunftspool, Schichtung und
   Kollektor-/Rücklaufannahmen fachlich validieren; 14 Active-Set-Wiederholungen prüfen.
5. Veralteten Kalender-Herkunftstext korrigieren; C4f-Adapter und getrennte
   Erzeugungs-/Lieferkanäle bei weiterer Integration erhalten.

Validierung: vollständiges `uv run --locked --no-sync pytest`: **1512 bestanden**,
14 bestehende Plot-Warnungen, 147,56 s. Die drei neuen synthetischen Fälle prüfen
Fortsetzung mit Wasser/Boden/Regler bei 75/300 s sowie die Zuordnung des letzten
Anfahrintervalls. Ruff und Formatprüfung bestanden; beide YAML-Validatoren
(thermische Beispielschleife und C4-Referenz) bestanden.
Der unveränderte gespeicherte C3-Performancevergleich besteht Konfiguration,
physikalische Ergebnisse und deterministische Arbeit in allen drei Fällen:
Integrationsmediane Winter/detailed 1,551 s (−12,8 %), Sommer/detailed 2,369 s
(−8,2 %), Sommer/engineering 0,625 s (−4,6 %), jeweils `ok`.
Keine Referenzgrenze geändert; daraus folgt kein C4-Modell-Speedup.

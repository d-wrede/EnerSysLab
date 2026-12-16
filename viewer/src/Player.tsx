import { useEffect, useRef, useState } from 'react';
import type { Replay } from './data';
import { calendarText, origin } from './data';
import { Scene } from './Scene';
import {metricGroups, metricChoices, metricLabel} from './ThermalMetrics';
import { playbackRate, playbackRates, sliderPosition, rateLabel } from './playback';

export function Player({ data }: { data: Replay }) {
  const start = data.time_s[0], end = data.time_s.at(-1)!;
  const [time, setTime] = useState(start), [playing, setPlaying] = useState(false), [speed, setSpeed] = useState(3 * 86400);
  const [metricSelection, setMetricSelection] = useState<Record<string,string[]>>(()=>Object.fromEntries(metricGroups(data).map(g=>[g.id,data.thermal_metric_display?.[g.id] ?? g.keys])));
  const [showMetrics,setShowMetrics]=useState(true);
  const displayData={...data,thermal_metric_display:showMetrics?metricSelection:Object.fromEntries(metricGroups(data).map(g=>[g.id,[]]))};
  const last = useRef<number | null>(null);
  const seek = (t: number) => { setTime(Math.max(start, Math.min(end, t))); last.current = null; };
  useEffect(() => {
    if (!playing) { last.current = null; return; }
    let frame = 0;
    function tick(now: number) {
      if (last.current !== null) {
        const delta = Math.min(now - last.current, 1000) / 1000 * speed;
        setTime(t => Math.min(end, t + delta));
      }
      last.current = now;
      frame = requestAnimationFrame(tick);
    }
    frame = requestAnimationFrame(tick);
    return () => { cancelAnimationFrame(frame); last.current = null; };
  }, [playing, speed, end]);
  useEffect(() => { if (time >= end) setPlaying(false); }, [time, end]);
  const calendar = new Date(origin + time * 1000).toISOString().slice(0, 16);
  return <main>
    <header><a href="#player" className="brand">ENER<span>SYS</span>LAB <small>REPLAY / 01</small></a><span className="status"><i/> Gespeicherte Simulation · offline</span></header>
    <div className="intro"><div><p className="eyebrow">SONNE SAMMELN. WÄRME BEWAHREN.</p><h1>Ein Jahr voller Wärme.</h1><p>Verfolge, wie Sonne, Speicher und Biomasse die Häuser versorgen.</p></div><div className="run-name">LAUF<span>{data.title}</span><small>Simulation · keine Anlagenmessung</small></div></div>
    <section id="player" aria-label="Jahresfilm">
      <Scene data={displayData} time={time}/>
      <div className="transport">
        <div className="controls"><button className="play" onClick={() => { if (time >= end) seek(start); setPlaying(p => !p); }} aria-label={playing ? 'Pause' : 'Play'}>{playing ? 'Ⅱ Pause' : '▶ Play'}</button>
          <label>Simulationszeit <input type="datetime-local" aria-label="Simulationszeit" value={calendar} min={new Date(origin + start * 1000).toISOString().slice(0,16)} max={new Date(origin + end * 1000).toISOString().slice(0,16)} onChange={e => { const t = (Date.parse(e.target.value + 'Z') - origin) / 1000; if (Number.isFinite(t)) seek(t); }}/></label>
          <div className="jumps">{[-168,-24,-1,1,24,168].map(h => <button key={h} onClick={() => seek(time + h * 3600)}>{h > 0 ? '+' : '−'}{Math.abs(h) === 168 ? '7 Tage' : `${Math.abs(h)} h`}</button>)}</div>
          <label className="speed-control">Tempo <output id="speed-value">{rateLabel(speed)}</output><input type="range" aria-label="Tempo" aria-valuetext={rateLabel(speed)} min="0" max="1" step="0.001" value={sliderPosition(speed)} onChange={e => setSpeed(playbackRate(Number(e.target.value)))} list="speed-stops"/><datalist id="speed-stops">{playbackRates.map(rate => <option key={rate} value={sliderPosition(rate)} label={rateLabel(rate)}/>)}</datalist></label>
        </div>
        <input className="timeline" type="range" aria-label="Zeitleiste" min={start} max={end} step="1" value={time} onChange={e => seek(Number(e.target.value))}/>
        <div className="months">{Array.from({length: 12}, (_, m) => { const t = (Date.UTC(2015,m,1)-origin)/1000; return t >= start && t <= end ? <button key={m} style={{left: `${(t-start)/(end-start)*100}%`}} onClick={() => seek(t)}>{new Date(Date.UTC(2015,m,1)).toLocaleString('de-DE',{month:'short',timeZone:'UTC'})}</button> : null; })}</div>
        <p className="playback-note">{calendarText(time)} MEZ · {rateLabel(speed)} · Intervallmittel aus Energieintegralen</p>
      </div>
    </section>
    <details style={{margin:'1rem 0'}}><summary>Kennwertanzeigen</summary>
      <label><input type="checkbox" checked={showMetrics} onChange={e=>setShowMetrics(e.target.checked)}/> Kennwerte anzeigen</label>
      {metricGroups(data).map(group=><fieldset key={group.id}><legend>{group.title} · {group.id}</legend>
        <button onClick={()=>setMetricSelection(previous=>({...previous,[group.id]:previous[group.id]?.length?[]:group.keys}))}>Gruppe ein-/ausblenden</button>
        {metricChoices(data,group.id).map(key=><label key={key} style={{display:'inline-block',margin:'0 .7rem'}}><input type="checkbox" checked={metricSelection[group.id]?.includes(key) ?? false} onChange={e=>setMetricSelection(previous=>({...previous,[group.id]:e.target.checked?[...(previous[group.id] ?? []),key]:(previous[group.id] ?? []).filter(k=>k!==key)}))}/>{metricLabel(key)}</label>)}
      </fieldset>)}
      <p>* Energiebezug, konstante Exergiereferenz und angenommene Netztemperaturen stehen in den Ergebnis-Metadaten. Direktwärme und Restkapazität setzen idealen hydraulischen Zugang voraus. Kollektortemperaturen ohne Durchfluss sind nicht verfügbar. Fehlende Werte: —.</p>
    </details>
    <footer>{data.warnings.filter(w => w.includes('ältere Lauf')).map(w => <p className="data-notice" role="note" key={w}>{w}</p>)}<p>Blau ist kühl, Rot ist heiß. Breitere Leitungen bedeuten mehr Wärme. Bewegte Punkte zeigen, wohin sie fließt.</p><details><summary>Daten & Annahmen</summary><p>Anzeigekalender 2015, feste MEZ ohne Sommerzeit. TRY steht für Testreferenzjahr (Test Reference Year): eine repräsentative Wetterfolge, kein gemessener Kalenderjahresverlauf von 2015. {data.time_reference?.origin}. Wiedergaberaster mit {data.time_s.length} Zeitpunkten; Zustände dazwischen visuell interpoliert, diskrete Zustände gehalten. Leistungen sind Mittelwerte des aktuellen Wiedergabeintervalls; am Laufende gilt das letzte Intervall. Jahressummen beginnen am Laufanfang und stammen aus den vollständigen Energieintegralen.</p><ul>{data.warnings.map(w => <li key={w}>{w}</li>)}</ul><p>Wolken sind eine deterministische Illustration der Strahlungsdämpfung, keine Wolkenmessung. Nachts wird ihre Dichte linear zwischen dem letzten auswertbaren Abendwert und dem ersten Morgenwert überblendet; am Laufanfang und -ende gilt der nächstgelegene Tageswert. Sonnenbahn: NOAA; Klarhimmelreferenz: Haurwitz.</p><ul>{data.assumptions.map(a => <li key={a}>{a}</li>)}</ul></details></footer>
  </main>;
}

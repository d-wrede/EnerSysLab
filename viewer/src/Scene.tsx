import { useMemo } from 'react';
import type { Replay, Value } from './data';
import { calendarText, celsius, cloudState, energy, format, heat, interpolate, scale, temperatureColor, value } from './data';
import { groundTiles } from './ground';
import { cloudDensity } from './clouds';
import { sunPosition } from './sun';
import { layout } from './tempelhof-layout';

function Flow({ points, power, time, color = '#f19a43', label }: { points: readonly (readonly number[])[]; power: Value; time: number; color?: string; label: string }) {
  const active = power !== null && Math.abs(power) > 1;
  const width = active ? 2 + 13 * Math.min(1, Math.sqrt(Math.abs(power) / 1e6)) : 2;
  const lengths = points.slice(1).map((p, i) => Math.hypot(p[0] - points[i][0], p[1] - points[i][1]));
  const length = lengths.reduce((a, b) => a + b, 0);
  function point(distance: number) {
    let i = 0;
    while (i < lengths.length - 1 && distance > lengths[i]) distance -= lengths[i++];
    const r = distance / lengths[i];
    return [points[i][0] + r * (points[i + 1][0] - points[i][0]), points[i][1] + r * (points[i + 1][1] - points[i][1])];
  }
  return <g aria-label={label}><title>{label}: {format(scale(power, .001))} kW</title>
    <polyline points={points.map(p => p.join(',')).join(' ')} fill="none" stroke={active ? color : '#435c65'} strokeWidth={width} strokeLinejoin="round" strokeLinecap="round" opacity={active ? .85 : .5}/>
    {active && Array.from({length: Math.ceil(length / 36)}, (_, i) => {
      let distance = ((time / 25 + i * 36) % length + length) % length;
      if (power < 0) distance = length - distance;
      const [x, y] = point(distance);
      return <circle key={i} cx={x} cy={y} r={2.6} fill="#fff5d2"/>;
    })}
  </g>;
}
function Label({ x, y, title, detail }: { x: number; y: number; title: string; detail: string }) {
  return <g><text x={x} y={y} className="component-title">{title}</text><text x={x} y={y + 26} className="reading">{detail}</text></g>;
}
/** Stateless render contract shared by the browser and a future Remotion composition. */
export function Scene({ data, time }: { data: Replay; time: number }) {
  const storage = data.roles.storage;
  const solar = energy(data, 'solar_energy_j:mean', time);
  const boiler = energy(data, 'boiler_energy_j:mean', time);
  const delivered = energy(data, 'delivered_energy_j:mean', time);
  const unmet = energy(data, 'unmet_energy_j:mean', time);
  const routed = data.routing === 'direct_buffer_ptes';
  const charging = routed ? energy(data, 'ptes_charge_energy_j:mean', time) : solar;
  const extraction = routed ? energy(data, 'ptes_discharge_energy_j:mean', time) : delivered === null || boiler === null ? null : delivered - boiler;
  const solarFields = data.roles.solar_fields ?? [data.roles.solar];
  const bufferId = data.roles.buffer;
  const bufferTemperature = bufferId ? value(data, bufferId, 'mean_temperature_k', time) ?? value(data, bufferId, 'temperature_k', time) : null;
  const bufferLayers = bufferId ? data.traces[bufferId]?.layers ?? [] : [];
  const bufferCapacity = data.buffer?.capacity_j_per_k;
  const bufferInventory = bufferId && value(data, bufferId, 'stored_energy_j', time) !== null ? scale(value(data, bufferId, 'stored_energy_j', time), 1 / 3.6e9) : bufferTemperature === null || bufferCapacity == null ? null : bufferCapacity * (bufferTemperature - 273.15) / 3.6e9;
  const bufferVolume = data.buffer?.volume_m3 ?? layout.buffer.plannedVolumeM3;
  const layers = data.traces[storage].layers;
  const top = heat(data, layers[0] || 'top_temperature_k', time) ?? heat(data, 'temperature_k', time);
  const inventory = heat(data, 'stored_energy_j', time);
  const poa = heat(data, 'incident_energy_j_per_m2:mean', time);
  const ambient = heat(data, 'lid_ambient_temperature_k', time);
  const up = interpolate(data.sun.up, data.time_s, time) ?? -1;
  const ghi = data.weather ? interpolate(data.weather.ghi_w_per_m2, data.time_s, time, true) : null;
  const damping = cloudDensity(data, time);
  const clouds = cloudState(time, damping ?? 0);
  const cloudLightness = 32 + 45 * Math.max(0, Math.min(1, (up + .12) / .32));
  const {x: sunX, y: sunY} = sunPosition(data, time);
  const p = layout.pit;
  const profile = layers.length ? layers : ['temperature_k'];
  const params = data.graph.components[storage].parameters;
  const ground = data.traces[storage].ground;
  const groundLayers = ground?.channels[0]?.length ?? (params.ground as {layers?: number} | undefined)?.layers ?? 4;
  const tiles = useMemo(() => groundTiles(profile.length, groundLayers, ground?.bottom_chain), [profile.length, groundLayers, ground?.bottom_chain]);
  function groundValue(chain: number, cell: number): Value {
    if (ground?.active_chains[chain] === false || (chain === 0 && params.upper_side_boundary === 'air')) return null;
    const channel = ground ? ground.channels[chain]?.[cell] : cell === 0 ? `ground_near_wall_${chain}_temperature_k` : null;
    return channel ? value(data, storage, channel, time) : null;
  }
  const maxSolar = useMemo(() => (data.metrics?.['solar_energy_j:mean'] ?? data.traces[storage].channels['solar_energy_j:mean']).values.reduce<number>((m, v) => Math.max(m, v ?? 0), 1), [data, storage]);
  const nominal = (data.roles.boilers ?? [data.roles.boiler]).reduce((sum, id) => sum + ((data.graph.components[id].parameters.nominal_heat_power_w as number | undefined) ?? 0), 0);
  const flame = Math.max(0, Math.min(1, (boiler ?? 0) / (nominal || 500000)));
  const fill = Math.max(0, Math.min(1, (solar ?? 0) / maxSolar));
  const cumulative = (c: string) => {
    const current = energy(data, c, time), initial = energy(data, c, data.time_s[0]);
    return current === null || initial === null ? null : (current - initial) / 3.6e9;
  };
  return <svg viewBox="0 0 1240 800" role="img" aria-label={`Tempelhof Wärmesystem, ${calendarText(time)}`} data-time={time}>
    <defs>
      <linearGradient id="sky" x2="0" y2="1"><stop stopColor={up > 0 ? '#244f69' : '#102333'}/><stop offset="1" stopColor="#132e38"/></linearGradient>
      <linearGradient id="soil" x2="0" y2="1"><stop stopColor="#4e4e3e"/><stop offset="1" stopColor="#242e2d"/></linearGradient>
      <radialGradient id="sunGlow"><stop stopColor="#ffeab4" stopOpacity=".6"/><stop offset="1" stopColor="#ffeab4" stopOpacity="0"/></radialGradient>
      <pattern id="missing" width="7" height="7" patternUnits="userSpaceOnUse"><rect width="7" height="7" fill="#34444c"/><path d="M0 7 7 0" stroke="#879498" strokeWidth="1"/></pattern>
      <clipPath id="pit"><polygon points={`${p.left},${p.top} ${p.right},${p.top} ${p.bottomRight},${p.bottom} ${p.bottomLeft},${p.bottom}`}/></clipPath>
      <clipPath id="buffer-profile"><circle cx={layout.buffer.x} cy={layout.buffer.y} r={layout.buffer.radius}/></clipPath>
      <clipPath id="collector"><path d="M90 390 120 290 295 290 265 390Z"/></clipPath>
    </defs>
    <rect width="1240" height="800" rx="18" fill="url(#sky)"/>
    <g data-testid="sun" data-x={sunX} data-y={sunY}>
      <circle cx={sunX} cy={sunY} r="85" fill="url(#sunGlow)"/>
      <circle cx={sunX} cy={sunY} r="23" fill="#ffe6a1"/>
      {ghi !== null && ghi > 600 && damping !== null && damping < .2 && Array.from({length: 12}, (_, i) => <path key={i} d={`M${sunX + Math.cos(i * Math.PI / 6) * 31} ${sunY + Math.sin(i * Math.PI / 6) * 31}l${Math.cos(i * Math.PI / 6) * 14} ${Math.sin(i * Math.PI / 6) * 14}`} stroke="#ffe6a1" strokeWidth="2"/>)}
    </g>
    <g aria-label="Wolkenschicht" data-density={damping ?? 'unknown'}>
      {clouds.map((c, i) => <g key={i} transform={`translate(${c.x} ${c.y}) scale(${c.size})`} opacity={c.opacity} fill={`hsl(190 12% ${cloudLightness}%)`}><path d="M-60 12C-86-8-53-37-29-24C-28-67 34-71 46-31C84-43 110-5 87 17C48 34-34 31-60 12Z"/></g>)}
    </g>
    <g data-testid="terrain">
      <path d="M0 420 Q210 355 330 420T700 395T1240 415V800H0Z" fill="#294d46"/>
      <path d="M0 448Q400 415 1240 448V800H0Z" fill="url(#soil)"/>
    </g>
    <text x="45" y="53" className="eyebrow">SCHLOSS TEMPELHOF · WÄRME IM JAHRESLAUF</text>
    <text x="45" y="92" className="scene-date">{calendarText(time)} MEZ</text>
    <text x="45" y="123" className="muted">Außen {format(celsius(ambient))} °C · Global {format(ghi, 0)} W/m²</text>
    <g data-testid="ground-cells" stroke="none" shapeRendering="crispEdges">
      {tiles.map(tile => {
        const temperature = groundValue(tile.chain, tile.cell);
        const inactive = ground?.active_chains[tile.chain] === false || (tile.chain === 0 && params.upper_side_boundary === 'air');
        const surface = {left:'links',right:'rechts',floor:'Sohle'}[tile.surface];
        const label = inactive ? 'Luftgrenze · keine aktive Bodenkette' : `Boden ${surface} · Kette ${tile.chain + 1} · Zelle ${tile.cell + 1}: ${format(celsius(temperature))} °C`;
        return <polygon key={`${tile.surface}-${tile.chain}-${tile.cell}`} points={tile.vertices.map(v => v.join(',')).join(' ')} fill={inactive ? '#566251' : temperatureColor(temperature)} data-surface={tile.surface} data-chain={tile.chain} data-cell={tile.cell} data-temperature-k={temperature ?? 'missing'} aria-label={label}><title>{label}{!inactive && temperature === null ? ' · nicht gespeichert' : ''}</title></polygon>;
      })}
    </g>
    <Flow points={layout.pipes.chargeReturn} power={charging} time={time} color="#76b5c5" label="Solarkreis Rücklauf"/>
    <Flow points={layout.pipes.return} power={delivered} time={time} color="#76b5c5" label="Netzrücklauf"/>
    <Flow points={layout.pipes.charge} power={charging} time={time} label="Solarwärme lädt PTES"/>
    <Flow points={layout.pipes.discharge.slice(0, 3)} power={extraction} time={time} label="PTES versorgt Wärmenetz"/>
    <Flow points={layout.pipes.discharge.slice(2)} power={delivered} time={time} label="Wärme zu den Häusern"/>
    {routed && <>
      <Flow points={data.buffer?.charge_source === 'pellet' ? layout.pipes.pelletBuffer : layout.pipes.solarBuffer} power={energy(data, 'buffer_charge_energy_j:mean', time)} time={time} label={data.buffer?.charge_source === 'pellet' ? 'Pelletkessel laden Bestandspuffer' : 'Solarwärme lädt Bestandspuffer'}/>
      <Flow points={layout.pipes.bufferLoad} power={energy(data, 'buffer_discharge_energy_j:mean', time)} time={time} label="Bestandspuffer versorgt Wärmenetz"/>
      <Flow points={layout.pipes.directSolar} power={energy(data, 'direct_solar_energy_j:mean', time)} time={time} label="Solarwärme direkt ins Wärmenetz"/>
    </>}
    <g data-testid="buffer">
      <circle cx={layout.buffer.x} cy={layout.buffer.y} r={layout.buffer.radius} fill={temperatureColor(bufferTemperature)} stroke="#c6c6a9" strokeWidth="4"/>
      {bufferLayers.length > 0 && <g clipPath="url(#buffer-profile)" data-testid="buffer-layers">{bufferLayers.map((c, i) => <rect key={c} data-channel={c} x={layout.buffer.x - layout.buffer.radius} y={layout.buffer.y - layout.buffer.radius + i * 2 * layout.buffer.radius / bufferLayers.length} width={2 * layout.buffer.radius} height={2 * layout.buffer.radius / bufferLayers.length + .5} fill={temperatureColor(value(data, bufferId!, c, time))}/>)}</g>}
      <text x={layout.buffer.x} y={layout.buffer.y + 5} textAnchor="middle" className="layer-value">{bufferTemperature === null ? '—' : `${format(celsius(bufferTemperature))} °C`}</text>
      <Label x={60} y={630} title={`Bestandspuffer · ${format(bufferVolume, 0)} m³`} detail={bufferId ? `${format(bufferInventory, 3)} MWh · Bezug 0 °C` : 'noch nicht im Lauf enthalten'}/>
    </g>
    <g>
      <path d="M105 390V418M250 390V418" stroke="#a8b7b3" strokeWidth="7"/>
      <path d="M90 390 120 290 295 290 265 390Z" fill="#133e57" stroke="#adcbd0" strokeWidth="3"/>
      <rect x="88" y={390 - fill * 100} width="210" height={fill * 100} fill="#e6af4a" clipPath="url(#collector)" opacity=".85"/>
      {[1,2,3,4].map(i => <path key={i} d={`M${90 + i * 35} 390l30-100`} stroke="#b8d5d4" opacity=".6"/>)}
      <path d="M105 340H280" stroke="#b8d5d4" opacity=".6"/>
      <Label x={75} y={242} title={solarFields.length > 1 ? `Solarthermie · ${solarFields.length} Felder` : 'Solarthermie'} detail={`${format(scale(solar, .001), 0)} kW Wärme`}/>
      <text x="75" y="469" className="small">{solarFields.length > 1 ? 'Beide Felder gemeinsam dargestellt' : `Vorlauf ${format(celsius(value(data, data.roles.solar, 'outlet_temperature_k', time)))} °C`}</text>
      <text x="75" y="440" className="reading">Kollektorebene {format(poa, 0)} W/m²</text>
    </g>
    <g clipPath="url(#pit)" data-testid="ptes-layers">
      {profile.map((c, i) => { const t = heat(data, c, time); return <g key={c} data-channel={c}><rect x={p.left} y={p.top + i * (p.bottom - p.top) / profile.length} width={p.right-p.left} height={(p.bottom-p.top)/profile.length + .5} fill={temperatureColor(t)}/><text x="585" y={p.top + (i + .65) * (p.bottom-p.top)/profile.length} textAnchor="middle" className="layer-value">{format(celsius(t))} °C</text></g>; })}
    </g>
    <polygon points={`${p.left},${p.top} ${p.right},${p.top} ${p.bottomRight},${p.bottom} ${p.bottomLeft},${p.bottom}`} fill="none" stroke="#c6c6a9" strokeWidth="5"/>
    <Label x={410} y={377} title="Saisonaler Wärmespeicher · PTES" detail={`Oben ${format(celsius(top))} °C · ${format(scale(inventory, 1 / 3.6e9))} MWh`}/>
    <text x="410" y="430" className="muted">Gespeicherte Wasserwärme bezogen auf 0 °C</text>
    <g transform={`translate(${layout.boiler.x} ${layout.boiler.y})`}>
      <path d="M12 0H82V115H0V12Q0 0 12 0" fill="#8eaaac" stroke="#d7ddd0" strokeWidth="2"/>
      <path d="M57 0V-40H80V0" fill="#728f94"/>
      <rect x="10" y="30" width="62" height="65" rx="8" fill="#253c43"/>
      {flame > 0 && <path transform={`translate(41 90) scale(${.3 + .7 * flame})`} d="M0 0C-40-5-26-35-15-44C-14-25 3-37 0-64C42-27 35-2 0 0" fill="#ffb34b"/>}
    </g>
    <Label x={850} y={242} title="Biomassekessel" detail={`${format(scale(boiler, .001), 0)} kW Wärme`}/>
    <text x="855" y="437" className="small">Vorlauf {format(celsius(value(data, data.roles.boiler, 'outlet_temperature_k', time) ?? value(data, data.roles.load, 'supply_temperature_k', time)))} °C</text>
    <g transform={`translate(${layout.houses.x} ${layout.houses.y})`}>
      {[0, 65].map((x, i) => <g key={i} transform={`translate(${x} ${i * -20})`}><path d="M0 25 30 0 60 25V83H0Z" fill="#d5c8a9" stroke="#f2e3bf" strokeWidth="2"/><path d="M-5 25 30-5 65 25" fill="#8a5145" stroke="#a1715b" strokeWidth="5"/><rect x="12" y="38" width="12" height="15" fill="#efbe62"/><rect x="37" y="38" width="12" height="15" fill="#efbe62"/><rect x="24" y="63" width="14" height="20" fill="#6c776e"/></g>)}
    </g>
    <Label x={1010} y={485} title="Häuser & Warmwasser" detail={`${format(scale(delivered, .001), 0)} kW geliefert`}/>
    <text x="1010" y="535" className="small">Vorlauf {format(celsius(value(data, data.roles.load, 'supply_actual_temperature_k', time) ?? value(data, data.roles.load, 'supply_temperature_k', time)))} °C</text>
    {unmet !== null && unmet > 1 && <text x="990" y="546" className="unmet">Ungedeckt: {format(scale(unmet, .001))} kW</text>}
    <g transform="translate(930 565)">
      <rect width="270" height="160" rx="12" fill="#102831" stroke="#56716d"/>
      <text x="20" y="30" className="component-title">Seit Laufbeginn</text>
      {[['Solarwärme','solar_energy_j'], ['Biomassewärme','boiler_energy_j'], ['Gelieferte Wärme','delivered_energy_j']].map(([label, c], i) => <g key={c}><text x="20" y={62 + i * 31} className="muted">{label}</text><text x="248" y={62 + i * 31} textAnchor="end" className="reading">{format(cumulative(c))} MWh</text></g>)}
      {(cumulative('unmet_energy_j') ?? 0) > 1e-6 && <text x="20" y="150" className="unmet">Ungedeckt gesamt {format(cumulative('unmet_energy_j'), 3)} MWh</text>}
    </g>
    <text x="45" y="722" className="small">Erdtemperatur: Maus über eine Zelle</text>
    <g transform="translate(45 747)"><text className="muted" y="0">Temperatur · feste Skala</text>{[0,20,40,60,80,100].map((t, i) => <g key={t} transform={`translate(${i * 60} 12)`}><rect width="60" height="8" fill={temperatureColor(t + 273.15)}/><text y="28" className="small">{t} °C</text></g>)}<rect x="410" y="12" width="20" height="12" fill="url(#missing)"/><text x="440" y="23" className="small">Wert fehlt</text></g>
    <text x="675" y="780" className="small">Punkte: Flussrichtung · Leitungsbreite: Wärmeleistung</text>
  </svg>;
}

import { useMemo } from 'react';
import type { Replay, Value } from './data';
import { calendarText, celsius, energy, format, heat, interpolate, scale, temperatureColor, value } from './data';
import { groundTiles } from './ground';
import { cloudDensity } from './clouds';
import { sunPosition } from './sun';
import { BiomassBoiler, Buildings, SolarCollectors } from './plant-components';
import { Environment } from './Environment';
import { PlantConnections } from './PlantConnections';
import { PitStorage, CylinderStorage } from './storage-components';
import { layout } from './tempelhof-layout';
import { ThermalMetrics } from './ThermalMetrics';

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



    </defs>
    <Environment up={up} sunX={sunX} sunY={sunY} ghi={ghi} damping={damping} time={time}/>
    <text x="45" y="53" className="eyebrow">SCHLOSS TEMPELHOF · WÄRME IM JAHRESLAUF</text>
    <text x="45" y="92" className="scene-date">{calendarText(time)} MEZ</text>
    <text x="45" y="123" className="muted">Außen {format(celsius(ambient))} °C · Global {format(ghi, 0)} W/m²</text>
    <path d={`M${p.left-65} 485L${p.left-12} ${p.top-5}H${p.right+12}L${p.right+65} 485Z`} fill="#666450"/>
    <g data-testid="ground-cells" stroke="none" shapeRendering="crispEdges">
      {tiles.map(tile => {
        const temperature = groundValue(tile.chain, tile.cell);
        const inactive = ground?.active_chains[tile.chain] === false || (tile.chain === 0 && params.upper_side_boundary === 'air');
        const surface = {left:'links',right:'rechts',floor:'Sohle'}[tile.surface];
        const label = inactive ? 'Luftgrenze · keine aktive Bodenkette' : `Boden ${surface} · Kette ${tile.chain + 1} · Zelle ${tile.cell + 1}: ${format(celsius(temperature))} °C`;
        return <polygon key={`${tile.surface}-${tile.chain}-${tile.cell}`} points={tile.vertices.map(v => v.join(',')).join(' ')} fill={inactive ? '#566251' : temperatureColor(temperature)} data-surface={tile.surface} data-chain={tile.chain} data-cell={tile.cell} data-temperature-k={temperature ?? 'missing'} aria-label={label}><title>{label}{!inactive && temperature === null ? ' · nicht gespeichert' : ''}</title></polygon>;
      })}
    </g>
    <PlantConnections data={data} time={time} charging={charging} extraction={extraction} delivered={delivered} top={top} bufferTemperature={bufferTemperature}/>
    <g data-testid="buffer">
      <CylinderStorage meanTemperature={bufferTemperature} id="buffer-profile" box={layout.buffer} channels={bufferLayers.length ? bufferLayers : ['temperature_k']} temperatures={bufferLayers.length ? bufferLayers.map(c => value(data, bufferId!, c, time)) : [bufferTemperature]} thicknesses={data.traces[bufferId ?? '']?.layer_thicknesses_m}/>
      <Label x={layout.buffer.x - 12} y={555} title={`Bestandspuffer · ${format(bufferVolume, 0)} m³`} detail={bufferId ? `${format(bufferInventory, 3)} MWh · Bezug 0 °C` : 'noch nicht im Lauf enthalten'}/>
      <text x={layout.buffer.x - 12} y={610} className="small">Oben {format(celsius(bufferLayers.length ? value(data, bufferId!, bufferLayers[0], time) : bufferTemperature))} °C</text>
      <text x={layout.buffer.x - 12} y={630} className="small">Unten {format(celsius(bufferLayers.length ? value(data, bufferId!, bufferLayers[bufferLayers.length-1], time) : bufferTemperature))} °C</text>
    </g>
    <g>
      <SolarCollectors box={layout.collector} fill={fill} id="solar-collector"/>
      <Label x={75} y={242} title={solarFields.length > 1 ? `Solarthermie · ${solarFields.length} Felder` : 'Solarthermie'} detail={`${format(scale(solar, .001), 0)} kW Wärme`}/>
      <text x="75" y="469" className="small">{solarFields.length > 1 ? 'Beide Felder gemeinsam dargestellt' : `Vorlauf ${format(celsius(value(data, data.roles.solar, 'outlet_temperature_k', time)))} °C`}</text>
      <text x="75" y="440" className="reading">Kollektorebene {format(poa, 0)} W/m²</text>
    </g>
    <PitStorage id="pit-water" geometry={p} channels={profile} temperatures={profile.map(c => heat(data,c,time))} thicknesses={data.traces[storage].layer_thicknesses_m}/>
    <Label x={410} y={377} title="Saisonaler Wärmespeicher · PTES" detail={`Oben ${format(celsius(top))} °C · ${format(scale(inventory, 1 / 3.6e9))} MWh`}/>
    <text x="410" y="430" className="muted">Gespeicherte Wasserwärme bezogen auf 0 °C</text>
    <g transform={`translate(${layout.boiler.x} ${layout.boiler.y}) scale(${layout.boiler.width / 82} ${layout.boiler.height / 115})`}>
      <BiomassBoiler flame={flame}/>
    </g>
    <Label x={850} y={242} title="Biomassekessel" detail={`${format(scale(boiler, .001), 0)} kW Wärme`}/>
    <text x="850" y="525" className="small">Vorlauf {format(celsius(value(data, data.roles.boiler, 'outlet_temperature_k', time) ?? value(data, data.roles.load, 'supply_temperature_k', time)))} °C</text>
    <g transform={`translate(${layout.houses.x} ${layout.houses.y}) scale(${layout.houses.width / 125} ${layout.houses.height / 83})`}>
      <Buildings/>
    </g>
    <Label x={1010} y={242} title="Häuser & Warmwasser" detail={`${format(scale(delivered, .001), 0)} kW geliefert`}/>
    <text x="1010" y="300" className="small">Vorlauf {format(celsius(value(data, data.roles.load, 'supply_actual_temperature_k', time) ?? value(data, data.roles.load, 'supply_temperature_k', time)))} °C</text>
    {unmet !== null && unmet > 1 && <text x="1010" y="325" className="unmet">Ungedeckt: {format(scale(unmet, .001))} kW</text>}
    <ThermalMetrics data={data} time={time}/>
    <g transform="translate(975 640)">
      <rect width="250" height="155" rx="12" fill="#102831" stroke="#56716d"/>
      <text x="20" y="30" className="component-title">Seit Laufbeginn</text>
      {[['Solarwärme','solar_energy_j'], ['Biomassewärme','boiler_energy_j'], ['Gelieferte Wärme','delivered_energy_j']].map(([label, c], i) => <g key={c}><text x="20" y={53 + i * 23} className="muted">{label}</text><text x="235" y={53 + i * 23} textAnchor="end" className="reading">{format(cumulative(c))} MWh</text></g>)}
      <text x="20" y="126" className="small"><title>Anlagenbezogene Solarwärme / Gesamtbedarf seit Laufbeginn, einschließlich zugeordnetem anfänglichem Speicherinhalt</title>Solardeckung {format(scale(energy(data, 'solar_coverage_fraction', time), 100))} %</text>
      {(cumulative('unmet_energy_j') ?? 0) > 1e-6 && <text x="20" y="150" className="unmet">Ungedeckt gesamt {format(cumulative('unmet_energy_j'), 3)} MWh</text>}
    </g>
    <text x="45" y="722" className="small">Erdtemperatur: Maus über eine Zelle</text>
    <g transform="translate(45 747)"><text className="muted" y="0">Temperatur · feste Skala</text>{[0,20,40,60,80,100].map((t, i) => <g key={t} transform={`translate(${i * 60} 12)`}><rect width="60" height="8" fill={temperatureColor(t + 273.15)}/><text y="28" className="small">{t} °C</text></g>)}<rect x="410" y="12" width="20" height="12" fill="url(#missing)"/><text x="440" y="23" className="small">Wert fehlt</text></g>
    <text x="675" y="780" className="small">Punkte: Flussrichtung · Leitungsbreite: Wärmeleistung</text>
  </svg>;
}

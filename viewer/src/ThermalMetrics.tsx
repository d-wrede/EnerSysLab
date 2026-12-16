import type { Replay } from './data';
import { value, format } from './data';

const definitions: Record<string, [string, string, number]> = {
  diagnostic_stored_energy_j: ['Energie*', 'MWh', 1 / 3.6e9],
  direct_energy_j: ['Direkt*', 'MWh', 1 / 3.6e9],
  exergy_energy_j: ['Exergie', 'MWh', 1 / 3.6e9],
  stratification_exergy_energy_j: ['Schichtungsexergie', 'MWh', 1 / 3.6e9],
  remaining_capacity_energy_j: ['Restkapazität*', 'MWh', 1 / 3.6e9],
  temperature_standard_deviation_k: ['σT', 'K', 1],
  temperature_spread_k: ['Spreizung', 'K', 1],
  temperature_inversions: ['Inversionen', '', 1],
  thermal_soc_fraction: ['SOC', '%', 100],
  collector_efficiency_fraction: ['η Kollektor', '%', 100],
  storage_efficiency_fraction: ['η Speicher', '%', 100],
  heat_power_w: ['Wärme', 'kW', .001],
  irradiance_w_per_m2: ['POA', 'W/m²', 1],
  diagnostic_inlet_temperature_k: ['Eintritt', '°C', 1],
  diagnostic_outlet_temperature_k: ['Austritt', '°C', 1],
  mean_temperature_k: ['Mittlere Temperatur', '°C', 1],
  charge_target_temperature_k: ['Ladeziel', '°C', 1],
  charge_power_w: ['Beladung', 'kW', .001],
  discharge_power_w: ['Entladung', 'kW', .001],
  loss_power_w: ['Verluste', 'kW', .001],
  solar_operating_state: ['Betrieb', '', 1],
  soc_bar: ['SOC-Balken', '%', 100],
};
const stateLabels: Record<number, string> = {0:'nicht verfügbar',1:'Wärmebereitstellung',2:'Einstrahlung unzureichend',3:'Temperaturziel unerreichbar',4:'Keine Wärmeabnahme',5:'Speichertemperaturgrenze',6:'Anlagengrenze',7:'Sonstige Unterbrechung'};

export function metricGroups(data: Replay) {
  return [
    {id: data.roles.storage, title:'PTES', x:410, y:205, width:365, height:140, keys:['diagnostic_stored_energy_j','direct_energy_j','exergy_energy_j','temperature_standard_deviation_k','thermal_soc_fraction']},
    {id: data.roles.buffer, title:'Puffer', x:850, y:647, width:120, height:75, keys:['thermal_soc_fraction','direct_energy_j']},
    ...(data.roles.solar_fields ?? [data.roles.solar]).map((id,i)=>({id,title:id,x:45,y:485+i*115,width:260,height:110,keys:['collector_efficiency_fraction','heat_power_w','irradiance_w_per_m2','diagnostic_inlet_temperature_k','diagnostic_outlet_temperature_k','solar_operating_state']})),
  ].filter((g): g is typeof g & {id:string} => Boolean(g.id));
}
export function metricChoices(data: Replay, id: string): string[] {
  return [...new Set([...Object.keys(definitions).filter(k=>k in (data.traces[id]?.channels ?? {})),
    ...Object.keys(data.traces[id]?.channels ?? {}).filter(k=>!k.startsWith('routing_') && (k.startsWith('threshold_') || k.endsWith('_energy_j') || k.endsWith('_energy_j_per_m2') || k.endsWith('_running_time_s') || k.endsWith('_active'))),
    ...('thermal_soc_fraction' in (data.traces[id]?.channels ?? {}) ? ['soc_bar'] : [])])];
}
export const metricLabel = (key:string) => definitions[key]?.[0] ?? key;

/** Presentation only; all physical channels come from the shared diagnostics. */
export function ThermalMetrics({data,time}:{data:Replay;time:number}) {
  return <g data-testid="thermal-metrics">{metricGroups(data).map(group=>{
    const keys=data.thermal_metric_display?.[group.id] ?? group.keys;
    if (!keys.length) return null;
    return <foreignObject key={group.id} x={group.x} y={group.y} width={group.width} height={group.height}>
      <div style={{maxHeight:'100%',overflowY:'auto',fontSize:11,lineHeight:'15px',color:'#d6e5e3',textShadow:'0 1px 2px #102831'}} data-component={group.id}>
        <strong>{group.title}</strong>
        {keys.map(key=>{
          if(key==='soc_bar') {
            const soc=value(data,group.id,'thermal_soc_fraction',time);
            return <div key={key} title={soc===null?'SOC nicht verfügbar':`SOC ${format(soc*100)} %`}><meter min="0" max="1" value={soc ?? 0} style={{width:100,opacity:soc===null?.3:1}} aria-label={`${group.id} SOC`}/>{soc===null?' —':''}</div>;
          }
          const channel=data.traces[group.id]?.channels[key];
          let [label,unit,factor]=definitions[key] ?? [key,channel?.unit ?? '',1];
          if(!definitions[key]) {
            if(unit==='J') {unit='MWh';factor=1/3.6e9;}
            if(unit==='K' && key.endsWith('temperature_k')) unit='°C';
            if(unit==='J/m²') {unit='kWh/m²';factor=1/3.6e6;}
            if(unit==='W') {unit='kW';factor=.001;}
            if(unit==='s' && key.endsWith('_running_time_s')) {unit='h';factor=1/3600;}
            if(unit==='1' && key.endsWith('_fraction')) {unit='%';factor=100;}
          }
          if(group.id===data.roles.buffer && unit==='MWh') {unit='kWh';factor=1/3.6e6;}
          const raw=value(data,group.id,key,time);
          const scaled=raw===null?null:raw*factor-(unit==='°C'?273.15:0);
          const reading=key==='solar_operating_state' ? stateLabels[raw ?? 0] ?? 'nicht verfügbar' : `${format(scaled)} ${unit}`;
          const references=data.thermal_metric_references?.[group.id];
          const reference=key==='diagnostic_stored_energy_j' ? ` · Bezug ${format(references?.reference_temperature_k===undefined?null:references.reference_temperature_k-273.15)} °C` : key==='exergy_energy_j' ? ` · T₀ ${format(references?.ambient_temperature_k===undefined?null:references.ambient_temperature_k-273.15)} °C` : '';
          return <div key={key} title={`${group.id}: ${key}${reference}${key==='direct_energy_j'?' · theoretisch bei idealem hydraulischem Zugang':''}`} data-metric={key}>
            {label} <span style={{color:key==='solar_operating_state'?(raw===1?'#b8e3b0':'#f1cc86'):undefined}}>{reading}</span>
          </div>;
        })}
      </div>
    </foreignObject>;
  })}</g>;
}

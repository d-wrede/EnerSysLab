import type { Replay, Value } from './data';
import { energy, temperatureColor, value } from './data';
import { layout } from './tempelhof-layout';
import { Flow } from './Flow';
/** Bounded routing adapter: logical ideal-exchanger topology, not pressure hydraulics. */
export function PlantConnections({data,time,charging,extraction,delivered,top,bufferTemperature}:{data:Replay;time:number;charging:Value;extraction:Value;delivered:Value;top:Value;bufferTemperature:Value}) {
 const flow = (id:string,channel:string) => data.traces[id]?.channels[channel] ? value(data,id,channel,time) : undefined;
 const boiler=energy(data,'boiler_energy_j:mean',time);
 const charge=energy(data,'buffer_charge_energy_j:mean',time);
 const boilerNetwork=boiler === null || (data.buffer?.charge_source === 'pellet' && charge === null) ? null : boiler - (data.buffer?.charge_source === 'pellet' ? charge! : 0);
 const routed=data.routing === 'direct_buffer_ptes';
 return <g>    <Flow points={layout.pipes.chargeReturn} flow={flow(data.roles.storage,'charge_mass_flow_kg_per_s')} power={charging} time={time} color={temperatureColor(value(data,data.roles.solar,'inlet_temperature_k',time))} label="Solarkreis Rücklauf"/>
    <Flow points={layout.pipes.return} power={delivered} time={time} color={temperatureColor(value(data,data.roles.load,'return_temperature_k',time))} label="Netzrücklauf"/>
    <Flow points={layout.pipes.charge} flow={flow(data.roles.storage,'charge_mass_flow_kg_per_s')} power={charging} time={time} color={temperatureColor(value(data,data.roles.solar,'outlet_temperature_k',time))} label="Solarwärme lädt PTES"/>
    <Flow points={layout.pipes.discharge.slice(0, 4)} flow={flow(data.roles.storage,'discharge_mass_flow_kg_per_s')} power={extraction} time={time} color={temperatureColor(top)} label="PTES versorgt Wärmenetz"/>
    <Flow points={layout.pipes.network} power={delivered} time={time} color={temperatureColor(value(data,data.roles.load,'supply_actual_temperature_k',time) ?? value(data,data.roles.load,'supply_temperature_k',time))} label="Wärme zu den Häusern"/>
    <Flow points={layout.pipes.boilerNetwork} power={boilerNetwork} time={time} color={temperatureColor(value(data,data.roles.boiler,'outlet_temperature_k',time))} label="Biomassewärme ins Wärmenetz"/>
    {routed && <>
      <Flow points={data.buffer?.charge_source === 'pellet' ? layout.pipes.pelletBuffer : layout.pipes.solarBuffer} power={energy(data, 'buffer_charge_energy_j:mean', time)} time={time} color={temperatureColor(data.buffer?.charge_source === 'pellet' ? value(data,data.roles.boiler,'outlet_temperature_k',time) : value(data,data.roles.solar,'outlet_temperature_k',time))} label={data.buffer?.charge_source === 'pellet' ? 'Pelletkessel laden Bestandspuffer' : 'Solarwärme lädt Bestandspuffer'}/>
      <Flow points={layout.pipes.bufferLoad} flow={flow(data.roles.buffer ?? '','discharge_mass_flow_kg_per_s')} power={energy(data, 'buffer_discharge_energy_j:mean', time)} time={time} color={temperatureColor(bufferTemperature)} label="Bestandspuffer versorgt Wärmenetz"/>
      <Flow points={layout.pipes.directSolar} power={energy(data, 'direct_solar_energy_j:mean', time)} time={time} color={temperatureColor(value(data,data.roles.solar,'outlet_temperature_k',time))} label="Solarwärme direkt ins Wärmenetz"/>
    </>}
    <circle cx={layout.junction[0]} cy={layout.junction[1]} r="4" fill="#d3d8d6"/>
</g>;
}

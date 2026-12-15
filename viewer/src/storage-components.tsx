import { celsius, format, temperatureColor } from './data';
import type { Value } from './data';
import { layerBands } from './geometry';
import type { Box } from './geometry';
interface Profile { box: Box; channels: string[]; temperatures: Value[]; thicknesses?: number[] | null; showValues?: boolean }
/** Native top-to-bottom values shared by pit and cylindrical storage silhouettes. */
export function WaterLayers({box, channels, temperatures, thicknesses, showValues}: Profile) {
  return <>{layerBands(channels.length, thicknesses).map((band,i) => {
    const t = temperatures[i] ?? null;
    const y = box.y + band.offset * box.height, height = band.fraction * box.height;
    return <g key={channels[i]} data-channel={channels[i]}><title>{`Schicht ${i+1}: ${format(celsius(t))} °C`}</title>
      <rect x={box.x} y={y} width={box.width} height={height+.2} fill={temperatureColor(t)}/>
      {i > 0 && <path d={`M${box.x} ${y}h${box.width}`} stroke="#e9f2ee" strokeOpacity=".18" strokeWidth=".6"/>}
      {showValues && height > 14 && <text x={box.x+box.width/2} y={y+height*.65} textAnchor="middle" className="layer-value">{format(celsius(t))} °C</text>}
    </g>;
  })}</>;
}
export function CylinderStorage({id, meanTemperature, ...profile}: Profile & {id:string;meanTemperature?:Value}) {
  const b=profile.box;
  return <g><defs><clipPath id={id}><rect x={b.x} y={b.y} width={b.width} height={b.height} rx={b.width/4}/></clipPath></defs>
    <g clipPath={`url(#${id})`} data-testid="buffer-layers"><WaterLayers {...profile}/></g>
    <rect {...b} rx={b.width/4} fill="none" stroke="#c6c6a9" strokeWidth="3"/>
    {meanTemperature !== undefined && <text x={b.x+b.width/2} y={b.y+b.height/2+4} textAnchor="middle" className="layer-value" style={{fontSize:11}}>{format(celsius(meanTemperature))} °C</text>}
    <ellipse cx={b.x+b.width/2} cy={b.y+9} rx={b.width/2} ry="9" fill="none" stroke="#c6c6a9" strokeWidth="2"/>
  </g>;
}

export function PitStorage({id,geometry:p,...profile}:Omit<Profile,'box'> & {id:string;geometry:{left:number;right:number;top:number;bottom:number;bottomLeft:number;bottomRight:number}}) {
 const points=`${p.left},${p.top} ${p.right},${p.top} ${p.bottomRight},${p.bottom} ${p.bottomLeft},${p.bottom}`;
 return <g><defs><clipPath id={id}><polygon points={points}/></clipPath></defs>
 <g clipPath={`url(#${id})`} data-testid="ptes-layers"><WaterLayers {...profile} box={{x:p.left,y:p.top,width:p.right-p.left,height:p.bottom-p.top}} showValues/></g>
 <polygon points={points} fill="none" stroke="#c6c6a9" strokeWidth="5"/>
 <rect x={p.left-4} y={p.top-7} width={p.right-p.left+8} height="10" rx="3" fill="#d3d8d6" stroke="#aab4b4"/>
 </g>;
}

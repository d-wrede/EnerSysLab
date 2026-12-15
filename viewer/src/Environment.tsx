import { cloudState } from './data';
export function Environment({up,sunX,sunY,ghi,damping,time}:{up:number;sunX:number;sunY:number;ghi:number|null;damping:number|null;time:number}) {
 const clouds=cloudState(time,damping ?? 0);
 const cloudLightness=27+45*Math.max(0,Math.min(1,(up+.12)/.32));
 return <g>    <rect width="1240" height="800" rx="18" fill="url(#sky)"/>
    <g data-testid="sun" data-x={sunX} data-y={sunY}>
      <circle cx={sunX} cy={sunY} r="85" fill="url(#sunGlow)"/>
      <circle cx={sunX} cy={sunY} r="23" fill="#ffe6a1"/>
      {ghi !== null && ghi > 600 && damping !== null && damping < .2 && Array.from({length: 12}, (_, i) => <path key={i} d={`M${sunX + Math.cos(i * Math.PI / 6) * 31} ${sunY + Math.sin(i * Math.PI / 6) * 31}l${Math.cos(i * Math.PI / 6) * 14} ${Math.sin(i * Math.PI / 6) * 14}`} stroke="#ffe6a1" strokeWidth="2"/>)}
    </g>
    <g aria-label="Wolkenschicht" data-density={damping ?? 'unknown'}>
      {clouds.map((c, i) => <g key={i} transform={`translate(${c.x} ${c.y}) scale(${c.size})`} opacity={c.opacity * (up > 0 ? .9 : .8)} fill={`hsl(190 12% ${cloudLightness}%)`}><path d="M-60 12C-86-8-53-37-29-24C-28-67 34-71 46-31C84-43 110-5 87 17C48 34-34 31-60 12Z"/></g>)}
    </g>
    <g data-testid="terrain">
      <path d="M0 420 Q210 355 330 420T700 395T1240 415V800H0Z" fill="#294d46"/>
      <path d="M0 485Q400 480 1240 485V800H0Z" fill="url(#soil)"/>
    </g>
</g>;
}

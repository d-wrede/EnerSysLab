export function BiomassBoiler({flame}:{flame:number}) { return <g>      <path d="M12 0H82V115H0V12Q0 0 12 0" fill="#8eaaac" stroke="#d7ddd0" strokeWidth="2"/>
      <path d="M57 0V-40H80V0" fill="#728f94"/>
      <rect x="10" y="30" width="62" height="65" rx="8" fill="#253c43"/>
      {flame > 0 && <path transform={`translate(41 90) scale(${.3 + .7 * flame})`} d="M0 0C-40-5-26-35-15-44C-14-25 3-37 0-64C42-27 35-2 0 0" fill="#ffb34b"/>}</g>; }
export function Buildings() { return <g>      {[0, 65].map((x, i) => <g key={i} transform={`translate(${x} ${i * -20})`}><path d="M0 25 30 0 60 25V83H0Z" fill="#d5c8a9" stroke="#f2e3bf" strokeWidth="2"/><path d="M-5 25 30-5 65 25" fill="#8a5145" stroke="#a1715b" strokeWidth="5"/><rect x="12" y="38" width="12" height="15" fill="#efbe62"/><rect x="37" y="38" width="12" height="15" fill="#efbe62"/><rect x="24" y="63" width="14" height="20" fill="#6c776e"/></g>)}</g>; }

export function SolarCollectors({box,fill,id}:{box:{x:number;y:number;width:number;height:number};fill:number;id:string}) {
 return <g transform={`translate(${box.x} ${box.y}) scale(${box.width/205} ${box.height/110}) translate(-90 -290)`}>
 <defs><clipPath id={id}><path d="M90 390 120 290 295 290 265 390Z"/></clipPath></defs>      <path d="M105 390V418M250 390V418" stroke="#a8b7b3" strokeWidth="7"/>
      <path d="M90 390 120 290 295 290 265 390Z" fill="#133e57" stroke="#adcbd0" strokeWidth="3"/>
      <rect x="88" y={390 - fill * 100} width="210" height={fill * 100} fill="#e6af4a" clipPath={`url(#${id})`} opacity=".85"/>
      {[1,2,3,4].map(i => <path key={i} d={`M${90 + i * 35} 390l30-100`} stroke="#b8d5d4" opacity=".6"/>)}
      <path d="M105 340H280" stroke="#b8d5d4" opacity=".6"/>
</g>;
}

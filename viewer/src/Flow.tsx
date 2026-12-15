import type { Value } from './data';
import { format, scale } from './data';
export function Flow({ points, power, flow = power, time, color = '#f19a43', label }: { points: readonly (readonly number[])[]; power: Value; flow?: Value; time: number; color?: string; label: string }) {
  const active = power !== null && Number.isFinite(power) && Math.abs(power) > 1;
  const flowing = flow !== null && Number.isFinite(flow) && Math.abs(flow) > 1e-12;
  const width = active ? 2 + 13 * Math.min(1, Math.sqrt(Math.abs(power) / 1e6)) : 2;
  const lengths = points.slice(1).map((p, i) => Math.hypot(p[0] - points[i][0], p[1] - points[i][1]));
  const length = lengths.reduce((a, b) => a + b, 0);
  function point(distance: number) {
    let i = 0;
    while (i < lengths.length - 1 && distance > lengths[i]) distance -= lengths[i++];
    const r = distance / lengths[i];
    return [points[i][0] + r * (points[i + 1][0] - points[i][0]), points[i][1] + r * (points[i + 1][1] - points[i][1])];
  }
  return <g aria-label={label}><title>{`${label}: ${format(scale(power, .001))} kW`}</title>
    <polyline points={points.map(p => p.join(',')).join(' ')} fill="none" stroke={active ? color : '#435c65'} strokeWidth={width} strokeLinejoin="round" strokeLinecap="round" opacity={active ? .85 : .5}/>
    {flowing && length > 0 && Array.from({length: Math.ceil(length / 36)}, (_, i) => {
      let distance = ((time / 25 + i * 36) % length + length) % length;
      if (flow! < 0) distance = length - distance;
      const [x, y] = point(distance);
      return <circle key={i} cx={x} cy={y} r={2.6} fill="#fff5d2"/>;
    })}
  </g>;
}

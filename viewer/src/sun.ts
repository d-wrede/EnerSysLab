import type { Replay } from './data';
import { interpolate } from './data';

/** South-facing sky projection. Azimuth stays monotone during daylight. */
export function sunPosition(data: Replay, time: number) {
  const up = interpolate(data.sun.up, data.time_s, time) ?? -1;
  const east = interpolate(data.sun.east, data.time_s, time) ?? 0;
  const north = data.sun.north ? interpolate(data.sun.north, data.time_s, time) : null;
  // Legacy replay JSON did not include north. Its clock remains monotone too.
  const hour = ((time % 86400) + 86400) % 86400 / 3600;
  let bearing = north === null ? (hour - 13) * Math.PI / 12 : Math.atan2(east, north) - Math.PI;
  if (north !== null && bearing < -Math.PI) bearing += 2 * Math.PI;
  return {x: 620 + bearing * 230, y: 435 - up * 340, up};
}

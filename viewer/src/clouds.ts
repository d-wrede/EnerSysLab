import type { Replay, Value } from './data';
import { interpolate } from './data';

interface DensityAnchors { times: number[]; values: number[] }
const cache = new WeakMap<Replay, DensityAnchors>();

/** Infer only in daylight; bridge the intervening night in absolute time. */
export function cloudDensity(data: Replay, time: number): Value {
  if (!data.weather) return null;
  const ghi = interpolate(data.weather.ghi_w_per_m2, data.time_s, time, true);
  const clear = interpolate(data.sun.clear_ghi_w_per_m2, data.time_s, time, true);
  // Missing daytime measurements remain unknown, not an inferred clear sky.
  if (clear === null || (clear > 20 && ghi === null)) return null;
  let anchors = cache.get(data);
  if (!anchors) {
    anchors = { times: [], values: [] };
    for (let i = 0; i < data.time_s.length; i++) {
      const actual = data.weather.ghi_w_per_m2[i];
      const reference = data.sun.clear_ghi_w_per_m2[i];
      if (actual !== null && Number.isFinite(actual) && reference > 20) {
        anchors.times.push(data.time_s[i]);
        anchors.values.push(Math.max(0, Math.min(1, 1 - actual / reference)));
      }
    }
    cache.set(data, anchors);
  }
  if (!anchors.times.length) return null;
  // At run boundaries hold the nearest daylight value: no annual wrapping.
  if (time <= anchors.times[0]) return anchors.values[0];
  return interpolate(anchors.values, anchors.times, time);
}

export type Value = number | null;
export interface Channel { unit: string; kind: string; timing?: string; values: Value[] }
export interface Ground {
  channels: (string | null)[][];
  active_chains: boolean[];
  distances_m: number[];
  heights_m: number[];
  bottom_chain: number;
}
export interface Replay {
  replay_version: string; title: string; time_s: number[];
  calendar: string; inventory_reference_deg_c: number;
  time_reference: { origin?: string } | null;
  roles: Record<'storage' | 'solar' | 'boiler' | 'load', string> & {buffer?: string; solar_fields?: string[]; boilers?: string[]};
  routing?: string | null;
  metrics?: Record<string, Channel>;
  thermal_metric_display?: Record<string, string[]>;
  thermal_metric_references?: Record<string, {reference_temperature_k?:number;ambient_temperature_k?:number}>;
  buffer?: {charge_source?: "solar" | "pellet"; component_id: string; volume_m3: number; capacity_j_per_k: Value} | null;
  graph: { components: Record<string, { kind: string; model: string; parameters: Record<string, unknown> }>; connections: {from: string; to: string}[] };
  traces: Record<string, { channels: Record<string, Channel>; layers: string[]; layer_thicknesses_m?: number[] | null; ground?: Ground | null }>;
  weather: { ghi_w_per_m2: Value[] } | null;
  sun: { east: number[]; north?: number[]; up: number[]; clear_ghi_w_per_m2: number[] };
  warnings: string[]; assumptions: string[];
}
export function interval(times: number[], time: number): number {
  let low = 0, high = times.length - 1;
  while (low < high) { const mid = Math.ceil((low + high) / 2); if (times[mid] <= time) low = mid; else high = mid - 1; }
  return low;
}
export function interpolate(values: Value[], times: number[], time: number, hold = false): Value {
  const i = interval(times, time), a = values[i];
  if (!Number.isFinite(a)) return null;
  if (hold || i === times.length - 1 || time === times[i]) return a;
  const b = values[i + 1];
  return a === null || b === null || !Number.isFinite(b) ? null : a + (b - a) * (time - times[i]) / (times[i + 1] - times[i]);
}
export function value(data: Replay, component: string, channel: string, time: number): Value {
  const c = data.traces[component]?.channels[channel];
  return c ? interpolate(c.values, data.time_s, time, c.kind === 'interval_mean' || c.kind === 'discrete') : null;
}
export function heat(data: Replay, channel: string, time: number): Value {
  return value(data, data.roles.storage, channel, time);
}
export function energy(data: Replay, channel: string, time: number): Value {
  const c = data.metrics?.[channel];
  return c ? interpolate(c.values, data.time_s, time, c.kind === 'interval_mean') : heat(data, channel, time);
}
export const format = (n: Value, digits = 1) => n === null ? '—' : n.toLocaleString('de-DE', { maximumFractionDigits: digits, minimumFractionDigits: digits });
export const scale = (n: Value, factor: number) => n === null ? null : n * factor;
export const celsius = (n: Value) => n === null ? null : n - 273.15;
export function temperatureColor(k: Value): string {
  if (k === null || !Number.isFinite(k)) return 'url(#missing)';
  const ratio = Math.max(0, Math.min(1, (k - 273.15) / 100));
  return `hsl(${225 - 225 * ratio} 75% ${58 - 12 * ratio}%)`;
}
// Absolute simulation time is the only animation clock. Seeking has no state.
export function cloudState(time: number, damping: number) {
  return Array.from({ length: 20 }, (_, i) => ({
    x: ((i * 193.7 + time / (110 + i * 7)) % 1360) - 120,
    y: 35 + (i * 43.1 % 240),
    size: .7 + (i * .17 % .7),
    opacity: Math.max(0, Math.min(1, damping * 20 - i)) * .92,
  }));
}
export const origin = Date.UTC(2015, 0, 1);
export function calendarText(time: number): string {
  return new Date(origin + time * 1000).toLocaleString('de-DE', { timeZone: 'UTC', day: '2-digit', month: 'long', year: 'numeric', hour: '2-digit', minute: '2-digit' });
}

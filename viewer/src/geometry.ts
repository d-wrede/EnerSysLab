export type Point = readonly [number, number];
export interface Box { x: number; y: number; width: number; height: number }
/** Ports are normalized to the component bounds; waypoints remain layout-owned. */
export function port(box: Box, relative: Point): Point {
  return [box.x + relative[0] * box.width, box.y + relative[1] * box.height];
}
export function route(start: Point, end: Point, waypoints: readonly Point[] = []): Point[] {
  const anchors = [start, ...waypoints, end];
  const result: Point[] = [start];
  for (const next of anchors.slice(1)) {
    const previous = result[result.length - 1];
    if (previous[0] !== next[0] && previous[1] !== next[1]) result.push([next[0], previous[1]]);
    if (previous[0] !== next[0] || previous[1] !== next[1]) result.push(next);
  }
  return result;
}
/** Invalid geometry falls back to equal schematic bands, never invented temperatures. */
export function layerBands(count: number, thicknesses?: number[] | null): {offset:number; fraction:number}[] {
  const valid = thicknesses?.length === count && thicknesses.every(x => Number.isFinite(x) && x > 0);
  const weights = valid ? thicknesses! : Array(count).fill(1);
  const total = weights.reduce((a,b) => a+b,0);
  let offset = 0;
  return weights.map(w => { const band = {offset, fraction:w/total}; offset += band.fraction; return band; });
}

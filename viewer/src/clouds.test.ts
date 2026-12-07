import { strict as assert } from 'node:assert';
import { test } from 'node:test';
import type { Replay } from './data';
import { cloudState } from './data';
import { cloudDensity } from './clouds';

const hours = (values: number[]) => values.map(t => t * 3600);
function fixture(): Replay {
  return {
    time_s: hours([0,8,18,24,32,42,48]),
    weather: {ghi_w_per_m2: [0,20,20,0,80,80,0]},
    sun: {clear_ghi_w_per_m2: [0,100,100,0,100,100,0]},
  } as Replay;
}
test('night density linearly connects dusk and dawn using actual timestamps', () => {
  const data = fixture();
  assert.equal(cloudDensity(data, 18*3600), .8);
  assert.ok(Math.abs(cloudDensity(data, 32*3600)! - .2) < 1e-12);
  assert.ok(Math.abs(cloudDensity(data, 25*3600)! - .5) < 1e-12);
  for (const hour of [18,20,24,25,30,32]) {
    assert.ok(Math.abs(cloudDensity(data,hour*3600)! - (.8 + (.2-.8)*(hour-18)/14)) < 1e-12);
  }
  const state = cloudState(24*3600, cloudDensity(data,24*3600)!);
  assert.ok(state.some(c => c.opacity > 0));
  cloudDensity(data,40*3600);
  assert.deepEqual(cloudState(24*3600,cloudDensity(data,24*3600)!),state);
});
test('partial runs hold the nearest known day, never wrap the year', () => {
  const data = fixture();
  assert.equal(cloudDensity(data,0), .8);
  assert.ok(Math.abs(cloudDensity(data,48*3600)! - .2) < 1e-12);
});
test('unavailable forcing or all-night coverage stays unknown', () => {
  const noWeather = {...fixture(),weather:null};
  assert.equal(cloudDensity(noWeather,0),null);
  const noDay = fixture();
  noDay.sun.clear_ghi_w_per_m2.fill(0);
  assert.equal(cloudDensity(noDay,12*3600),null);
  const missing = fixture();
  missing.weather!.ghi_w_per_m2[1] = null;
  assert.equal(cloudDensity(missing,8*3600),null);
});

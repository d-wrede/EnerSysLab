import { strict as assert } from 'node:assert';
import { test } from 'node:test';
import { cloudState, interpolate, interval, temperatureColor } from './data';
test('state interpolation, interval powers and missing samples', () => {
  const times = [0, 10, 40];
  assert.equal(interval(times, 10), 1);
  assert.equal(interpolate([0,100,700], times, 25), 400);
  assert.equal(interpolate([10,20,20], times, 25, true), 20);
  assert.equal(interpolate([0,null,5], times, 5), null);
  assert.equal(interpolate([0,null,5], times, 40), 5);
});
test('clouds depend on absolute time, persist at night and grow with damping', () => {
  const a = cloudState(123456, .8);
  cloudState(765432, .2);
  assert.deepEqual(cloudState(123456, .8), a);
  assert.ok(a.filter(c => c.opacity > 0).length > cloudState(123456,.2).filter(c => c.opacity > 0).length);
  assert.ok(cloudState(123456,1).every(c => c.opacity > 0));
  assert.notEqual(temperatureColor(null), temperatureColor(273.15));
});


test('logarithmic speed control reaches 15 minutes/s and 14 days/s', async () => {
  const { playbackRate, sliderPosition, rateLabel } = await import('./playback');
  assert.equal(playbackRate(0), 900);
  assert.equal(playbackRate(1), 14 * 86400);
  assert.ok(Math.abs(playbackRate(.5) ** 2 - 900 * 14 * 86400) < .001);
  for (const rate of [900, 3600, 3 * 86400, 4 * 86400, 14 * 86400]) {
    assert.ok(Math.abs(playbackRate(sliderPosition(rate)) - rate) < 1e-6);
  }
  assert.equal(rateLabel(900), '15 Minuten / Sekunde');
  assert.equal(rateLabel(3600), '1 Stunde / Sekunde');
  assert.equal(rateLabel(4 * 86400), '4 Tage / Sekunde');
});

test('soil tiles join side slopes and cover the full floor without gaps', async () => {
  const { groundTiles } = await import('./ground');
  const { layout } = await import('./tempelhof-layout');
  const tiles = groundTiles(10, 10);
  const left = tiles.filter(t => t.surface === 'left');
  for (let row = 0; row < 10; row++) {
    const cells = left.filter(t => t.chain === row);
    for (let cell = 0; cell < 9; cell++) {
      assert.deepEqual(cells[cell].vertices[1], cells[cell + 1].vertices[0]);
      assert.deepEqual(cells[cell].vertices[2], cells[cell + 1].vertices[3]);
    }
    if (row < 9) assert.deepEqual(cells[0].vertices[3], left.find(t => t.chain === row + 1 && t.cell === 0)!.vertices[0]);
  }
  assert.deepEqual(left[0].vertices[0], [layout.pit.left, layout.pit.top]);
  const floor = tiles.filter(t => t.surface === 'floor');
  assert.equal(floor.length, 10);
  floor.forEach(t => {
    assert.equal(t.vertices[1][0] - t.vertices[0][0], layout.pit.bottomRight - layout.pit.bottomLeft);
  });
  for (let cell = 0; cell < 9; cell++) assert.deepEqual(floor[cell].vertices[3], floor[cell + 1].vertices[0]);
});


test('TRY2015 display dates preserve the native non-leap annual clock', async () => {
  const { origin, calendarText } = await import('./data');
  assert.equal(new Date(origin).toISOString(), '2015-01-01T00:00:00.000Z');
  assert.match(calendarText(0), /2015/);
  assert.match(calendarText(364 * 86400), /31.*Dezember.*2015/);
  assert.equal(new Date(origin + 365 * 86400 * 1000).toISOString(), '2016-01-01T00:00:00.000Z');
});

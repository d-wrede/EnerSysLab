import { strict as assert } from 'node:assert';
import { test } from 'node:test';
import type { Replay } from './data';
import { sunPosition } from './sun';

function day(declination: number): Replay {
  const lat=49.128 * Math.PI/180, dec=declination*Math.PI/180;
  const time_s: number[]=[], east: number[]=[], north: number[]=[], up: number[]=[];
  for(let i=0;i<=144;i++) {
    const angle=(i/144*360-180)*Math.PI/180;
    time_s.push(i*600);
    east.push(-Math.cos(dec)*Math.sin(angle));
    north.push(Math.cos(lat)*Math.sin(dec)-Math.sin(lat)*Math.cos(dec)*Math.cos(angle));
    up.push(Math.sin(lat)*Math.sin(dec)+Math.cos(lat)*Math.cos(dec)*Math.cos(angle));
  }
  return {time_s,sun:{east,north,up}} as Replay;
}
test('winter, equinox and summer sunrise-to-sunset paths never bounce', () => {
  for(const declination of [-23.44,0,23.44]) {
    const data=day(declination);
    const positions=data.time_s.map(t=>sunPosition(data,t)).filter(p=>p.up>=0);
    assert.ok(positions.length>30);
    for(let i=1;i<positions.length;i++) {
      assert.ok(positions[i].x>positions[i-1].x);
      assert.ok(positions[i].x-positions[i-1].x<30);
    }
    assert.ok(sunPosition(data,0).y>500);
    assert.ok(sunPosition(data,43200).y<400);
    const early=data.time_s.findIndex(t=>sunPosition(data,t).up>=0);
    assert.ok(sunPosition(data,data.time_s[early-1]).y>=435);
  }
});
test('legacy JSON also follows a monotone daytime clock and deterministic seeking', () => {
  const data=day(23.44);
  delete data.sun.north;
  assert.ok(sunPosition(data,8*3600).x<sunPosition(data,9*3600).x);
  const before=sunPosition(data,12345);
  sunPosition(data,50000);
  assert.deepEqual(sunPosition(data,12345),before);
});

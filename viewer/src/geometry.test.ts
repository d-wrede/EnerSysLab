import { strict as assert } from 'node:assert';
import { test } from 'node:test';
import { renderToStaticMarkup } from 'react-dom/server';
import { createElement } from 'react';
import { port, route, layerBands } from './geometry';
import { WaterLayers } from './storage-components';
import { interpolate, temperatureColor } from './data';
import { layout } from './tempelhof-layout';
test('relative ports follow translation and resize; routes stay orthogonal', () => {
  assert.deepEqual(port({x:10,y:20,width:80,height:200},[1,.25]),[90,70]);
  assert.deepEqual(route([0,0],[10,20]),[[0,0],[10,0],[10,20]]);
  for(const path of Object.values(layout.pipes)) for(let i=1;i<path.length;i++) {
    assert.ok(path[i][0] === path[i-1][0] || path[i][1] === path[i-1][1]);
  }
});
test('physical thickness, arbitrary layer counts and invalid geometry', () => {
  assert.deepEqual(layerBands(2,[1,3]),[{offset:0,fraction:.25},{offset:.25,fraction:.75}]);
  for(const count of [1,3,40]) assert.equal(layerBands(count).length,count);
  assert.deepEqual(layerBands(2,[0,3]),layerBands(2));
  const markup=renderToStaticMarkup(createElement(WaterLayers,{box:{x:0,y:0,width:40,height:100},channels:['hot','cold'],temperatures:[353.15,null],thicknesses:[1,3]}));
  assert.match(markup,/height="25.2"/);
  assert.match(markup,/Schicht 1: 80,0 °C/);
  assert.match(markup,/url\(#missing\)/);
});
test('nonfinite and absent values never produce a fabricated color or reading', () => {
  assert.equal(temperatureColor(NaN),temperatureColor(null));
  assert.equal(interpolate([NaN,300],[0,10],0),null);
  assert.equal(interpolate([300,Infinity],[0,10],5),null);
});

test('flow direction follows signed mass flow and zero flow suppresses animation', async () => {
  const { Flow } = await import('./Flow');
  const props={points:[[0,0],[100,0]],power:100000,time:250,label:'Synthetic'};
  const render=(flow:number)=>renderToStaticMarkup(createElement('svg',null,createElement(Flow,{...props,flow})));
  assert.match(render(1), /cx="10"/);
  assert.match(render(-1), /cx="90"/);
  assert.doesNotMatch(render(0), /<circle/);
  assert.doesNotMatch(render(NaN), /<circle/);
});

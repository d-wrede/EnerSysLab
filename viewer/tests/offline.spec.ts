import { test, expect } from '@playwright/test';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
const html = resolve(process.env.REPLAY_HTML || '../results/schloss_tempelhof/solar_70/replay.html');
test('offline file playback, seeking, speed, calendar, deterministic scene', async ({ page, context }) => {
  const errors: string[] = [], network: string[] = [];
  page.on('pageerror', e => errors.push(e.message));
  page.on('request', r => { if (/^https?:/.test(r.url())) network.push(r.url()); });
  await context.setOffline(true);
  await page.goto(pathToFileURL(html).href);
  const scene = page.getByRole('img');
  await expect(scene).toBeVisible({timeout:30000});
  await expect(page.getByLabel('Simulationszeit',{exact:true})).toHaveValue('2015-01-01T00:00');
  const snapshot = () => scene.evaluate(e => e.outerHTML);
  await page.getByRole('button', {name:/^Jul/ ,exact:true}).click();
  await page.getByRole('button', {name:'+24 h',exact:true}).click();
  await page.getByRole('button', {name:'+1 h',exact:true}).click();
  const state = await snapshot();
  await page.getByRole('button', {name:'+7 Tage',exact:true}).click();
  await page.getByRole('button', {name:'−7 Tage',exact:true}).click();
  expect(await snapshot()).toBe(state);
  await page.getByRole('button', {name:'−24 h',exact:true}).click();
  await page.getByRole('button', {name:'+24 h',exact:true}).click();
  expect(await snapshot()).toBe(state);
  await page.getByRole('button', {name:'−1 h',exact:true}).click();
  await page.getByRole('button', {name:'+1 h',exact:true}).click();
  expect(await snapshot()).toBe(state);
  await page.getByLabel('Simulationszeit', {exact:true}).fill('2015-06-21T12:00');
  const dateState = await snapshot();
  await page.getByRole('slider', {name:'Zeitleiste'}).focus();
  await page.getByRole('slider', {name:'Zeitleiste'}).press('Home');
  await page.getByLabel('Simulationszeit', {exact:true}).fill('2015-06-21T12:00');
  expect(await snapshot()).toBe(dateState);
  await page.getByRole('slider', {name:'Tempo',exact:true}).focus();
  await page.getByRole('slider', {name:'Tempo',exact:true}).press('Home');
  await expect(page.getByRole('slider', {name:'Tempo',exact:true})).toHaveAttribute('aria-valuetext','15 Minuten / Sekunde');
  await page.getByRole('button', {name:'Play',exact:true}).click();
  const start = Number(await scene.getAttribute('data-time'));
  await page.waitForTimeout(300);
  const slow = Number(await scene.getAttribute('data-time')) - start;
  await page.getByRole('slider', {name:'Tempo',exact:true}).focus();
  await page.getByRole('slider', {name:'Tempo',exact:true}).press('End');
  await expect(page.getByRole('slider', {name:'Tempo',exact:true})).toHaveAttribute('aria-valuetext','14 Tage / Sekunde');
  const fastStart = Number(await scene.getAttribute('data-time'));
  await page.waitForTimeout(300);
  const fast = Number(await scene.getAttribute('data-time')) - fastStart;
  expect(slow).toBeGreaterThan(0);
  expect(fast).toBeGreaterThan(slow * 5);
  await page.getByRole('button', {name:'Pause',exact:true}).click();
  const paused = await snapshot();
  await page.waitForTimeout(100);
  expect(await snapshot()).toBe(paused);
  await page.screenshot({path:'../results/schloss_tempelhof/solar_70/replay-preview.png',fullPage:true});
  expect(errors).toEqual([]);
  expect(network).toEqual([]);
});

test('displayed source audit: sunny charging, cold extraction and final totals', async ({page,context}) => {
  const { readFileSync, existsSync } = await import('node:fs');
  const { dirname } = await import('node:path');
  const auditPath = resolve(dirname(html), 'replay_verification.json');
  test.skip(!existsSync(auditPath), 'Run scripts/verify_replay.py to supply independent native-data evidence.');
  const audit = JSON.parse(readFileSync(auditPath,'utf8'));
  await context.setOffline(true);
  await page.goto(pathToFileURL(html).href);
  const scene = page.getByRole('img');
  await expect(scene).toBeVisible({timeout:30000});
  const fmt = (n: number, digits = 1) => n.toLocaleString('de-DE',{minimumFractionDigits:digits,maximumFractionDigits:digits});
  for (const [label, raw] of Object.entries(audit.checks)) {
    const check = raw as {time_s:number;values:Record<string,number>};
    const date = new Date(Date.UTC(2015,0,1)+check.time_s*1000).toISOString().slice(0,16);
    await page.getByLabel('Simulationszeit',{exact:true}).fill(date);
    const values = check.values;
    await expect(scene).toContainText(`${fmt(values['solar_energy_j:mean_w']/1000,0)} kW Wärme`);
    await expect(scene).toContainText(`${fmt(values['delivered_energy_j:mean_w']/1000,0)} kW geliefert`);
    await expect(scene).toContainText(`${fmt(values.stored_energy_j/3.6e9)} MWh`);
    for (const [channel, amount] of Object.entries(values)) {
      if (/^layer_\d+_temperature_k$/.test(channel)) await expect(scene).toContainText(`${fmt(amount-273.15)} °C`);
    }
    for (const channel of ['solar_energy_j','boiler_energy_j','delivered_energy_j']) await expect(scene).toContainText(`${fmt(values[channel]/3.6e9)} MWh`);
    await page.screenshot({path:resolve(dirname(html),`replay-${label}.png`),fullPage:true});
  }
  await page.getByRole('slider',{name:'Zeitleiste'}).focus();
  await page.getByRole('slider',{name:'Zeitleiste'}).press('End');
  for (const raw of Object.values(audit.totals)) {
    const total = raw as {final_mwh:number};
    await expect(scene).toContainText(`${fmt(total.final_mwh)} MWh`);
  }
});


test('synthetic full soil profiles render contiguous tiles behind pipes', async ({page,context}) => {
  const { readFileSync } = await import('node:fs');
  const bundle = readFileSync(resolve('../src/enersyslab/viewer_assets/replay.js'),'utf8');
  const data = {
    replay_version:'1.0', title:'Synthetic ground fixture', time_s:[0,3600],
    roles:{storage:'ptes',solar:'solar',boiler:'boiler',load:'houses'},
    graph:{components:{ptes:{parameters:{ground:{layers:4},upper_side_boundary:'air'}},solar:{parameters:{}},boiler:{parameters:{nominal_heat_power_w:500000}},houses:{parameters:{}}},connections:[]},
    traces:{ptes:{layers:['layer_0_temperature_k','layer_1_temperature_k','layer_2_temperature_k'],channels:{} as Record<string,unknown>,ground:{channels:[] as string[][],active_chains:[false,true,true],bottom_chain:2}}},
    sun:{east:[0,0],up:[.5,.5],clear_ghi_w_per_m2:[600,600]},weather:null,warnings:[],assumptions:['Clearly synthetic browser fixture'],
  };
  const channel = (name:string, first:number, last=first, kind='continuous') => { data.traces.ptes.channels[name]={unit:'K',kind,values:[first,last]}; };
  for(const name of ['solar_energy_j','boiler_energy_j','delivered_energy_j','unmet_energy_j','stored_energy_j']) {channel(name,0,100);channel(name+':mean',100,100,'interval_mean');}
  for(let row=0;row<3;row++) {
    channel(`layer_${row}_temperature_k`,320-row);
    const channels=[];
    for(let cell=0;cell<4;cell++) {
      const name=`ground_layer_${row}_cell_${cell}_temperature_k`;
      channels.push(name);channel(name,280+row*10+cell,282+row*10+cell);
    }
    data.traces.ptes.ground.channels.push(channels);
  }
  await context.setOffline(true);
  await page.setContent(`<html><div id="root"></div><script type="application/json" id="replay-data">${JSON.stringify(data)}</script><script>${bundle}</script></html>`);
  const ground=page.getByTestId('ground-cells');
  await expect(ground).toBeVisible();
  const cell=ground.locator('[data-surface="left"][data-chain="1"][data-cell="2"]');
  await expect(cell).toHaveAttribute('data-temperature-k','292');
  await expect(cell).not.toHaveAttribute('fill','url(#missing)');
  await expect(cell).toHaveAttribute('aria-label',/18,9 °C/);
  const floor=ground.locator('[data-surface="floor"]');
  await expect(floor).toHaveCount(4);
  await expect(floor.first()).toHaveAttribute('points','460,660 710,660 710,677.5 460,677.5');
  const inFront=await ground.evaluate(e => Boolean(e.compareDocumentPosition(document.querySelector('[aria-label="Netzrücklauf"]')!) & Node.DOCUMENT_POSITION_FOLLOWING));
  expect(inFront).toBe(true);
  const timeline=page.getByRole('slider',{name:'Zeitleiste',exact:true});
  await timeline.focus();await timeline.press('End');
  await expect(cell).toHaveAttribute('data-temperature-k','294');
  await timeline.press('Home');
  await expect(cell).toHaveAttribute('data-temperature-k','292');
  // Reuse the synthetic scene to exercise an evening-to-morning transition.
  data.time_s=[0,6,18,24,30,42,48].map(t=>t*3600);
  for(const raw of Object.values(data.traces.ptes.channels)) {
    const channel=raw as {values:number[]};
    channel.values=data.time_s.map(()=>channel.values[0]);
  }
  Object.assign(data, {
    weather:{ghi_w_per_m2:[0,20,20,0,80,80,0]},
    sun:{east:data.time_s.map(()=>0),up:[-.5,.5,.1,-.5,.1,.5,-.5],clear_ghi_w_per_m2:[0,100,100,0,100,100,0]},
  });
  await page.setContent(`<html><div id="root"></div><script type="application/json" id="replay-data">${JSON.stringify(data)}</script><script>${bundle}</script></html>`);
  await page.getByLabel('Simulationszeit',{exact:true}).fill('2015-01-02T00:00');
  const clouds=page.locator('[aria-label="Wolkenschicht"]');
  await expect(clouds).toHaveAttribute('data-density','0.5');
  expect(await clouds.locator(':scope > g').evaluateAll(nodes=>nodes.filter(n=>Number(n.getAttribute('opacity'))>0).length)).toBeGreaterThan(0);
  const night=await clouds.evaluate(e=>e.outerHTML);
  await page.getByLabel('Simulationszeit',{exact:true}).fill('2015-01-02T06:00');
  await page.getByLabel('Simulationszeit',{exact:true}).fill('2015-01-02T00:00');
  expect(await clouds.evaluate(e=>e.outerHTML)).toBe(night);
});

test('sun stays behind terrain, buffer and two-field heat use saved routing data', async ({page,context}) => {
  const { existsSync } = await import('node:fs');
  const routed = resolve(process.env.REPLAY_ROUTED_HTML || '../results/tempelhof_direct_buffer/cli-smoke/replay.html');
  test.skip(!existsSync(routed),'Export the saved direct-buffer smoke run for this acceptance check.');
  await context.setOffline(true);
  await page.goto(pathToFileURL(routed).href);
  await expect(page.getByTestId('buffer')).toContainText('Bestandspuffer · 15 m³');
  await expect(page.getByRole('img')).toContainText('Solarthermie · 2 Felder');
  const sun=page.getByTestId('sun'),terrain=page.getByTestId('terrain');
  await expect(sun).not.toHaveAttribute('opacity');
  expect(await sun.evaluate(e=>Boolean(e.compareDocumentPosition(document.querySelector('[data-testid="terrain"]')!) & Node.DOCUMENT_POSITION_FOLLOWING))).toBe(true);
  await expect(terrain.locator('path').first()).not.toHaveAttribute('opacity');
  await page.getByRole('slider',{name:'Zeitleiste',exact:true}).focus();
  await page.getByRole('slider',{name:'Zeitleiste',exact:true}).press('End');
  const buffer=page.getByTestId('buffer');
  await expect(buffer).not.toContainText('noch nicht im Lauf enthalten');
  await expect(buffer.locator('[data-channel] rect').first()).not.toHaveAttribute('fill','url(#missing)');
  await page.screenshot({path:resolve('../results/tempelhof_direct_buffer/cli-smoke/replay-preview.png'),fullPage:true});
});

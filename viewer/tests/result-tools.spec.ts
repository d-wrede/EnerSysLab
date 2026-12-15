import { test, expect } from '@playwright/test';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const root = process.env.RESULT_TOOLS_OUTPUT;
const fmt = (n: number, digits = 1) => n.toLocaleString('de-DE', {minimumFractionDigits: digits, maximumFractionDigits: digits});
const color = (k: number) => {
  const r = Math.max(0, Math.min(1, (k - 273.15) / 100));
  return `hsl(${225 - 225 * r} 75% ${58 - 12 * r}%)`;
};
for (const name of ['A', 'B', 'C', 'D', 'irregular']) {
  test(`exported modular ${name}: native values, profiles and playback offline`, async ({page, context}) => {
    test.skip(!root, 'Generate the CLI matrix with RESULT_TOOLS_OUTPUT first.');
    const directory = resolve(root!, name);
    const reference = JSON.parse(readFileSync(resolve(directory, 'browser_reference.json'), 'utf8')) as {time_s: number; values: Record<string, number>}[];
    const data = JSON.parse(readFileSync(resolve(directory, 'replay.json'), 'utf8'));
    const errors: string[] = [], network: string[] = [];
    page.on('pageerror', e => errors.push(e.message));
    page.on('console', m => { if (m.type() === 'error') errors.push(m.text()); });
    page.on('request', r => { if (/^https?:/.test(r.url())) network.push(r.url()); });
    await context.setOffline(true);
    await page.goto(pathToFileURL(resolve(directory, 'replay.html')).href);
    const scene = page.getByRole('img');
    await expect(scene).toBeVisible();
    const timeline = page.getByRole('slider', {name:'Zeitleiste', exact:true});
    const snapshots: string[] = [];
    for (const [i, check] of reference.entries()) {
      await timeline.evaluate((e, time) => {
        Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(e, String(time));
        e.dispatchEvent(new Event('input', {bubbles:true}));
      }, check.time_s);
      await expect(scene).toHaveAttribute('data-time', String(check.time_s));
      for (const [key, label] of [['solar', 'Wärme'], ['delivered', 'geliefert'], ['boiler', 'Wärme']]) {
        await expect(scene).toContainText(`${fmt(check.values[`${key}_power_w`] / 1000, 0)} kW ${label}`);
        await expect(scene).toContainText(`${fmt(check.values[`${key}_energy_j`] / 3.6e9)} MWh`);
      }
      await expect(scene).toContainText(`${fmt(check.values.stored_energy_j / 3.6e9)} MWh`);
      await expect(page.getByTestId('buffer')).toContainText(`${fmt(check.values.buffer_temperature_k - 273.15)} °C`);
      const layers = page.getByTestId('ptes-layers').locator(':scope > g');
      await expect(layers).toHaveCount(data.traces.ptes.layers.length);
      for (const [j, channel] of data.traces.ptes.layers.entries()) {
        await expect(layers.nth(j)).toHaveAttribute('data-channel', channel);
        await expect(layers.nth(j)).toContainText(`${fmt(check.values[channel] - 273.15)} °C`);
        await expect(layers.nth(j).locator('rect')).toHaveAttribute('fill', color(check.values[channel]));
      }
      const positions = await layers.locator('rect').evaluateAll(nodes => nodes.map(n => Number(n.getAttribute('y'))));
      expect(positions.every((v, j) => j === 0 || positions[j - 1] < v)).toBe(true);
      expect(data.traces.ptes.layers).toEqual(Array.from({length:10}, (_, j) => `layer_${j}_temperature_k`));
      const bufferLayers = page.getByTestId('buffer-layers').locator('rect');
      await expect(bufferLayers).toHaveCount(['A', 'irregular'].includes(name) ? 5 : 1);
      for (const [j, channel] of data.traces.buffer.layers.entries()) {
        await expect(bufferLayers.nth(j)).toHaveAttribute('fill', color(check.values[`buffer.${channel}`]));
      }
      const groundCell = page.getByTestId('ground-cells').locator('[data-surface="left"][data-chain="1"][data-cell="2"]');
      expect(Number(await groundCell.getAttribute('data-temperature-k'))).toBeCloseTo(check.values.ground_temperature_k, 9);
      for (const [label, channel] of [['Solarwärme lädt PTES', 'new_charge'], ['PTES versorgt Wärmenetz', 'ptes_discharge'], ['Wärme zu den Häusern', 'delivered'], ['Solarwärme lädt Bestandspuffer', 'existing_charge']]) {
        const flow = page.getByLabel(label, {exact:true});
        const power = check.values[`${channel}_power_w`];
        const active = Math.abs(power) > 1;
        await expect(flow.locator('title')).toHaveText(`${label}: ${fmt(power / 1000)} kW`);
        expect(Number(await flow.locator('polyline').getAttribute('stroke-width'))).toBeCloseTo(active ? 2 + 13 * Math.min(1, Math.sqrt(Math.abs(power) / 1e6)) : 2, 9);
        expect(await flow.locator('circle').count() > 0).toBe(active);
        if (active) {
          const points = (await flow.locator('polyline').getAttribute('points'))!.split(' ').map(p => p.split(',').map(Number));
          const lengths = points.slice(1).map((p, j) => Math.hypot(p[0] - points[j][0], p[1] - points[j][1]));
          const length = lengths.reduce((a, b) => a + b, 0);
          let distance = ((check.time_s / 25) % length + length) % length;
          if (power < 0) distance = length - distance;
          let segment = 0;
          while (segment < lengths.length - 1 && distance > lengths[segment]) distance -= lengths[segment++];
          const ratio = distance / lengths[segment];
          const particle = flow.locator('circle').first();
          expect(Number(await particle.getAttribute('cx'))).toBeCloseTo(points[segment][0] + ratio * (points[segment + 1][0] - points[segment][0]), 8);
          expect(Number(await particle.getAttribute('cy'))).toBeCloseTo(points[segment][1] + ratio * (points[segment + 1][1] - points[segment][1]), 8);
        }
      }
      snapshots.push(await page.getByTestId('ptes-layers').evaluate(e => e.outerHTML));
      await page.screenshot({path:resolve(directory, `browser-${i}.png`), fullPage:true});
    }
    expect(snapshots[0]).not.toBe(snapshots[2]);
    await timeline.focus(); await timeline.press('Home');
    const speed = page.getByRole('slider', {name:'Tempo', exact:true});
    await speed.focus(); await speed.press('Home');
    await page.clock.install();
    await page.getByRole('button', {name:'Play', exact:true}).click();
    await page.clock.runFor(250);
    const elapsed = Number(await scene.getAttribute('data-time')) - reference[0].time_s;
    expect(elapsed).toBeGreaterThan(150);
    expect(elapsed).toBeLessThan(300);
    await page.getByRole('button', {name:'Pause', exact:true}).click();
    const paused = await scene.getAttribute('data-time');
    await page.clock.runFor(100);
    await expect(scene).toHaveAttribute('data-time', paused!);
    await timeline.focus(); await timeline.press('End');
    await expect(scene).toHaveAttribute('data-time', String(reference.at(-1)!.time_s));
    await expect(page.getByRole('button', {name:'Play', exact:true})).toBeVisible();
    expect(errors).toEqual([]); expect(network).toEqual([]);
  });
}

test('exported seasonal coverage clamps seeking and replay to its actual start', async ({page, context}) => {
  const { existsSync } = await import('node:fs');
  const directory = resolve(root || '../results/result-tools', 'spring');
  test.skip(!existsSync(resolve(directory, 'replay.json')), 'Optional local three-hour spring run.');
  const data = JSON.parse(readFileSync(resolve(directory, 'replay.json'), 'utf8'));
  const start = data.time_s[0], end = data.time_s.at(-1);
  expect(start).toBeGreaterThan(0);
  await context.setOffline(true);
  await page.goto(pathToFileURL(resolve(directory, 'replay.html')).href);
  const scene = page.getByRole('img');
  await expect(scene).toHaveAttribute('data-time', String(start));
  await page.getByRole('button', {name:'−7 Tage', exact:true}).click();
  await expect(scene).toHaveAttribute('data-time', String(start));
  const timeline = page.getByRole('slider', {name:'Zeitleiste', exact:true});
  await expect(timeline).toHaveAttribute('min', String(start));
  await timeline.focus(); await timeline.press('End');
  await expect(scene).toHaveAttribute('data-time', String(end));
  await page.getByRole('button', {name:'Play', exact:true}).click();
  await expect.poll(async () => Number(await scene.getAttribute('data-time'))).toBeLessThan(end);
  await page.getByRole('button', {name:'Pause', exact:true}).click();
  await timeline.focus(); await timeline.press('Home');
  await page.screenshot({path:resolve(directory, 'browser-start.png'), fullPage:true});
});

test('optional missing measurements stay missing in a real mixed-buffer replay', async ({page, context}) => {
  test.skip(!root, 'Generate the CLI matrix first.');
  const data = JSON.parse(readFileSync(resolve(root!, 'B/replay.json'), 'utf8'));
  for (const c of ['mean_temperature_k', 'temperature_k', 'layer_0_temperature_k']) delete data.traces.buffer.channels[c];
  data.traces.ptes.ground.channels[1][2] = null;
  const errors: string[] = [];
  page.on('pageerror', e => errors.push(e.message));
  const bundle = readFileSync(resolve('../src/enersyslab/viewer_assets/replay.js'), 'utf8');
  await context.setOffline(true);
  await page.setContent(`<div id="root"></div><script type="application/json" id="replay-data">${JSON.stringify(data)}</script><script>${bundle}</script>`);
  await expect(page.getByTestId('buffer')).toContainText('—');
  await expect(page.getByTestId('buffer-layers').locator('rect')).toHaveCount(1);
  await expect(page.getByTestId('buffer-layers').locator('rect')).toHaveAttribute('fill', 'url(#missing)');
  const cell = page.getByTestId('ground-cells').locator('[data-surface="left"][data-chain="1"][data-cell="2"]');
  await expect(cell).toHaveAttribute('data-temperature-k', 'missing');
  await expect(cell).toHaveAttribute('fill', 'url(#missing)');
  await page.getByRole('slider', {name:'Zeitleiste', exact:true}).focus();
  await page.getByRole('slider', {name:'Zeitleiste', exact:true}).press('End');
  expect(errors).toEqual([]);
});

for (const name of ['A', 'B']) {
  test(`offline Plotly ${name} uses local assets and portable display units`, async ({page, context}) => {
    test.skip(!root, 'Generate the CLI matrix first.');
    const directory = resolve(root!, name, 'plots-html');
    const errors: string[] = [], network: string[] = [];
    page.on('pageerror', e => errors.push(e.message));
    page.on('console', m => { if (m.type() === 'error') errors.push(m.text()); });
    page.on('request', r => { if (/^https?:/.test(r.url())) network.push(r.url()); });
    await context.setOffline(true);
    for (const component of ['ptes', 'buffer']) {
      await page.goto(pathToFileURL(resolve(directory, `${component}.html`)).href);
      const graph = page.locator('.js-plotly-plot');
      await expect(graph).toBeVisible();
      await expect(graph.locator('.main-svg').first()).toBeVisible();
      await expect(graph).toContainText('°C');
      await expect(graph).toContainText('MWh');
      const traces = await graph.evaluate(e => (e as HTMLElement & {_fullData: {name: string; x: number[]; y: number[]}[]})._fullData.map(t => ({name:t.name, count:t.x.length})));
      expect(traces.length).toBeGreaterThan(0);
      expect(traces.every(t => t.count > 0 && t.count <= 5)).toBe(true);
    }
    await page.screenshot({path:resolve(directory, 'browser-buffer.png'), fullPage:true});
    expect(errors).toEqual([]); expect(network).toEqual([]);
  });
}

import { layout } from '../src/tempelhof-layout';
import { test, expect } from '@playwright/test';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

test('pellet-only buffer shows the boiler charging path offline', async ({page, context}) => {
  const run = process.env.C4F_REPLAY;
  test.skip(!run, 'Set C4F_REPLAY to an exported C4f replay.html.');
  const errors: string[] = [], network: string[] = [];
  page.on('pageerror', e => errors.push(e.message));
  page.on('request', r => { if (/^https?:/.test(r.url())) network.push(r.url()); });
  await context.setOffline(true);
  await page.goto(pathToFileURL(resolve(run!)).href);
  await expect(page.getByRole('img')).toBeVisible();
  await expect(page.getByLabel('Solarwärme lädt Bestandspuffer', {exact:true})).toHaveCount(0);
  const timeline = page.getByRole('slider', {name:'Zeitleiste', exact:true});
  await timeline.evaluate(e => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(e, '900');
    e.dispatchEvent(new Event('input', {bubbles:true}));
  });
  const flow = page.getByLabel('Pelletkessel laden Bestandspuffer', {exact:true});
  await expect(flow.locator('title')).toHaveText('Pelletkessel laden Bestandspuffer: 45,0 kW');
  await expect(flow.locator('polyline')).toHaveAttribute('points', layout.pipes.pelletBuffer.map(p => p.join(',')).join(' '));
  expect(errors).toEqual([]);
  expect(network).toEqual([]);
});

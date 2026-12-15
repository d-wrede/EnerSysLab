import { test, expect } from '@playwright/test';
import { readFileSync, mkdirSync } from 'node:fs';
import { resolve } from 'node:path';

test('synthetic seasons, storage profiles, missing data and reversible flow', async ({page}) => {
  const bundle=readFileSync(resolve('../src/enersyslab/viewer_assets/replay.js'),'utf8');
  const css=readFileSync(resolve('src/style.css'),'utf8');
  const output=resolve('../artifacts/animation'); mkdirSync(output,{recursive:true});
  const errors:string[]=[]; page.on('pageerror', e=>errors.push(e.message));
  for(const [name,count,power,up] of [['winter-night',1,180000,-.5],['summer-charge',12,600000,.8],['discharge',4,-150000,.2],['inactive-missing',3,0,-.3]] as const) {
    const channel=(v:number|null,unit='W',kind='interval_mean')=>({unit,kind,values:[v,v]});
    const layers=Array.from({length:count},(_,i)=>`layer_${i}_temperature_k`);
    const thermal:Record<string,unknown>={};
    for(const c of ['solar_energy_j','boiler_energy_j','delivered_energy_j','unmet_energy_j','stored_energy_j']) {thermal[c]=channel(c==='stored_energy_j'?1e12:0,'J','cumulative');thermal[c+':mean']=channel(power);}
    for(const [i,c] of layers.entries()) thermal[c]=channel(name==='inactive-missing'?null:353.15-i*40/Math.max(1,count-1),'K','continuous');
    const metrics:Record<string,unknown>={};
    for(const c of ['solar','boiler','delivered','unmet','ptes_charge','ptes_discharge','buffer_charge','buffer_discharge','direct_solar']) {metrics[c+'_energy_j:mean']=channel(c==='unmet'?0:power);metrics[c+'_energy_j']=channel(0,'J','cumulative');}
    if(name !== 'inactive-missing') metrics.solar_coverage_fraction=channel(.375,'1','continuous');
    const data={replay_version:'1.0',title:'Synthetic animation acceptance',time_s:[0,3600],roles:{storage:'ptes',buffer:'buffer',solar:'solar',boiler:'boiler',load:'houses'},routing:'direct_buffer_ptes',buffer:{charge_source:'pellet',volume_m3:15},graph:{components:Object.fromEntries(['ptes','buffer','solar','boiler','houses'].map(id=>[id,{parameters:id==='boiler'?{nominal_heat_power_w:500000}:{},model:'synthetic',kind:'synthetic'}])),connections:[]},traces:{ptes:{layers,channels:thermal},buffer:{layers,channels:thermal}},metrics,weather:{ghi_w_per_m2:[up>0?800:0,up>0?800:0]},sun:{east:[0,0],up:[up,up],clear_ghi_w_per_m2:[1000,1000]},warnings:[],assumptions:['Synthetic; not physical validation']};
    await page.setContent(`<html><style>${css}</style><div id="root"></div><script type="application/json" id="replay-data">${JSON.stringify(data)}</script><script>${bundle}</script></html>`);
    await expect(page.getByTestId('buffer-layers').locator('[data-channel]')).toHaveCount(count);
    await expect(page.getByRole('img')).not.toContainText('NaN');
    await expect(page.getByRole('img')).toContainText(name === 'inactive-missing' ? 'Solardeckung — %' : 'Solardeckung 37,5 %');
    await expect(page.getByLabel('Solarwärme lädt Bestandspuffer',{exact:true})).toHaveCount(0);
    const pipe=page.getByLabel('Solarwärme lädt PTES',{exact:true});
    expect(await pipe.locator('circle').count()>0).toBe(power!==0);
    await page.screenshot({path:resolve(output,`${name}.png`),fullPage:true});
  }
  expect(errors).toEqual([]);
});

test('saved reference winter and summer screenshots', async ({page}) => {
  const file=process.env.ANIMATION_REFERENCE_HTML;
  test.skip(!file,'Set ANIMATION_REFERENCE_HTML to a saved reference replay.');
  const {pathToFileURL}=await import('node:url');
  await page.goto(pathToFileURL(file!).href);
  await expect(page.getByRole('img')).toBeVisible();
  for(const [name,date] of [['reference-winter','2015-01-15T06:00'],['reference-summer','2015-07-15T12:00']]) {
    await page.getByLabel('Simulationszeit',{exact:true}).fill(date);
    await expect(page.getByRole('img')).not.toContainText('NaN');
    await page.screenshot({path:resolve(`../artifacts/animation/${name}.png`),fullPage:true});
  }
});

import {test,expect} from '@playwright/test';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

test('native thermal values, seeking, selections and missing data',async({page},testInfo)=>{
  const file=process.env.THERMAL_DIAGNOSTIC_HTML;
  test.skip(!file,'Set THERMAL_DIAGNOSTIC_HTML to a generated diagnostic replay.');
  const errors:string[]=[];
  page.on('pageerror',error=>errors.push(error.message));
  await page.goto(pathToFileURL(resolve(file!)).href);
  const metrics=page.getByTestId('thermal-metrics');
  await expect(metrics.locator('[data-component="ptes"]')).toBeVisible();
  await expect(metrics.locator('[data-component="ptes"] [data-metric="exergy_energy_j"]')).toContainText('MWh');
  await expect(metrics.locator('[data-component="buffer"] [data-metric="direct_energy_j"]')).toContainText('kWh');
  await expect(metrics.locator('[data-metric="solar_operating_state"]')).toContainText(/Einstrahlung|Wärmebereitstellung|Temperaturziel|nicht verfügbar/);
  await expect(metrics).not.toContainText('NaN');
  await page.screenshot({path:testInfo.outputPath('thermal-default.png'),fullPage:true});
  await page.getByText('Kennwertanzeigen',{exact:true}).click();
  const all=page.getByLabel('Kennwerte anzeigen',{exact:true});
  await all.uncheck();
  await expect(metrics.locator('[data-component]')).toHaveCount(0);
  await all.check();
  const ptes=page.locator('fieldset').filter({has:page.locator('legend',{hasText:'PTES'})});
  await ptes.getByRole('button').click();
  await expect(metrics.locator('[data-component="ptes"]')).toHaveCount(0);
  await ptes.getByRole('button').click();
  const direct=ptes.getByLabel('Direkt*',{exact:true});
  await direct.uncheck();
  await expect(metrics.locator('[data-component="ptes"] [data-metric="direct_energy_j"]')).toHaveCount(0);
  await direct.check();
  await ptes.getByLabel('SOC-Balken',{exact:true}).check();
  await expect(metrics.getByRole('meter',{name:'ptes SOC'})).toBeVisible();
  await page.getByLabel('Simulationszeit',{exact:true}).fill('2015-01-01T12:00');
  await expect(page.getByRole('img')).toHaveAttribute('data-time','43200');
  await expect(metrics).not.toContainText('NaN');
  expect(errors).toEqual([]);
});


test('annual replay keeps summer and autumn diagnostics aligned',async({page},testInfo)=>{
  const file=process.env.THERMAL_ANNUAL_HTML;
  test.skip(!file,'Set THERMAL_ANNUAL_HTML to a generated full-year replay.');
  const errors:string[]=[];
  page.on('pageerror',error=>errors.push(error.message));
  await page.goto(pathToFileURL(resolve(file!)).href);
  await page.getByText('Kennwertanzeigen',{exact:true}).click();
  const ptes=page.locator('fieldset').filter({has:page.locator('legend',{hasText:'PTES'})});
  await ptes.getByLabel('Restkapazität*',{exact:true}).check();
  await ptes.getByLabel('SOC-Balken',{exact:true}).check();
  await page.getByText('Kennwertanzeigen',{exact:true}).click();
  for(const [name,date] of [['summer','2015-08-15T12:00'],['autumn','2015-10-15T12:00']]) {
    await page.getByLabel('Simulationszeit',{exact:true}).fill(date);
    await expect(page.getByTestId('thermal-metrics')).not.toContainText('NaN');
    await expect(page.getByRole('meter',{name:'ptes SOC'})).toBeVisible();
    await page.screenshot({path:testInfo.outputPath(`thermal-${name}.png`),fullPage:true});
  }
  expect(errors).toEqual([]);
});

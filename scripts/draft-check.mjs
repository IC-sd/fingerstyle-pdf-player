import assert from 'node:assert/strict';

/** Complete timing plays directly; estimated timing requires explicit consent. */
export async function expectDraftConsent(page, { estimated } = {}) {
  await page.waitForFunction(() => document.querySelector('.play-button')?.disabled === false, null, { timeout: 45000 });
  await page.getByRole('button', { name: '播放', exact: true }).click();
  const dialog = page.getByRole('dialog', { name: '节奏待核对', exact: true });
  await page.waitForFunction(() => document.querySelector('[aria-label="节奏待核对"]') || document.querySelector('[aria-label="暂停"]'));
  const prompted = await dialog.count() > 0;
  if (estimated !== undefined) assert.equal(prompted, estimated);
  if (!prompted) {
    assert.equal(await page.getByRole('button', { name: '暂停', exact: true }).count(), 1);
    await page.getByRole('button', { name: '停止', exact: true }).click();
    return;
  }
  assert.match(await dialog.innerText(), /待核对/);
  assert.equal(await page.getByRole('button', { name: '暂停', exact: true }).count(), 0);
  assert.equal(await dialog.getByLabel('估计节奏提示', { exact: true }).count(), 1);
  await dialog.getByRole('button', { name: '返回校正', exact: true }).click();
}

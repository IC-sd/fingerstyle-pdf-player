// Legacy functional checks exercise editing with the panels expanded. Use the
// actual toolbar buttons; the separate compact-layout check tests the defaults.
export async function expandDesktopControls(page) {
  const collapsed = page.locator('.app-shell.has-score:not(:has(.modal-backdrop:visible)) :is(.library-toggle,.viewer-tools button)[aria-pressed="false"]').first();
  await page.addLocatorHandler(collapsed, async () => {
    for (const name of ['乐谱库', '练习设置', '校正工具']) {
      const toggle = page.getByRole('button', { name, exact: true });
      if (await toggle.count() && await toggle.getAttribute('aria-pressed') === 'false') await toggle.click();
    }
  }, { noWaitAfter: true });
}

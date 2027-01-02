const { chromium } = require('playwright');

(async () => {
  const base = process.env.BITTENMAPS_TEST_URL || 'https://bittenmaps-redesign-test.belgasmiramzi.workers.dev';
  const browser = await chromium.launch({ headless: true });
  const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.goto(base, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.waitForFunction(() => Number(document.querySelector('#stat-subnets')?.textContent.replace(/\D/g, '')) > 0, { timeout: 30000 });
  await page.waitForFunction(() => document.body.classList.contains('home-view') && document.querySelectorAll('#home-planets .home-planet').length > 0, { timeout: 30000 });
  const solarHome = await page.evaluate(() => ({
    visible: getComputedStyle(document.querySelector('#home-panel')).display !== 'none',
    planets: document.querySelectorAll('#home-planets .home-planet').length,
    hasPrice: [...document.querySelectorAll('#home-planets .home-planet')].some(el => /Prix Alpha|τ\/α/.test(el.title)),
    hasEmission: [...document.querySelectorAll('#home-planets .home-planet')].some(el => /Émission/.test(el.title))
  }));
  if (!solarHome.visible || solarHome.planets < 100 || !solarHome.hasPrice || !solarHome.hasEmission) throw new Error('Solar home did not render the TaoSwap subnet universe with live prices and emissions: '+JSON.stringify(solarHome));
  await page.locator('#tab-gated-flow').click();
  await page.locator('#gated-panel h2').getByText(/Projection multi-périodes/).waitFor({ timeout: 10000 });
  await page.waitForFunction(() => document.querySelectorAll('#gated-rows .gated-chart-row').length > 0, { timeout: 30000 });
  await page.locator('#gated-rows .gated-chart-row').first().click();
  await page.locator('[data-gated-trend="up"]').click();
  if (await page.locator('[data-gated-trend="up"]').getAttribute('aria-pressed') !== 'true') throw new Error('Gated Flow rising filter did not activate');
  await page.locator('[data-gated-trend="down"]').click();
  if (await page.locator('[data-gated-trend="down"]').getAttribute('aria-pressed') !== 'true') throw new Error('Gated Flow falling filter did not activate');
  await page.locator('[data-gated-trend="all"]').click();
  await page.waitForFunction(() => document.querySelectorAll('#gated-selected .gated-forecast-card').length === 3 && document.querySelectorAll('#gated-selected .gated-forecast-card .gated-scenario').length === 9, { timeout: 30000 });
  const gatedProjection = await page.evaluate(() => ({
    title: document.querySelector('#gated-panel h2')?.textContent,
    forecastPeriods: [...document.querySelectorAll('#gated-selected .gated-forecast-period')].map(el => el.textContent.trim()),
    forecastCards: document.querySelectorAll('#gated-selected .gated-forecast-card').length,
    scenarios: document.querySelectorAll('#gated-selected .gated-forecast-card .gated-scenario').length,
    historyLabel: [...document.querySelectorAll('#gated-selected .gated-forecast-card')].map(el => el.textContent.match(/Historique utilisé : ([^)]*)/)?.[1] || null),
    visibleLegacyControls: [...document.querySelectorAll('.gated-control,.gated-toggle,#gated-reset')].filter(el => getComputedStyle(el).display !== 'none').length,
    poolReserve: [...document.querySelectorAll('#gated-selected .gated-projection-card')].find(el => el.querySelector('small')?.textContent.includes('Réserve TAO du pool'))?.querySelector('strong')?.textContent.trim() || null,
    hasAlphaReserve: document.querySelector('#gated-selected')?.textContent.includes('Réserve Alpha du pool'),
    hasDepth: document.querySelector('#gated-selected')?.textContent.includes('Profondeur achat +2 %'),
    preciseCurrentPrice: /Prix Alpha actuel\s*[\d\s]+,[0-9]{6,8}/.test(document.querySelector('#gated-selected')?.textContent || ''),
    deltaNegative: /Écart vs sans Gate\s*-[\d,]+ points/.test(document.querySelector('#gated-selected')?.textContent || ''),
    scenarioChanges: [...document.querySelectorAll('#gated-selected .gated-forecast-card .gated-scenario > strong:last-child')].map(el => el.textContent.trim())
  }));
  if (!/Projection multi-périodes/.test(gatedProjection.title || '') || gatedProjection.forecastPeriods.join(',') !== '24 heures,3 jours,7 jours' || gatedProjection.forecastCards !== 3 || gatedProjection.scenarios !== 9 || !gatedProjection.historyLabel.every(Boolean) || gatedProjection.visibleLegacyControls !== 0 || !gatedProjection.poolReserve || !gatedProjection.hasAlphaReserve || !gatedProjection.hasDepth || !gatedProjection.preciseCurrentPrice) {
    throw new Error('Gated Flow historical forecast did not render three horizons and nine scenarios or legacy controls remain visible: '+JSON.stringify(gatedProjection));
  }
  await page.locator('#tab-gamma').click();
  await page.locator('#gamma-panel h2').getByText(/Flux Gamma entre subnets/).waitFor({ timeout: 10000 });
  const gammaCleanup = await page.evaluate(() => ({ coverage: document.querySelector('#gamma-coverage'), method: document.querySelector('.gamma-method'), subtitle: document.querySelector('#gamma-panel .gamma-head p')?.textContent || '' }));
  if (gammaCleanup.coverage || gammaCleanup.method || /Source\s*:\s*TaoSwap/i.test(gammaCleanup.subtitle)) throw new Error('Gamma source and coverage notices should be absent: '+JSON.stringify({ coverage: !!gammaCleanup.coverage, method: !!gammaCleanup.method, subtitle: gammaCleanup.subtitle }));
  await page.locator('[data-gamma-period="30d"]').click();
  if (await page.locator('[data-gamma-period="30d"]').getAttribute('aria-pressed') !== 'true') throw new Error('Gamma 30-day filter did not activate');
  await page.locator('[data-gamma-kind="emission"]').click();
  if (await page.locator('[data-gamma-kind="emission"]').getAttribute('aria-pressed') !== 'true') throw new Error('Gamma emission filter did not activate');
  await page.locator('[data-gamma-kind="all"]').click();
  await page.locator('#tab-detail').click();
  const checked = [];
  for (const netuid of [1, 17, 64, 75]) {
    const startedAt = Date.now();
    await page.locator('#subnet').selectOption(String(netuid));
    await page.waitForFunction(() => Number(window.__bittenMapsDebug?.()?.nodes?.length || 0) > 0, { timeout: 30000 });
    const firstMapMs = Date.now() - startedAt;
    await page.waitForFunction(() => document.querySelector('#info')?.textContent.includes('détenteurs recensés'), { timeout: 30000 });
    await page.waitForFunction(() => /Transferts chargés depuis|Relations non affichées/.test(document.querySelector('#info')?.textContent || ''), { timeout: 30000 });
    if (netuid === 17) {
      const conviction = await page.evaluate(async () => fetch('/api/conviction-v2/17?live-check='+Date.now(), { cache: 'no-store' }).then(r => r.json()));
      if (conviction.source !== 'taoswap' || conviction.snapshot_complete !== true) {
        throw new Error('Subnet 17 Conviction must be served from a complete TaoSwap snapshot: '+JSON.stringify({ source: conviction.source, complete: conviction.snapshot_complete, reason: conviction.reason }));
      }
      const lockEntries = Object.values(conviction.locks_by_coldkey || {});
      if (!lockEntries.length || !lockEntries.some(lock => Number(lock.perpetual_alpha) > 0) || !lockEntries.some(lock => Number(lock.decaying_alpha) > 0)) {
        throw new Error('TaoSwap snapshot must expose individual perpetual and decaying lock addresses on subnet 17');
      }
      if (!conviction.locks_by_hotkey || typeof conviction.locks_by_hotkey !== 'object') {
        throw new Error('Conviction API must expose snake_case locks_by_hotkey for the frontend');
      }
      const hotkeyEntries = Object.values(conviction.locks_by_hotkey);
      if (!hotkeyEntries.length || !hotkeyEntries.some(lock => Number(lock.locked_alpha) > 0)) {
        throw new Error('Conviction API must map coldkey lock records to holder hotkeys');
      }
      const visibleLocks = await page.evaluate(() => (window.__bittenMapsDebug?.()?.nodes || []).filter(node => node.hasLock && node.lockStatus !== 'unavailable').length);
      if (visibleLocks < 1) throw new Error('Subnet 17 map did not apply TaoSwap lock data to any visible bubble');
    }
    const fullLoadMs = Date.now() - startedAt;
    const result = await page.evaluate(async id => {
      const [transfers, debug] = await Promise.all([
        fetch('/data/transfers/'+id+'.json?live-check='+Date.now(), { cache: 'no-store' }).then(r => r.json()),
        Promise.resolve(window.__bittenMapsDebug?.())
      ]);
      const validEdges = (transfers.edges || []).filter(e => Array.isArray(e.assets) && e.assets.some(a => a === 'alpha' || a === 'tao') && e.from && e.to && e.from !== e.to);
      const alphaCount = validEdges.filter(e => e.assets.includes('alpha')).length;
      const taoCount = validEdges.filter(e => e.assets.includes('tao')).length;
      const mixedCount = validEdges.filter(e => e.assets.includes('alpha') && e.assets.includes('tao')).length;
      return { debug, edgeCount: validEdges.length, alphaCount, taoCount, mixedCount, toggle: document.querySelector('#toggle-tao')?.textContent, info: document.querySelector('#info')?.textContent };
    }, netuid);
    if (!result.debug || result.debug.edges !== result.alphaCount) {
      throw new Error('Subnet '+netuid+' default map should show only '+result.alphaCount+' Alpha-linked relations; got '+result.debug?.edges+' (all='+result.debug?.allEdges+', taoLayer='+result.debug?.showTaoLinks+', toggle='+result.toggle+', info='+result.info+')');
    }
    const shownAlpha = result.debug.relations.filter(e => e.assets.includes('alpha')).length;
    const shownTao = result.debug.relations.filter(e => e.assets.includes('tao')).length;
    const mixedCount = result.mixedCount;
    if (shownAlpha !== result.alphaCount || shownTao !== mixedCount) {
      throw new Error('Subnet '+netuid+' default Alpha layer mismatch: Alpha '+shownAlpha+'/'+result.alphaCount+', mixed TAO '+shownTao+'/'+mixedCount);
    }
    const alphaMaxNodes = 250 + result.alphaCount * 2 + 5;
    if (result.debug.nodes.length > alphaMaxNodes) {
      throw new Error('Subnet '+netuid+' Alpha map has unexpected counterparties: '+result.debug.nodes.length+' nodes (limit '+alphaMaxNodes+')');
    }
    const taoToggle = page.locator('#toggle-tao');
    if (await taoToggle.isVisible()) {
      throw new Error('Subnet '+netuid+' TAO toggle should remain hidden in the current interface');
    }
    checked.push({ subnet: netuid, firstMapMs, fullLoadMs, alphaEdges: result.alphaCount, taoEdges: result.taoCount,
      alphaNodes: result.debug.nodes.length, toggleHidden: true });
  }
  await page.locator('#subnet').selectOption('1');
  await page.waitForFunction(() => Number(window.__bittenMapsDebug?.()?.nodes?.length || 0) > 0, { timeout: 30000 });
  await page.locator('#toggle-panel').click();
  await page.locator('#side-title').getByText('Classement général des holders').waitFor({ timeout: 15000 });
  await page.locator('#list-count').getByText(/holders/).waitFor({ timeout: 30000 });
  await page.locator('#holder-limit').selectOption('500');
  await page.waitForFunction(() => document.querySelectorAll('#holder-list .holder-row').length > 0);
  const generalRanking = await page.evaluate(() => ({ count: document.querySelectorAll('#holder-list .holder-row').length, label: document.querySelector('#list-count')?.textContent, title: document.querySelector('#side-title')?.textContent }));
  if (generalRanking.title !== 'Classement général des holders' || generalRanking.count > 500 || !/affichés/.test(generalRanking.label || '')) throw new Error('Global holder ranking did not respect its selected display limit: '+JSON.stringify(generalRanking));
  const firstHolder = page.locator('#holder-list .holder-row').first();
  await firstHolder.waitFor({ state: 'visible', timeout: 15000 });
  await firstHolder.click();
  await page.locator('#selection .selected-address').waitFor({ timeout: 30000 });
  const map = await page.locator('#map').evaluate(c => ({ width: c.width, height: c.height, cssHeight: c.getBoundingClientRect().height }));
  if (map.width < 300 || map.height < 500 || map.cssHeight < 500) throw new Error('Live map canvas dimensions invalid: ' + JSON.stringify(map));
  if (errors.length) throw new Error('Live browser JavaScript errors: ' + errors.join(' | '));
  const mobile = await browser.newPage({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true });
  mobile.on('pageerror', error => errors.push('mobile: '+error.message));
  await mobile.goto(base, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await mobile.waitForFunction(() => Number(document.querySelector('#stat-subnets')?.textContent.replace(/\\D/g, '')) > 0, { timeout: 30000 });
  await mobile.locator('#tab-detail').click();
  await mobile.locator('#subnet').selectOption('75');
  await mobile.waitForFunction(() => Number(window.__bittenMapsDebug?.()?.nodes?.length || 0) > 0, { timeout: 30000 });
  await mobile.locator('#toggle-panel').click();
  await mobile.locator('#side.open').waitFor({ state: 'visible', timeout: 10000 });
  const mobileLayout = await mobile.evaluate(() => {
    const panel = document.querySelector('#side').getBoundingClientRect();
    const selection = document.querySelector('#selection').getBoundingClientRect();
    const tools = document.querySelector('.list-tools').getBoundingClientRect();
    const list = document.querySelector('#holder-list').getBoundingClientRect();
    const map = document.querySelector('#map').getBoundingClientRect();
    return { panelHeight: panel.height, panelBottom: panel.bottom, viewportHeight: innerHeight, mapWidth: map.width, mapHeight: map.height, mapBottom: map.bottom, selectionBottom: selection.bottom, toolsTop: tools.top, toolsBottom: tools.bottom, listTop: list.top, position: getComputedStyle(document.querySelector('#side')).position };
  });
  const expectedMobileMapHeight = Math.max(390, mobileLayout.viewportHeight - (mobileLayout.mapWidth <= 380 ? 205 : 190));
  if (Math.abs(mobileLayout.mapHeight - expectedMobileMapHeight) > 3) throw new Error('Mobile map should respect the available viewport height: '+JSON.stringify({ actual: mobileLayout.mapHeight, expected: expectedMobileMapHeight }));
  if (mobileLayout.panelHeight > 0.72 * mobileLayout.viewportHeight || mobileLayout.panelBottom > mobileLayout.viewportHeight + 2 || mobileLayout.mapHeight < 420 || mobileLayout.selectionBottom > mobileLayout.toolsTop + 2 || mobileLayout.toolsBottom > mobileLayout.listTop + 2) {
    throw new Error('Mobile detail panel layout invalid: '+JSON.stringify(mobileLayout));
  }
  if (errors.length) throw new Error('Live browser JavaScript errors: ' + errors.join(' | '));
  console.log('Live TEST Worker browser test passed:', JSON.stringify({ checked, map, mobileLayout }));
  await mobile.close();
  await browser.close();
})().catch(error => { console.error(error); process.exit(1); });

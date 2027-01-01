const { chromium } = require('playwright');

(async () => {
  const base = process.env.BITTENMAPS_TEST_URL || 'https://bittenmaps-redesign-test.belgasmiramzi.workers.dev';
  const browser = await chromium.launch({ headless: true });
  const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
  const errors = [];
  await page.addInitScript(() => {
    window.__bmPerf = { frames: [], longTasks: [] };
    let previous = 0;
    const sample = now => {
      if (previous) window.__bmPerf.frames.push(now - previous);
      previous = now;
      requestAnimationFrame(sample);
    };
    requestAnimationFrame(sample);
    if ('PerformanceObserver' in window) {
      try {
        new PerformanceObserver(list => window.__bmPerf.longTasks.push(...list.getEntries().map(entry => entry.duration)))
          .observe({ type: 'longtask', buffered: true });
      } catch {}
    }
  });
  page.on('pageerror', error => errors.push(error.message));
  const measureMapPerformance = async (target, label) => {
    await target.evaluate(() => { window.__bmPerf.frames = []; window.__bmPerf.longTasks = []; });
    await target.waitForTimeout(1400);
    return target.evaluate(name => {
      const frames = window.__bmPerf.frames || [];
      const sorted = [...frames].sort((a, b) => a - b);
      const percentile = p => sorted.length ? sorted[Math.min(sorted.length - 1, Math.floor((sorted.length - 1) * p))] : null;
      const debug = window.__bittenMapsDebug?.();
      const durations = performance.getEntriesByType('resource')
        .filter(entry => /\/data\/.*\.json$/.test(entry.name))
        .map(entry => ({ name: new URL(entry.name).pathname, durationMs: Math.round(entry.duration), transferBytes: entry.transferSize || 0 }));
      return {
        label: name,
        nodes: debug?.nodes?.length || 0,
        edges: debug?.edges || 0,
        frames: frames.length,
        fps: frames.length ? Math.round(1000 / (frames.reduce((sum, value) => sum + value, 0) / frames.length)) : 0,
        frameP95Ms: percentile(.95) === null ? null : Math.round(percentile(.95) * 10) / 10,
        frameMaxMs: sorted.length ? Math.round(sorted[sorted.length - 1] * 10) / 10 : null,
        longTasks: (window.__bmPerf.longTasks || []).length,
        longTaskMaxMs: window.__bmPerf.longTasks?.length ? Math.round(Math.max(...window.__bmPerf.longTasks) * 10) / 10 : 0,
        dataRequests: durations
      };
    }, label);
  };
  await page.goto(base, { waitUntil: 'networkidle', timeout: 60000 });
  await page.waitForFunction(() => Number(document.querySelector('#stat-subnets')?.textContent.replace(/\D/g, '')) > 0, { timeout: 30000 });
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
    const performance = await measureMapPerformance(page, 'desktop subnet '+netuid);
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
      alphaNodes: result.debug.nodes.length, toggleHidden: true, performance });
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
  await mobile.addInitScript(() => {
    window.__bmPerf = { frames: [], longTasks: [] };
    let previous = 0;
    const sample = now => {
      if (previous) window.__bmPerf.frames.push(now - previous);
      previous = now;
      requestAnimationFrame(sample);
    };
    requestAnimationFrame(sample);
    if ('PerformanceObserver' in window) {
      try {
        new PerformanceObserver(list => window.__bmPerf.longTasks.push(...list.getEntries().map(entry => entry.duration)))
          .observe({ type: 'longtask', buffered: true });
      } catch {}
    }
  });
  await mobile.goto(base, { waitUntil: 'networkidle', timeout: 60000 });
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
  const mobilePerformance = await measureMapPerformance(mobile, 'mobile subnet 75');
  if (errors.length) throw new Error('Live browser JavaScript errors: ' + errors.join(' | '));
  console.log('Live TEST Worker browser test passed:', JSON.stringify({ checked, map, mobileLayout, mobilePerformance }));
  await mobile.close();
  await browser.close();
})().catch(error => { console.error(error); process.exit(1); });

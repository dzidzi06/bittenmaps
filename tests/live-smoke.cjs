const { chromium } = require('playwright');

(async () => {
  const base = process.env.BITTENMAPS_TEST_URL || 'https://bittenmaps-redesign-test.belgasmiramzi.workers.dev';
  const browser = await chromium.launch({ headless: true });
  const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.goto(base, { waitUntil: 'networkidle', timeout: 60000 });
  await page.waitForFunction(() => Number(document.querySelector('#stat-subnets')?.textContent.replace(/\D/g, '')) > 0, { timeout: 30000 });
  await page.locator('#tab-detail').click();
  const checked = [];
  for (const netuid of [1, 64, 75]) {
    await page.locator('#subnet').selectOption(String(netuid));
    await page.waitForFunction(() => document.querySelector('#info')?.textContent.includes('détenteurs recensés'), { timeout: 30000 });
    await page.waitForFunction(() => /Transferts chargés depuis|Relations non affichées/.test(document.querySelector('#info')?.textContent || ''), { timeout: 30000 });
    await page.locator('.holder-row').first().waitFor({ timeout: 30000 });
    const result = await page.evaluate(async id => {
      const [transfers, debug] = await Promise.all([
        fetch('/data/transfers/'+id+'.json?live-check='+Date.now(), { cache: 'no-store' }).then(r => r.json()),
        Promise.resolve(window.__bittenMapsDebug?.())
      ]);
      const validEdges = (transfers.edges || []).filter(e => Array.isArray(e.assets) && e.assets.some(a => a === 'alpha' || a === 'tao') && e.from && e.to && e.from !== e.to);
      const alphaCount = validEdges.filter(e => e.assets.includes('alpha')).length;
      const taoCount = validEdges.filter(e => e.assets.includes('tao')).length;
      const mixedCount = result.mixedCount;
      return { debug, edgeCount: validEdges.length, alphaCount, taoCount, mixedCount, toggle: document.querySelector('#toggle-tao')?.textContent, info: document.querySelector('#info')?.textContent };
    }, netuid);
    if (!result.debug || result.debug.edges !== result.alphaCount) {
      throw new Error('Subnet '+netuid+' default map should show only '+result.alphaCount+' Alpha-linked relations; got '+result.debug?.edges+' (all='+result.debug?.allEdges+', taoLayer='+result.debug?.showTaoLinks+', toggle='+result.toggle+', info='+result.info+')');
    }
    const shownAlpha = result.debug.relations.filter(e => e.assets.includes('alpha')).length;
    const shownTao = result.debug.relations.filter(e => e.assets.includes('tao')).length;
    const mixedCount = validEdges.filter(e => e.assets.includes('alpha') && e.assets.includes('tao')).length;
    if (shownAlpha !== result.alphaCount || shownTao !== mixedCount) {
      throw new Error('Subnet '+netuid+' default Alpha layer mismatch: Alpha '+shownAlpha+'/'+result.alphaCount+', mixed TAO '+shownTao+'/'+mixedCount);
    }
    const alphaMaxNodes = 250 + result.alphaCount * 2 + 5;
    if (result.debug.nodes.length > alphaMaxNodes) {
      throw new Error('Subnet '+netuid+' Alpha map has unexpected counterparties: '+result.debug.nodes.length+' nodes (limit '+alphaMaxNodes+')');
    }
    await page.locator('#toggle-tao').click();
    await page.waitForFunction(expected => window.__bittenMapsDebug?.().edges === expected,
      result.edgeCount, { timeout: 15000 });
    const expanded = await page.evaluate(() => window.__bittenMapsDebug?.());
    const expandedTao = expanded.relations.filter(e => e.assets.includes('tao')).length;
    if (expanded.edges !== result.edgeCount || expandedTao !== result.taoCount) {
      throw new Error('Subnet '+netuid+' TAO layer mismatch: '+expandedTao+'/'+result.taoCount+' TAO relations');
    }
    const maxNodes = 250 + result.edgeCount * 2 + 5;
    if (expanded.nodes.length > maxNodes) {
      throw new Error('Subnet '+netuid+' expanded map has unexpected counterparties: '+expanded.nodes.length+' nodes (limit '+maxNodes+')');
    }
    checked.push({ subnet: netuid, alphaEdges: result.alphaCount, taoEdges: result.taoCount,
      alphaNodes: result.debug.nodes.length, expandedNodes: expanded.nodes.length });
  }
  await page.locator('#subnet').selectOption('1');
  await page.locator('.holder-row').first().click();
  await page.getByText('Détenteur actuel').waitFor({ timeout: 10000 });
  const map = await page.locator('#map').evaluate(c => ({ width: c.width, height: c.height, cssHeight: c.getBoundingClientRect().height }));
  if (map.width < 300 || map.height < 500 || map.cssHeight < 500) throw new Error('Live map canvas dimensions invalid: ' + JSON.stringify(map));
  if (errors.length) throw new Error('Live browser JavaScript errors: ' + errors.join(' | '));
  console.log('Live TEST Worker browser test passed:', JSON.stringify({ checked, map }));
  await browser.close();
})().catch(error => { console.error(error); process.exit(1); });

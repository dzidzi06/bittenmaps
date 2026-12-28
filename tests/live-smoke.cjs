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
      return { debug, edgeCount: validEdges.length, alphaCount, taoCount };
    }, netuid);
    if (!result.debug || result.debug.edges !== result.edgeCount) {
      throw new Error('Subnet '+netuid+' displays '+result.debug?.edges+' links, expected '+result.edgeCount+' Alpha + TAO links');
    }
    const shownAlpha = result.debug.relations.filter(e => e.assets.includes('alpha')).length;
    const shownTao = result.debug.relations.filter(e => e.assets.includes('tao')).length;
    if (shownAlpha !== result.alphaCount || shownTao !== result.taoCount) {
      throw new Error('Subnet '+netuid+' relation assets mismatch: Alpha '+shownAlpha+'/'+result.alphaCount+', TAO '+shownTao+'/'+result.taoCount);
    }
    const maxNodes = 250 + result.edgeCount * 2 + 5;
    if (result.debug.nodes.length > maxNodes) {
      throw new Error('Subnet '+netuid+' has unexpected transfer counterparties: '+result.debug.nodes.length+' nodes (limit '+maxNodes+')');
    }
    checked.push({ subnet: netuid, alphaEdges: result.alphaCount, taoEdges: result.taoCount, nodes: result.debug.nodes.length });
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

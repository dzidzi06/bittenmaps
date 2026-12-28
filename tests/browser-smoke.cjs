const { chromium } = require('playwright');

(async () => {
  const browser = await chromium.launch({ headless: true });
  const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  page.on('console', message => { if (message.type() === 'error') errors.push(message.text()); });

  const addresses = [
    '5HCFWvRqzSHWRPecN7q8J6c7aKQnrCZTMHstPv39xL1wgDHh',
    '5HMtFEQ9Kw3j4mKyQKX17HutMSB5o1jLWbFMTGgVkzeS8CCx',
    '5DjBQctU2BgNdnKsiUFPvJNnVDUA8rYnvHUj1R9359JHuN4o',
    '5GBYUuPvwLJGGPDB7khQoQ5VTFgvKy5eQJnkiQE9KoWWEbXd',
    '5EBuUXD6eXSSWVaT1NqaUQoAACUkAmEogzAfPQvDXTEQZ8Ff'
  ];
  const index = { version: 5, block: 12345, updated: '2026-12-28T10:00:00Z', subnets: [
    { netuid: 1, name: 'Test subnet', count: 5, total_stake: 100, top_holder_share: 40, quality: 'verified' }
  ] };
  const holders = addresses.map((address, i) => ({ address, stake: 40 - i * 5, share: 40 - i * 5 }));
  const transfers = {
    version: 3, netuid: 1, complete: true, source: 'taoswap',
    coverage: {
      tao: { complete: true, scope: 'cumulative_since_observed_start', from_block: 100, to_block: 200 },
      alpha_source_subnet: { complete: true, scope: 'cumulative_since_observed_start', from_block: 100, to_block: 200 }
    },
    edges: [
      { from: addresses[0], to: addresses[1], transfer_count: 3, assets: ['alpha'] },
      { from: addresses[1], to: addresses[2], transfer_count: 2, assets: ['alpha'] }
    ]
  };
  await page.route('**/data/**', async route => {
    const url = new URL(route.request().url());
    if (url.pathname === '/data/index.json') return route.fulfill({ json: index });
    if (url.pathname === '/data/1.json') return route.fulfill({ json: holders });
    if (url.pathname === '/data/transfers/1.json') return route.fulfill({ json: transfers });
    if (url.pathname === '/data/holder-addresses/1.json') return route.fulfill({ status: 404, body: 'not found' });
    return route.fulfill({ status: 404, body: 'not found' });
  });

  await page.goto('http://127.0.0.1:8765/', { waitUntil: 'networkidle' });
  await page.getByText('1 subnets affichés').waitFor();
  await page.locator('#tab-detail').click();
  await page.locator('#subnet').selectOption('1');
  await page.getByText('5 détenteurs recensés').waitFor();
  await page.locator('.holder-row').first().waitFor();
  if (await page.locator('.holder-row').count() !== 5) throw new Error('Expected 5 holder rows');
  await page.locator('.holder-row').first().click();
  await page.getByText('Détenteur actuel').waitFor();
  await page.locator('#holder-filter').fill(addresses[1].slice(0, 8));
  if (await page.locator('.holder-row').count() !== 1) throw new Error('Holder filter did not work');
  const dimensions = await page.locator('#map').evaluate(c => ({ width: c.width, height: c.height, cssHeight: c.getBoundingClientRect().height }));
  if (dimensions.width < 300 || dimensions.height < 500 || dimensions.cssHeight < 500) throw new Error('Canvas sizing is invalid: ' + JSON.stringify(dimensions));
  if (errors.length) throw new Error('Browser errors: ' + errors.join(' | '));
  console.log('Browser smoke test passed:', JSON.stringify({ holders: 5, dimensions }));
  await browser.close();
})().catch(error => { console.error(error); process.exit(1); });

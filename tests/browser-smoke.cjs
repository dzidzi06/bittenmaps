const { chromium } = require('playwright');

(async () => {
  const browser = await chromium.launch({ headless: true });
  const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));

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
  const taoOnlyCounterparty = '5TaoOnlyCounterpartyMustNotAppearInAlphaMap';
  const transfers = {
    version: 3, netuid: 1, complete: true, source: 'taoswap',
    coverage: {
      tao: { complete: true, scope: 'cumulative_since_observed_start', from_block: 100, to_block: 200 },
      alpha_source_subnet: { complete: true, scope: 'cumulative_since_observed_start', from_block: 100, to_block: 200 }
    },
    edges: [
      { from: addresses[0], to: addresses[1], transfer_count: 3, assets: ['alpha'] },
      { from: addresses[1], to: addresses[2], transfer_count: 2, assets: ['alpha'] },
      { from: addresses[3], to: taoOnlyCounterparty, transfer_count: 9, assets: ['tao'] }
    ]
  };
  const now = Date.now();
  const tradeRows = [
    { block: 190, timestamp: new Date(now - 60 * 60 * 1000).toISOString(), extrinsic_id: 1, extrinsic_idx: 1, success: true, side: 'buy', netuid: 1, hotkey: addresses[0], tao_rao: '10000000000', alpha: '50000000000', operation: 'add' },
    { block: 189, timestamp: new Date(now - 2 * 60 * 60 * 1000).toISOString(), extrinsic_id: 2, extrinsic_idx: 2, success: true, side: 'sell', netuid: 1, hotkey: addresses[1], tao_rao: '4000000000', alpha: '15000000000', operation: 'remove' },
    { block: 188, timestamp: new Date(now - 3 * 60 * 60 * 1000).toISOString(), extrinsic_id: 3, extrinsic_idx: 3, success: true, side: 'buy', netuid: 1, hotkey: addresses[2], tao_rao: '2000000000', alpha: '8000000000', operation: 'add' },
    { block: 100, timestamp: new Date(now - 60 * 24 * 60 * 60 * 1000).toISOString(), extrinsic_id: 4, extrinsic_idx: 4, success: true, side: 'buy', netuid: 1, hotkey: addresses[1], tao_rao: '3000000000', alpha: '12000000000', operation: 'add' },
    { block: 187, timestamp: new Date(now - 4 * 60 * 60 * 1000).toISOString(), extrinsic_id: 5, extrinsic_idx: 5, success: true, side: 'buy', netuid: 1, hotkey: addresses[0], tao_rao: '9000000000', alpha: '40000000000', operation: 'transfer' },
    { block: 186, timestamp: new Date(now - 5 * 60 * 60 * 1000).toISOString(), extrinsic_id: 6, extrinsic_idx: 6, success: false, side: 'sell', netuid: 1, hotkey: addresses[1], tao_rao: '7000000000', alpha: '20000000000', operation: 'remove' }
  ];
  // TaoSwap's grouped subnet-price endpoint is requested with a trailing slash.
  // Match that exact URL as well as nested v2/subnets routes so the browser fixture
  // never falls through to the live network during holder-ranking tests.
  const taoSwapSubnetFixture = { results: [{ id: 1, netuid: 1, name: 'Test subnet', price: 0.25, emission_value: 3.2, emission_percent: 0.5, tao_in_pool: 1200, flow_net_tao: 125, flow_credited_tao: 90, flow_rank: 1, flow_price_maturity: 0.95, flow_gate_off_percent: 100, flow_gate_on_percent: 100, emission_is_enabled: true }], flow_context: { flow_gate_enabled: true, flow_gate_rank: 48, flow_gate_temperature: 50, flow_maturity_lambda: 1, flow_maturity_blocks: 216000, flow_decay_blocks: 432000, flow_liquidity_k_tao: 3000 }, dereg_context: { current_block: 12345 } };
  await page.route('https://api.taoswap.org/v2/subnets/', route => route.fulfill({ json: taoSwapSubnetFixture }));
  await page.route('**/v2/subnets/**', route => route.fulfill({ json: taoSwapSubnetFixture }));
  await page.route('https://api.taoswap.org/identities/**', route => route.fulfill({ json: { results: {}, access_map: {} } }));
  await page.route('https://api.taoswap.org/trades/**', route => {
    const url = new URL(route.request().url());
    const hotkey = url.searchParams.get('hotkey');
    return route.fulfill({ json: { results: tradeRows.filter(row => row.hotkey === hotkey), pagination: { has_next: false, truncated: false, next_before: null } } });
  });
  await page.route('**/api/conviction-v2/1', route => route.fulfill({ json: { source: 'taoswap', snapshot_complete: true, updated_at: '2026-12-30T08:00:00Z', locks_by_coldkey: { [addresses[0]]: { locked_alpha: 20, locks: [{ amount_locked: 20, conviction: 1.5, perpetual: true }] } } } }));
  await page.route('**/data/**', async route => {
    const url = new URL(route.request().url());
    if (url.pathname === '/data/index.json') return route.fulfill({ json: index });
    if (url.pathname.startsWith('/data/wallet-index/')) return route.fulfill({ json: url.pathname.endsWith('/5H.json') ? { [addresses[0]]: [{ netuid: 1, stake: 40 }] } : {} });
    if (url.pathname === '/data/transfers/index.json') return route.fulfill({ json: { version: 3, updated: '2026-12-28T15:35:08.695286+00:00' } });
    if (url.pathname === '/data/1.json') return route.fulfill({ json: holders });
    if (url.pathname === '/data/transfers/1.json') return route.fulfill({ json: transfers });
    if (url.pathname === '/data/holder-addresses/1.json') return route.fulfill({ status: 404, body: 'not found' });
    return route.fulfill({ status: 404, body: 'not found' });
  });

  await page.goto('http://127.0.0.1:8765/', { waitUntil: 'networkidle' });
  await page.waitForFunction(() => document.body.classList.contains('home-view') && document.querySelectorAll('#home-planets .home-planet').length === 1);
  const homeState = await page.locator('#home-planets .home-planet').first().evaluate(el => ({ label: el.getAttribute('aria-label'), title: el.title, visible: getComputedStyle(document.querySelector('#home-panel')).display !== 'none' }));
  if (!homeState.visible || !homeState.title.includes('0,25 τ/α') || !homeState.title.includes('3,2 τ')) throw new Error('Solar home must show live TaoSwap subnet price and emission: '+JSON.stringify(homeState));
  await page.locator('#home-planets .home-planet').first().evaluate(el => el.click());
  await page.waitForFunction(() => document.body.classList.contains('detail-view') || document.querySelector('#info')?.textContent.includes('détenteurs recensés'));
  await page.locator('#tab-detail').click();
  await page.locator('#toggle-panel').click();
  await page.locator('#show-subnet-holders').click();
  // Test the subnet view first: this catches missing prices when users do not
  // open the general ranking before navigating to a subnet.
  await page.waitForFunction(() => [...document.querySelector('#subnet').options].some(option => option.value === '1'));
  await page.locator('#subnet').selectOption('1');
  await page.waitForFunction(() => {
    const info = document.querySelector('#info')?.textContent || '';
    return info.includes('5 détenteurs recensés') || info.startsWith('Impossible de charger ce subnet');
  });
  const subnetInfo = await page.locator('#info').innerText();
  if (!subnetInfo.includes('5 détenteurs recensés')) throw new Error('Subnet detail failed to load after selecting SN1: ' + subnetInfo);
  await page.waitForFunction(() => document.querySelectorAll('#holder-list .holder-row').length === 5);
  await page.waitForFunction(() => document.querySelector('#holder-list .holder-row .holder-amount small')?.textContent.includes('10'));
  if (!(await page.locator('#holder-list .holder-row').first().innerText()).includes('10')) throw new Error('Subnet holder list must show estimated TAO value even when opened before the general ranking');
  await page.locator('#show-general-holders').click();
  await page.waitForFunction(() => document.querySelector('#holder-list .holder-row')?.innerText.includes('SN1 40 α'));
  if (!(await page.locator('#holder-list .holder-row').first().innerText()).includes('≈ 10 τ')) throw new Error('General holder ranking must show each subnet position value in TAO');
  await page.locator('#toggle-panel').click();
  await page.waitForFunction(() => !document.querySelector('#side')?.classList.contains('open'));

  await page.waitForTimeout(180);
  const initialMap = await page.evaluate(() => window.__bittenMapsDebug?.());
  if (!initialMap || initialMap.nodes.length !== 5) throw new Error('Alpha-first map should contain the five current holders only');
  if (await page.locator('#map-tooltip').count()) throw new Error('Map hover tooltip must not exist');
  if (await page.locator('[data-hover-preview], .hover-preview').count()) throw new Error('Map hover preview elements must not exist');
  if (initialMap.edges !== 2) throw new Error('Alpha-first map should draw only the two Alpha relations: '+initialMap.edges);
  if (initialMap.nodes.some(n => n.address === taoOnlyCounterparty)) throw new Error('TAO-only counterparty should stay out of the default Alpha map');
  if (initialMap.relations.filter(e => e.assets.includes('alpha')).length !== 2) throw new Error('Alpha relation count is incorrect');
  if (initialMap.relations.filter(e => e.assets.includes('tao')).length !== 0) throw new Error('TAO-only relation should be hidden by default');
  let closestGap = Infinity;
  for (let i=0;i<initialMap.nodes.length;i++) for (let j=i+1;j<initialMap.nodes.length;j++) {
    const a=initialMap.nodes[i],b=initialMap.nodes[j];
    closestGap=Math.min(closestGap,Math.hypot(a.x-b.x,a.y-b.y)-a.r-b.r);
  }
  if (closestGap < -1.5) throw new Error('Initial bubbles overlap: '+closestGap);
  const clusterBefore = await page.evaluate(() => window.__bittenMapsDebug?.());
  const firstCluster = clusterBefore.nodes.find(n => n.id && !n.id.startsWith('solo:'));
  if (!firstCluster) throw new Error('Expected at least one Alpha cluster for drag test');
  const startPoint = await page.evaluate(addr => { const c=document.querySelector('#map'),n=window.__bittenMapsDebug().nodes.find(x=>x.address===addr),r=c.getBoundingClientRect(),t=window.__bittenMapsDebug(); return {x:n.x*t.transform.k+t.transform.x+r.left,y:n.y*t.transform.k+t.transform.y+r.top}; }, firstCluster.address);
  await page.mouse.move(startPoint.x,startPoint.y); await page.mouse.down(); await page.mouse.move(startPoint.x+95,startPoint.y+65,{steps:8}); await page.mouse.up();
  await page.waitForTimeout(250);
  const clusterAfter = await page.evaluate(() => window.__bittenMapsDebug?.());
  const beforeMembers=clusterBefore.nodes.filter(n=>n.id===firstCluster.id),afterMembers=clusterAfter.nodes.filter(n=>n.id===firstCluster.id);
  const movedMembers=beforeMembers.map(n=>{const a=afterMembers.find(x=>x.address===n.address);return a?Math.hypot(a.x-n.x,a.y-n.y):0;});
  if (movedMembers.filter(d=>d>40).length < 2) throw new Error('Dragging a cluster bubble must move the entire cluster');
  if (await page.locator('#side').isVisible()) throw new Error('Details panel should stay closed until a bubble is selected');
  if (await page.locator('#holder-list').isVisible()) throw new Error('Holder table should not occupy the map workspace');
  await page.waitForTimeout(1200);
  const movingMap = await page.evaluate(() => window.__bittenMapsDebug?.());
  const movement = Math.max(...initialMap.nodes.map((n,i)=>Math.hypot(n.x-movingMap.nodes[i].x,n.y-movingMap.nodes[i].y)));
  if (movement < 1) throw new Error('Bubbles stopped moving after the intro: '+movement);
  const taoToggle = page.locator('#toggle-tao');
  if (await taoToggle.isVisible()) throw new Error('TAO layer toggle should remain hidden in the current interface');
  const defaultMap = await page.evaluate(() => window.__bittenMapsDebug?.());
  if (defaultMap.relations.some(e => e.assets.includes('tao'))) throw new Error('TAO-only relations should stay hidden in the default Alpha map');
  const selectedClusterMembers = clusterAfter.nodes.filter(n => n.id === firstCluster.id && n.address);
  const selectedClusterAddress = selectedClusterMembers[0]?.address;
  if (!selectedClusterAddress || selectedClusterMembers.length < 2) throw new Error('Cluster must contain selectable member addresses');
  const clickTarget = await page.evaluate(addr => { const c=document.querySelector('#map'),n=window.__bittenMapsDebug().nodes.find(x=>x.address===addr),t=window.__bittenMapsDebug().transform,r=c.getBoundingClientRect(); return {x:n.x*t.k+t.x+r.left,y:n.y*t.k+t.y+r.top}; }, selectedClusterAddress);
  await page.mouse.click(clickTarget.x, clickTarget.y);
  await page.waitForFunction(() => document.querySelector('#side-title')?.textContent.includes('Détail du holder'));
  if (errors.length) throw new Error('Browser runtime error during holder selection: '+errors.join(' | '));
  if (!(await page.locator('#side').isVisible())) throw new Error('Selecting an individual bubble should open the holder detail panel');
  let selectedDetails = await page.locator('#selection').innerText();
  const normalizedSelectedDetails = selectedDetails.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase();
  if (!normalizedSelectedDetails.includes('adresse selectionnee') || !selectedDetails.includes(selectedClusterAddress)) throw new Error('A bubble click must show the selected individual address first. Expected: '+selectedClusterAddress+'; actual: '+JSON.stringify(selectedDetails)+'; selected state: '+JSON.stringify(await page.evaluate(()=>({selected:window.__bittenMapsDebug?.().selected,sideTitle:document.querySelector('#side-title')?.textContent,sideClasses:document.querySelector('#side')?.className}))));
  for (const obsolete of ['TAO libres','TAO réservés','TAO stakés Root','Total TAO']) if (selectedDetails.includes(obsolete)) throw new Error('Individual holder sheet must not show removed TAO balance field: '+obsolete);
  for (const obsolete of ['Alpha transférés en interne','TAO transférés en interne','Première activité interne','Dernière activité interne']) if (selectedDetails.includes(obsolete)) throw new Error('Individual holder sheet must not show obsolete internal transfer field: '+obsolete);
  const openCluster = page.locator('#selection .cluster-open-button');
  if (!(await openCluster.isVisible())) throw new Error('Individual detail must provide an explicit button to open its cluster');
  await openCluster.click();
  await page.waitForFunction(() => document.querySelector('#side-title')?.textContent.includes('Fiche du cluster'));
  selectedDetails = await page.locator('#selection').innerText();
  if (!selectedDetails.includes('Alpha détenus recensés') || !selectedDetails.includes('Transferts internes observés')) throw new Error('Cluster sheet must show Alpha totals and observed internal transfers');
  for (const obsolete of ['Alpha transférés en interne','TAO transférés en interne','Première activité interne','Dernière activité interne']) if (selectedDetails.includes(obsolete)) throw Error('Cluster sheet must not show obsolete internal transfer field: '+obsolete);
  if (!selectedDetails.includes('Tous les holders du cluster')) throw new Error('Cluster sheet must show the full available holder list');
  for (const obsolete of ['TAO libres','TAO réservés','TAO stakés Root','Total TAO']) if (selectedDetails.includes(obsolete)) throw new Error('Cluster sheet must not show removed TAO balance field: '+obsolete);
  await page.waitForFunction(() => document.querySelector('#cluster-trade-status')?.textContent.includes('opérations réussies') || document.querySelector('#cluster-trade-status')?.textContent.includes('adresses chargées'));
  selectedDetails = await page.locator('#selection').innerText();
  if (!selectedDetails.includes('Achats / ventes réels') || !selectedDetails.includes('ACHATS') || !selectedDetails.includes('VENTES')) throw new Error('Cluster sheet must show separate buy and sell statistics');
  if (!selectedDetails.includes('2') || !selectedDetails.includes('1')) throw new Error('Cluster trade counts should include the two recent buys and one recent sell');
  if (!selectedDetails.includes('12') || !selectedDetails.includes('4')) throw new Error('Cluster trade volumes should display TAO buy and sell totals');
  await page.locator('[data-trade-window="120j"]').click();
  selectedDetails = await page.locator('#selection').innerText();
  if (!selectedDetails.includes('120 jours')) throw new Error('Cluster trade timeframe selector should update the displayed period');
  if (!selectedDetails.includes('3')) throw new Error('120-day cluster stats should include the older buy');
  for (const width of [690, 390]) {
    await page.setViewportSize({ width, height: 900 });
    const overflow = await page.locator('#selection').evaluate(el => {
      const box = el.getBoundingClientRect();
      const children = [...el.querySelectorAll('.detail-stat,.cluster-trade-panel,.cluster-trade-card,.cluster-member')];
      return {
        clientWidth: el.clientWidth,
        scrollWidth: el.scrollWidth,
        outside: children.filter(node => {
          const r = node.getBoundingClientRect();
          return r.left < box.left - 1 || r.right > box.right + 1;
        }).length
      };
    });
    if (overflow.scrollWidth > overflow.clientWidth + 1 || overflow.outside) {
      throw new Error('Cluster sheet overflows at mobile width ' + width + ': ' + JSON.stringify(overflow));
    }
  }
  await page.setViewportSize({ width: 1440, height: 1000 });
  if (await page.locator('#cluster-member-search').count()) throw new Error('Cluster member search should be removed');
  if (await page.locator('#holder-list').isVisible()) throw new Error('Holder ranking must be hidden while the cluster sheet is open');
  if (await page.locator('#back-ranking').isVisible()) throw new Error('Ranking navigation should be hidden in the cluster sheet');
  if (await page.locator('.ranking-modes').isVisible()) throw new Error('General and subnet controls should be hidden in the cluster sheet');
  const memberButton = page.locator('.cluster-member').filter({ hasText: addresses[0] }).first();
  if (await memberButton.count()) {
    await memberButton.click();
    await page.waitForFunction(() => document.querySelector('#selection')?.textContent.includes('Adresse sélectionnée'));
    const holderDetail = await page.locator('#selection').innerText();
    if (!holderDetail.includes('Alpha détenus')) throw new Error('Cluster member should open its address detail');
  }
  await page.locator('#close-panel').click();
  if (await page.locator('#side').isVisible()) throw new Error('Closing the cluster sheet should close the detail panel');
  if (!(await page.locator('#toggle-panel').innerText()).includes('Classement holders')) throw new Error('Top toolbar should expose the holder ranking');
  const dimensions = await page.locator('#map').evaluate(c => ({ width: c.width, height: c.height, cssHeight: c.getBoundingClientRect().height }));
  if (dimensions.width < 300 || dimensions.height < 500 || dimensions.cssHeight < 500) throw new Error('Canvas sizing is invalid: ' + JSON.stringify(dimensions));
  await page.locator('#tab-gated-flow').click();
  await page.waitForFunction(() => document.querySelector('#gated-rows')?.textContent.includes('SN1'));
  if (!(await page.locator('body').evaluate(el => el.classList.contains('gated-view')))) throw new Error('Gated Flow tab should open its isolated workspace');
  if ((await page.locator('#gated-enabled').textContent()) !== 'ACTIF') throw new Error('Gated Flow must read the enabled state from TaoSwap root flow_context');
  if (!(await page.locator('#gated-block').textContent()).includes('12345')) throw new Error('Gated Flow must display the network block from TaoSwap root dereg_context');
  if (!(await page.locator('.gated-chart-row').count())) throw new Error('Gated Flow comparison chart must display subnet rows');
  if ((await page.locator('.gated-chart-row').first().locator('.gated-chart-track').count()) !== 2) throw new Error('Each Gated Flow row must compare current and simulated emission shares');
  if (!(await page.locator('.gated-chart-row').first().innerText()).includes('%')) throw new Error('Gated Flow chart must display emission share percentages');
  await page.locator('#gated-temp').evaluate(el => { el.value = '25'; el.dispatchEvent(new Event('input', { bubbles: true })); });
  await page.waitForTimeout(50);
  if (!(await page.locator('#gated-temp-value').textContent()).includes('25')) throw new Error('Gated Flow temperature control should update its displayed value');
  if (errors.length) throw new Error('Browser errors: ' + errors.join(' | '));
  console.log('Browser smoke test passed:', JSON.stringify({ holders: 5, dimensions, gatedFlow: 'TaoSwap fixture loaded' }));
  await browser.close();
})().catch(error => { console.error(error); process.exit(1); });

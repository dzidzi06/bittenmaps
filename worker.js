export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);
    const match = url.pathname.match(/^\/api\/conviction-v2\/(\d+)\/?$/);
    if (match) {
      const netuid = Number(match[1]);
      if (!Number.isSafeInteger(netuid) || netuid < 0 || netuid > 65535) {
        return Response.json({ error: "Invalid netuid" }, { status: 400 });
      }
      const cache = caches.default;
      const cacheKey = new Request(new URL(`/api/conviction-v2/${netuid}`, url.origin), { method: "GET" });
      const cached = await cache.match(cacheKey);
      if (cached) return cached;
      const upstream = new URL(`https://api.taoswap.org/v2/subnets/${netuid}/`);
      try {
        const response = await fetch(upstream.toString(), {
          headers: { "Accept": "application/json" },
          cf: { cacheTtl: 86400, cacheEverything: true }
        });
        if (!response.ok) {
          return Response.json({ error: "Taoswap unavailable", status: response.status }, {
            status: 502,
            headers: { "Cache-Control": "no-store", "Access-Control-Allow-Origin": "*" }
          });
        }
        const payload = await response.json();
        const conviction = payload?.conviction;
        const holders = payload?.holders;
        const owner = payload?.owner;
        const supply = Number(conviction?.total_supply);
        if (!owner || !Array.isArray(holders) || !Number.isFinite(supply) || supply <= 0) {
          const unavailable = Response.json({ netuid, pct: null, reason: "conviction_data_unavailable" }, {
            headers: { "Cache-Control": "public, max-age=86400, s-maxage=86400", "Access-Control-Allow-Origin": "*" }
          });
          ctx.waitUntil(cache.put(cacheKey, unavailable.clone()));
          return unavailable;
        }
        let locked = 0;
        let found = false;
        let incomplete = false;
        for (const holder of holders) {
          if (holder?.lockers_truncated === true) incomplete = true;
          const lockers = Array.isArray(holder?.lockers) ? holder.lockers : [];
          for (const lock of lockers) {
            if (lock?.coldkey !== owner) continue;
            const amount = Number(lock.locked);
            if (!Number.isFinite(amount)) incomplete = true;
            else { locked += amount; found = true; }
          }
        }
        // TaoSwap folds lockers beyond the first 50 into lockers_other. If any
        // holder is truncated, the owner's total cannot be proven complete.
        const pct = incomplete ? null : (found ? locked / supply * 100 : 0);
        const result = Response.json({
          netuid, owner, pct, locked_alpha: incomplete ? null : locked,
          total_supply: supply, as_of_block: conviction.as_of_block ?? null,
          reason: incomplete ? "lockers_truncated" : null
        }, {
          headers: { "Cache-Control": "public, max-age=86400, s-maxage=86400", "Access-Control-Allow-Origin": "*" }
        });
        ctx.waitUntil(cache.put(cacheKey, result.clone()));
        return result;
      } catch (error) {
        return Response.json({ error: "Taoswap request failed" }, {
          status: 502,
          headers: { "Cache-Control": "no-store", "Access-Control-Allow-Origin": "*" }
        });
      }
    }
    return env.ASSETS.fetch(request);
  }
};

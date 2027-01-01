export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);
    const match = url.pathname.match(/^\/api\/conviction-v2\/(\d+)\/?$/);
    if (match) {
      const netuid = Number(match[1]);
      if (!Number.isSafeInteger(netuid) || netuid < 0 || netuid > 65535) {
        return Response.json({ error: "Invalid netuid" }, { status: 400 });
      }
      try {
        const assetUrl = new URL("/data/conviction-locks.json", url.origin);
        const assetResponse = await env.ASSETS.fetch(new Request(assetUrl.toString(), { method: "GET" }));
        if (!assetResponse.ok) {
          return Response.json({ netuid, source: "taoswap", snapshot_complete: false, reason: "taoswap_snapshot_missing" }, {
            status: 503, headers: { "Cache-Control": "no-store", "Access-Control-Allow-Origin": "*" }
          });
        }
        const snapshot = await assetResponse.json();
        if (snapshot?.source !== "taoswap" || snapshot?.complete !== true || !snapshot?.subnets || typeof snapshot.subnets !== "object") {
          return Response.json({ netuid, source: "taoswap", snapshot_complete: false, reason: "taoswap_snapshot_incomplete" }, {
            status: 503, headers: { "Cache-Control": "no-store", "Access-Control-Allow-Origin": "*" }
          });
        }
        const subnet = snapshot.subnets[String(netuid)] || null;
        if (subnet && subnet.complete !== true) {
          return Response.json({ netuid, source: "taoswap", snapshot_complete: false, reason: "taoswap_subnet_incomplete" }, {
            status: 503, headers: { "Cache-Control": "no-store", "Access-Control-Allow-Origin": "*" }
          });
        }
        const rawLocks = subnet?.locks_by_coldkey || {};
        const locksByColdkey = {};
        const locksByHotkey = {};
        for (const [coldkey, item] of Object.entries(rawLocks)) {
          const perpetual = Math.max(0, Number(item?.perpetual_alpha) || 0);
          const decaying = Math.max(0, Number(item?.decaying_alpha) || 0);
          const locks = [];
          if (perpetual > 0) locks.push({ amount_locked: perpetual, perpetual: true });
          if (decaying > 0) locks.push({ amount_locked: decaying, perpetual: false });
          const normalized = {
            ...item,
            coldkey,
            locked_alpha: Math.max(0, Number(item?.locked_alpha) || perpetual + decaying),
            locks
          };
          locksByColdkey[coldkey] = normalized;
          // Les holders de la carte sont identifiés par hotkey ; TaoSwap rattache les locks au coldkey.
          for (const hotkey of Array.isArray(item?.hotkeys) ? item.hotkeys : []) {
            if (!locksByHotkey[hotkey]) locksByHotkey[hotkey] = { ...normalized, hotkeys: [hotkey] };
            else {
              const previous = locksByHotkey[hotkey];
              previous.locked_alpha += normalized.locked_alpha;
              previous.perpetual_alpha += perpetual;
              previous.decaying_alpha += decaying;
              previous.locks.push(...locks);
              previous.coldkeys = [...(previous.coldkeys || [previous.coldkey]), coldkey];
            }
          }
        }
        return Response.json({
          netuid,
          owner_locked_alpha: Number(subnet?.owner_locked_alpha) || 0,
          locks_by_coldkey: locksByColdkey,
          locks_by_hotkey: locksByHotkey,
          source: "taoswap",
          snapshot_complete: true,
          snapshot_rows: Number(subnet?.locker_rows) || 0,
          snapshot_addresses: Number(subnet?.address_count) || 0,
          updated_at: snapshot.updated_at
        }, {
          headers: { "Cache-Control": "public, max-age=900, s-maxage=900", "Access-Control-Allow-Origin": "*" }
        });
      } catch (error) {
        return Response.json({ netuid, source: "taoswap", snapshot_complete: false, reason: "taoswap_snapshot_read_failed" }, {
          status: 502, headers: { "Cache-Control": "no-store", "Access-Control-Allow-Origin": "*" }
        });
      }
    }
    const response = await env.ASSETS.fetch(request);
    // Always serve the application shell fresh so TEST never appears to roll back
    // to a previously cached HTML interface after a successful deployment.
    if (request.method === "GET" && (url.pathname === "/" || url.pathname === "/index.html") && response.ok) {
      const headers = new Headers(response.headers);
      headers.set("Cache-Control", "no-store, max-age=0");
      headers.set("Pragma", "no-cache");
      return new Response(response.body, { status: response.status, statusText: response.statusText, headers });
    }
    return response;
  }
};

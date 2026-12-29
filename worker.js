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
      const mapUrl = new URL("/api/conviction-owner-map-v2", url.origin);
      const cacheKey = new Request(mapUrl.toString(), { method: "GET" });
      try {
        let mapResponse = await cache.match(cacheKey);
        if (!mapResponse) {
          if (!env.TAOSTATS_API_KEY) {
            return Response.json({ netuid, owner_has_conviction: null, reason: "taostats_api_key_missing" }, {
              status: 503,
              headers: { "Cache-Control": "no-store", "Access-Control-Allow-Origin": "*" }
            });
          }
          const headers = { "Accept": "application/json", "Authorization": env.TAOSTATS_API_KEY };
          const firstUrl = new URL("https://api.taostats.io/v1/subnets/conviction");
          firstUrl.searchParams.set("limit", "200");
          firstUrl.searchParams.set("page", "1");
          const firstResponse = await fetch(firstUrl.toString(), { headers });
          if (!firstResponse.ok) {
            return Response.json({ netuid, owner_has_conviction: null, reason: "taostats_unavailable", status: firstResponse.status }, {
              status: 502,
              headers: { "Cache-Control": "no-store", "Access-Control-Allow-Origin": "*" }
            });
          }
          const first = await firstResponse.json();
          if (!Array.isArray(first?.data) || !first?.pagination) {
            return Response.json({ netuid, owner_has_conviction: null, reason: "taostats_invalid_response" }, {
              status: 502,
              headers: { "Cache-Control": "no-store", "Access-Control-Allow-Origin": "*" }
            });
          }
          const totalPages = Number(first.pagination.total_pages);
          if (!Number.isInteger(totalPages) || totalPages < 1 || totalPages > 10) {
            return Response.json({ netuid, owner_has_conviction: null, reason: "taostats_page_count_unexpected" }, {
              status: 502,
              headers: { "Cache-Control": "no-store", "Access-Control-Allow-Origin": "*" }
            });
          }
          const allRows = [...first.data];
          for (let page = 2; page <= totalPages; page++) {
            const pageUrl = new URL("https://api.taostats.io/v1/subnets/conviction");
            pageUrl.searchParams.set("limit", "200");
            pageUrl.searchParams.set("page", String(page));
            const pageResponse = await fetch(pageUrl.toString(), { headers });
            if (!pageResponse.ok) {
              return Response.json({ netuid, owner_has_conviction: null, reason: "taostats_page_unavailable", status: pageResponse.status }, {
                status: 502,
                headers: { "Cache-Control": "no-store", "Access-Control-Allow-Origin": "*" }
              });
            }
            const pagePayload = await pageResponse.json();
            if (!Array.isArray(pagePayload?.data)) {
              return Response.json({ netuid, owner_has_conviction: null, reason: "taostats_invalid_page" }, {
                status: 502,
                headers: { "Cache-Control": "no-store", "Access-Control-Allow-Origin": "*" }
              });
            }
            allRows.push(...pagePayload.data);
          }
          const ownerLockedAlpha = {};
          for (const row of allRows) {
            const netuid = Number(row?.netuid);
            if (row?.is_owner_coldkey === true && Number.isInteger(netuid)) {
              const amountBaseUnits = Number(row.amount_locked);
              if (!Number.isFinite(amountBaseUnits) || amountBaseUnits < 0) continue;
              ownerLockedAlpha[netuid] = (ownerLockedAlpha[netuid] || 0) + amountBaseUnits / 1e9;
            }
          }
          mapResponse = Response.json({
            complete: true,
            row_count: allRows.length,
            total_pages: totalPages,
            owner_locked_alpha: ownerLockedAlpha,
            updated_at: new Date().toISOString()
          }, {
            headers: { "Cache-Control": "public, max-age=21600, s-maxage=21600", "Access-Control-Allow-Origin": "*" }
          });
          await cache.put(cacheKey, mapResponse.clone());
        }
        const map = await mapResponse.json();
        if (map?.complete !== true || !map?.owner_locked_alpha) {
          return Response.json({ netuid, owner_locked_alpha: null, reason: "taostats_snapshot_incomplete" }, {
            headers: { "Cache-Control": "no-store", "Access-Control-Allow-Origin": "*" }
          });
        }
        return Response.json({
          netuid,
          owner_locked_alpha: map.owner_locked_alpha[String(netuid)] ?? 0,
          source: "taostats",
          snapshot_rows: map.row_count,
          updated_at: map.updated_at
        }, {
          headers: { "Cache-Control": "public, max-age=21600, s-maxage=21600", "Access-Control-Allow-Origin": "*" }
        });
      } catch (error) {
        return Response.json({ netuid, owner_has_conviction: null, reason: "taostats_request_failed" }, {
          status: 502,
          headers: { "Cache-Control": "no-store", "Access-Control-Allow-Origin": "*" }
        });
      }
    }
    return env.ASSETS.fetch(request);
  }
};

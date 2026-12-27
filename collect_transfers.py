#!/usr/bin/env python3
"""Build complete, per-subnet transfer links from the Bittensor.ai transfers index.

The collector stores only relationships between two current holders. It never
infers a link from shared validators, stake similarity, or visual proximity.
"""
import json
import os
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path


API_URL = "https://api.bittensor.ai/api/v2/transfers"
API_KEY = os.environ.get("BTAI_API_KEY", "").strip()
LIMIT = 1000
MAX_RETRIES = 8
DATA_ROOT = Path("public/data")


def fetch_all(session, params, label):
    """Yield every page and refuse to claim completeness without genesis coverage."""
    cursor = None
    seen_cursors = set()
    pages = 0
    rows = 0
    coverage = None
    while True:
        query = dict(params)
        query["limit"] = LIMIT
        if cursor:
            query["cursor"] = cursor
        response = None
        import requests
        for attempt in range(MAX_RETRIES):
            try:
                response = session.get(
                    API_URL,
                    params=query,
                    headers={"Authorization": f"Bearer {API_KEY}"},
                    timeout=60,
                )
            except requests.RequestException as error:
                if attempt + 1 >= MAX_RETRIES:
                    raise RuntimeError(f"{label}: erreur réseau persistante: {error}") from error
                delay = min(60.0, 2.0 ** attempt)
                print(f"{label}: erreur réseau, nouvelle tentative dans {delay:.0f}s", flush=True)
                time.sleep(delay)
                continue
            if response.status_code not in (429, 503):
                break
            retry_after = response.headers.get("Retry-After", "")
            try:
                delay = max(1.0, min(300.0, float(retry_after)))
            except (TypeError, ValueError):
                delay = min(60.0, 2.0 ** attempt)
            print(f"{label}: API {response.status_code}, nouvelle tentative dans {delay:.0f}s", flush=True)
            time.sleep(delay)
        if response is None:
            raise RuntimeError(f"{label}: aucune réponse API")
        if response.status_code >= 400:
            raise RuntimeError(f"{label}: API HTTP {response.status_code}: {response.text[:500]}")
        if response.headers.get("X-BTAI-Stale") is not None:
            raise RuntimeError(f"{label}: l'API a servi une réponse périmée ; collecte complète refusée")
        payload = response.json()
        meta = payload.get("meta") or {}
        page_coverage = meta.get("coverage") or {}
        if meta.get("at", {}).get("finalized") is not True:
            raise RuntimeError(f"{label}: réponse non finalisée, collecte refusée")
        if page_coverage.get("complete_from_genesis") is not True or int(page_coverage.get("from_height", -1)) != 0:
            raise RuntimeError(
                f"{label}: historique incomplet, couverture depuis "
                f"{page_coverage.get('from_height')} (genèse non confirmée)"
            )
        if coverage is None:
            coverage = {
                "from_height": int(page_coverage["from_height"]),
                "to_height": int(page_coverage["to_height"]),
                "complete_from_genesis": True,
            }
        else:
            coverage["to_height"] = max(coverage["to_height"], int(page_coverage["to_height"]))
        data = payload.get("data")
        if not isinstance(data, list):
            raise RuntimeError(f"{label}: champ data invalide")
        pages += 1
        rows += len(data)
        for item in data:
            yield item
        page_meta = meta.get("page") or {}
        next_cursor = page_meta.get("next_cursor")
        if page_meta.get("scan_limited") is True and not next_cursor:
            raise RuntimeError(f"{label}: l'API signale une pagination limitée sans curseur de continuation")
        if not next_cursor:
            break
        if next_cursor in seen_cursors:
            raise RuntimeError(f"{label}: curseur répété, pagination interrompue")
        seen_cursors.add(next_cursor)
        cursor = next_cursor
        if pages % 25 == 0:
            print(f"{label}: {pages} pages, {rows} transferts lus", flush=True)
    print(f"{label}: terminé, {pages} pages et {rows} transferts", flush=True)
    return coverage, pages, rows


def add_edge(edges, netuid, transfer, asset):
    source, target = transfer.get("from"), transfer.get("to")
    if not source or not target or source == target:
        return
    pair = tuple(sorted((source, target)))
    bucket = edges.setdefault(netuid, {})
    item = bucket.setdefault(pair, {
        "from": pair[0],
        "to": pair[1],
        "transfer_count": 0,
        "assets": set(),
        "first_block": int(transfer.get("height") or 0),
        "last_block": int(transfer.get("height") or 0),
        "first_time": transfer.get("time"),
        "last_time": transfer.get("time"),
    })
    height = int(transfer.get("height") or 0)
    item["transfer_count"] += 1
    item["assets"].add(asset)
    if height < item["first_block"]:
        item["first_block"] = height
        item["first_time"] = transfer.get("time")
    if height >= item["last_block"]:
        item["last_block"] = height
        item["last_time"] = transfer.get("time")


def main():
    if not API_KEY:
        raise SystemExit("Secret GitHub manquant : configure BTAI_API_KEY dans Actions.")
    index_path = DATA_ROOT / "index.json"
    index = json.loads(index_path.read_text(encoding="utf-8"))
    subnet_rows = index.get("subnets", [])
    all_subnet_ids = [int(row["netuid"]) for row in subnet_rows]
    verified_subnet_ids = [
        int(row["netuid"]) for row in subnet_rows if row.get("quality") == "verified"
    ]
    if not verified_subnet_ids:
        raise SystemExit("Aucun subnet vérifié dans le snapshot holders.")

    holders_by_subnet = {}
    subnets_by_address = defaultdict(set)
    for row in subnet_rows:
        netuid = int(row["netuid"])
        path = DATA_ROOT / f"{netuid}.json"
        holders = json.loads(path.read_text(encoding="utf-8")) if row.get("quality") == "verified" else []
        addresses = {
            holder["address"] for holder in holders
            if isinstance(holder, dict) and holder.get("kind") != "aggregate" and holder.get("address")
        }
        holders_by_subnet[netuid] = addresses
        for address in addresses:
            subnets_by_address[address].add(netuid)

    edges = defaultdict(dict)
    import requests
    session = requests.Session()

    tao_coverage, tao_pages, tao_rows = None, 0, 0
    tao_iter = fetch_all(session, {"asset": "tao", "order": "asc", "module_accounts": "exclude"}, "TAO")
    while True:
        try:
            transfer = next(tao_iter)
        except StopIteration as stop:
            tao_coverage, tao_pages, tao_rows = stop.value
            break
        source, target = transfer.get("from"), transfer.get("to")
        if not source or not target:
            continue
        common = subnets_by_address.get(source, set()) & subnets_by_address.get(target, set())
        for netuid in common:
            add_edge(edges, netuid, transfer, "tao")

    alpha_coverage = {}
    alpha_pages = 0
    alpha_rows = 0
    for source_netuid in all_subnet_ids:
        iterator = fetch_all(
            session,
            {"asset": "alpha", "netuid": source_netuid, "order": "asc", "module_accounts": "exclude"},
            f"ALPHA subnet {source_netuid}",
        )
        while True:
            try:
                transfer = next(iterator)
            except StopIteration as stop:
                coverage, pages, rows = stop.value
                alpha_coverage[source_netuid] = coverage
                alpha_pages += pages
                alpha_rows += rows
                break
            destination_netuid = transfer.get("destination_netuid")
            candidates = {source_netuid}
            if destination_netuid is not None:
                candidates.add(int(destination_netuid))
            for netuid in candidates:
                holders = holders_by_subnet.get(netuid)
                if holders and transfer.get("from") in holders and transfer.get("to") in holders:
                    add_edge(edges, netuid, transfer, "alpha")

    output_root = DATA_ROOT / "transfers"
    output_root.mkdir(parents=True, exist_ok=True)
    updated = datetime.now(timezone.utc).isoformat()
    for netuid in verified_subnet_ids:
        records = []
        for edge in edges.get(netuid, {}).values():
            edge["assets"] = sorted(edge["assets"])
            records.append(edge)
        records.sort(key=lambda row: (-row["transfer_count"], row["from"], row["to"]))
        document = {
            "version": 1,
            "netuid": netuid,
            "updated": updated,
            "complete": True,
            "coverage": {
                "tao": tao_coverage,
                "alpha_source_subnet": alpha_coverage[netuid],
            },
            "stats": {
                "tao_pages": tao_pages,
                "tao_transfers_scanned": tao_rows,
                "alpha_pages_all_subnets": alpha_pages,
                "alpha_transfers_scanned_all_subnets": alpha_rows,
                "linked_pairs": len(records),
            },
            "edges": records,
        }
        target = output_root / f"{netuid}.json"
        target.write_text(json.dumps(document, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")

    manifest = {
        "version": 1,
        "updated": updated,
        "complete": True,
        "subnets": len(verified_subnet_ids),
        "tao_coverage": tao_coverage,
        "tao_pages": tao_pages,
        "tao_transfers_scanned": tao_rows,
        "alpha_pages_all_subnets": alpha_pages,
        "alpha_transfers_scanned_all_subnets": alpha_rows,
    }
    (output_root / "index.json").write_text(
        json.dumps(manifest, separators=(",", ":"), ensure_ascii=False), encoding="utf-8"
    )
    print(
        f"Historique complet vérifié : {len(verified_subnet_ids)} subnets, "
        f"{tao_rows} transferts TAO et {alpha_rows} transferts Alpha scannés."
    )


if __name__ == "__main__":
    main()

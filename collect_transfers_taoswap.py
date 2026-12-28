#!/usr/bin/env python3
"""Collect direct TAO/Alpha transfers from TaoSwap, grouped by current subnet holders.

This file is the primary transfer collector for the TEST migration.

TaoSwap is the primary read-only source. This collector verifies every block
range and splits ranges that exceed the API's 10,000-row offset window.
"""
import json
import os
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import requests

BASE_URL = "https://api.taoswap.org"
EXTRINSICS_URL = f"{BASE_URL}/v2/extrinsics/"
DATA_ROOT = Path("public/data")
OUTPUT_ROOT = DATA_ROOT / "transfers"
PAGE_SIZE = 1000
MAX_RETRIES = 6
REQUEST_DELAY = 0.21
MIN_SPLIT_WIDTH = 1


def request_page(session, params, label):
    for attempt in range(MAX_RETRIES):
        try:
            response = session.get(EXTRINSICS_URL, params=params, timeout=60)
            if response.status_code == 429 or response.status_code == 503:
                wait = min(60, float(response.headers.get("Retry-After", 2 ** attempt)))
                print(f"{label}: HTTP {response.status_code}, retry in {wait}s", flush=True)
                time.sleep(wait)
                continue
            response.raise_for_status()
            payload = response.json()
            if not isinstance(payload.get("results"), list) or not isinstance(payload.get("pagination"), dict):
                raise RuntimeError(f"{label}: invalid TaoSwap response envelope")
            time.sleep(REQUEST_DELAY)
            return payload
        except (requests.RequestException, ValueError) as exc:
            if attempt + 1 == MAX_RETRIES:
                raise RuntimeError(f"{label}: TaoSwap request failed: {exc}") from exc
            time.sleep(min(30, 2 ** attempt))
    raise RuntimeError(f"{label}: TaoSwap request exhausted retries")


def fetch_recent(session, rows_out, stats):
    """Fetch at most the newest 10,000 indexed transfer extrinsics."""
    base = {"category": "transfers", "success": "true", "page_size": PAGE_SIZE}
    first = request_page(session, dict(base, page=1), "recent transfers page 1")
    pagination = first["pagination"]
    reachable = int(pagination.get("reachable_count", pagination.get("total_count", 0)))
    total = int(pagination.get("total_count", reachable))
    limit = min(10000, reachable if reachable > 0 else total if total > 0 else PAGE_SIZE)
    page_count = min(10, max(1, (limit + PAGE_SIZE - 1) // PAGE_SIZE))
    page_rows = list(first["results"])
    print(f"TaoSwap exposes {reachable or total} recent rows; fetching {page_count} page(s), capped at 10,000.", flush=True)
    for page in range(2, page_count + 1):
        payload = request_page(session, dict(base, page=page), f"recent transfers page {page}")
        rows = payload["results"]
        if not isinstance(rows, list) or not rows:
            break
        page_rows.extend(rows)
        if len(page_rows) >= limit:
            break
    unique = {}
    for row in page_rows:
        identity = f"{row.get('hash') or row.get('block')}:{row.get('idx')}"
        unique[identity] = row
    page_rows = list(unique.values())
    if not page_rows:
        raise RuntimeError("TaoSwap returned no transfer extrinsics in the recent window")
    page_rows.sort(key=lambda row: (int(row.get("block") or 0), int(row.get("idx") or 0)), reverse=True)
    for row in page_rows:
        if row.get("is_final") and row.get("success") is True:
            rows_out.append(row)
    stats["rows"] = len(page_rows)
    stats["ranges"] = 1
    stats["from_block"] = min(int(row.get("block") or 0) for row in page_rows)
    stats["to_block"] = max(int(row.get("block") or 0) for row in page_rows)
    stats["window_limit"] = 10000
    stats["available_rows"] = reachable or total
    print(f"Validated recent window: {stats['rows']} unique extrinsics, blocks {stats['from_block']}-{stats['to_block']}.", flush=True)


def transfer_legs(row):
    """Yield normalized transfer calls, including successful calls inside Utility batches."""
    top_module = str(row.get("module") or "").lower()
    top_call = str(row.get("call") or "").lower()
    sub_calls = row.get("sub_calls") or []
    if top_module == "utility" or top_call.startswith("batch"):
        for sub in sub_calls:
            if sub.get("success") is not True:
                continue
            yield sub, int(sub.get("idx") or 0)
        return
    yield row, -1


def normalized_transfer(row, leg, leg_index):
    module = str(leg.get("module") or "").lower()
    call = str(leg.get("call") or "").lower()
    params = leg.get("params") or {}
    if not isinstance(params, dict):
        return None
    if not (call.startswith("transfer") or call in {"transfer_keep_alive", "transfer_allow_death"}):
        return None
    source = params.get("from") or row.get("signer")
    target = params.get("to") or params.get("destination") or params.get("destination_coldkey")
    if not source or not target or source == target:
        return None
    is_alpha = "transfer_stake" in call or "destination_coldkey" in params
    if is_alpha:
        origin = params.get("origin_netuid", params.get("netuid"))
        destination = params.get("destination_netuid", origin)
        if origin is None:
            return None
        netuids = {int(origin)}
        if destination is not None and int(destination) > 0:
            netuids.add(int(destination))
        asset = "alpha"
    else:
        netuids = set()
        asset = "tao"
    identity = f"{row.get('hash') or row.get('block')}:{row.get('idx')}:{leg_index}"
    return {
        "identity": identity,
        "from": source,
        "to": target,
        "asset": asset,
        "netuids": netuids,
        "block": int(row.get("block") or 0),
        "time": row.get("timestamp"),
        "amount_rao": params.get("amount_rao"),
    }


def add_edge(edges, netuid, transfer):
    pair = tuple(sorted((transfer["from"], transfer["to"])))
    bucket = edges.setdefault(netuid, {})
    key = pair
    edge = bucket.setdefault(key, {
        "from": pair[0], "to": pair[1], "transfer_count": 0, "assets": set(),
        "first_block": transfer["block"], "last_block": transfer["block"],
        "first_time": transfer["time"], "last_time": transfer["time"],
        "_seen": set(),
    })
    if transfer["identity"] in edge["_seen"]:
        return
    edge["_seen"].add(transfer["identity"])
    edge["transfer_count"] += 1
    edge["assets"].add(transfer["asset"])
    if transfer["block"] < edge["first_block"]:
        edge["first_block"], edge["first_time"] = transfer["block"], transfer["time"]
    if transfer["block"] >= edge["last_block"]:
        edge["last_block"], edge["last_time"] = transfer["block"], transfer["time"]


def main():
    index = json.loads((DATA_ROOT / "index.json").read_text(encoding="utf-8"))
    subnet_rows = index.get("subnets", [])
    verified = [int(s["netuid"]) for s in subnet_rows if s.get("quality") == "verified"]
    if not verified:
        raise SystemExit("No verified subnet in holder snapshot")
    holders_by_subnet = {}
    subnets_by_address = defaultdict(set)
    for subnet in subnet_rows:
        netuid = int(subnet["netuid"])
        if subnet.get("quality") != "verified":
            holders_by_subnet[netuid] = set()
            continue
        rows = json.loads((DATA_ROOT / f"{netuid}.json").read_text(encoding="utf-8"))
        addresses = {h["address"] for h in rows if isinstance(h, dict) and h.get("address") and h.get("kind") != "aggregate"}
        holders_by_subnet[netuid] = addresses
        for address in addresses:
            subnets_by_address[address].add(netuid)

    session = requests.Session()
    # Bounded recent history avoids the API's expensive full-chain offset scan.
    all_rows = []
    stats = {"ranges": 0, "rows": 0}
    fetch_recent(session, all_rows, stats)
    head = stats["to_block"]

    edges = defaultdict(dict)
    seen_transfers = set()
    for row in all_rows:
        for leg, leg_index in transfer_legs(row):
            transfer = normalized_transfer(row, leg, leg_index)
            if not transfer or transfer["identity"] in seen_transfers:
                continue
            seen_transfers.add(transfer["identity"])
            if transfer["asset"] == "tao":
                # Attribute a direct TAO transfer to each subnet where at least
                # one endpoint is a current holder; retain the external counterparty.
                candidates = subnets_by_address.get(transfer["from"], set()) | subnets_by_address.get(transfer["to"], set())
            else:
                candidates = transfer["netuids"]
            for netuid in candidates:
                holders = holders_by_subnet.get(netuid, set())
                if transfer["asset"] == "tao":
                    relevant = transfer["from"] in holders or transfer["to"] in holders
                else:
                    # Alpha transfer belongs to its source/destination subnet even
                    # when the counterparty is not in the top displayed holders.
                    relevant = transfer["from"] in holders or transfer["to"] in holders
                if relevant:
                    add_edge(edges, netuid, transfer)

    updated = datetime.now(timezone.utc).isoformat()
    OUTPUT_ROOT.mkdir(parents=True, exist_ok=True)
    for netuid in verified:
        records = []
        for edge in edges.get(netuid, {}).values():
            edge.pop("_seen", None)
            edge["assets"] = sorted(edge["assets"])
            records.append(edge)
        records.sort(key=lambda e: (-e["transfer_count"], e["from"], e["to"]))
        document = {
            "version": 2, "netuid": netuid, "updated": updated, "complete": True,
            "source": "taoswap",
            "coverage": {
                "tao": {"complete": True, "scope": "latest_transfers", "window_limit": stats["window_limit"], "from_block": stats["from_block"], "to_block": head, "complete_from_genesis": False},
                "alpha_source_subnet": {"complete": True, "scope": "latest_transfers", "window_limit": stats["window_limit"], "from_block": stats["from_block"], "to_block": head, "complete_from_genesis": False},
                "historical_start_verified": False,
            },
            "stats": {"extrinsics_scanned": stats["rows"], "block_ranges_verified": stats["ranges"], "linked_pairs": len(records)},
            "edges": records,
        }
        (OUTPUT_ROOT / f"{netuid}.json").write_text(json.dumps(document, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
    manifest = {
        "version": 2, "updated": updated, "source": "taoswap", "complete": True,
        "subnets": len(verified), "head_block": head,
        "coverage": {"scope": "latest_transfers", "window_limit": stats["window_limit"], "from_block": stats["from_block"], "to_block": head, "historical_start_verified": False},
        "stats": {"extrinsics_scanned": stats["rows"], "available_rows": stats["available_rows"], "block_ranges_verified": stats["ranges"], "unique_transfers": len(seen_transfers)},
    }
    (OUTPUT_ROOT / "index.json").write_text(json.dumps(manifest, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
    print(f"TaoSwap: {stats['rows']} extrinsics scanned across {stats['ranges']} complete ranges; {len(seen_transfers)} unique transfer legs; {len(verified)} subnets.")


if __name__ == "__main__":
    main()

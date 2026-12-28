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


def fetch_range(session, start, end, rows_out, stats):
    """Fetch a closed block interval; split only when the API offset cap is reached."""
    params = {
        "category": "transfers",
        "success": "true",
        "ordering": "block",
        "from_block": start,
        "to_block": end,
        "page": 1,
        "page_size": PAGE_SIZE,
    }
    label = f"blocks {start}-{end}"
    first = request_page(session, params, label)
    pagination = first["pagination"]
    total = int(pagination.get("total_count", 0))
    reachable = int(pagination.get("reachable_count", total))
    has_next = pagination.get("has_next") is True

    # TaoSwap may mark totals approximate even when the complete result set
    # for this block interval is reachable. Approximation alone is not a
    # reason to split: that caused an exponential number of tiny requests.
    if total > 10000 or reachable < total or (has_next and reachable >= 10000):
        if start >= end:
            raise RuntimeError(f"{label}: API offset cap reached at a single block")
        middle = (start + end) // 2
        fetch_range(session, start, middle, rows_out, stats)
        fetch_range(session, middle + 1, end, rows_out, stats)
        return

    page_rows = list(first["results"])
    page = 1
    while pagination.get("has_next") is True:
        page += 1
        next_params = dict(params, page=page)
        payload = request_page(session, next_params, label)
        if int(payload["pagination"].get("page", page)) != page:
            raise RuntimeError(f"{label}: page number mismatch")
        page_rows.extend(payload["results"])
        pagination = payload["pagination"]
        if page > 10000:
            raise RuntimeError(f"{label}: pagination safety limit exceeded")

    # TaoSwap can under-report reachable_count while returning extra pages.
    # Split inconsistent intervals rather than accepting uncertain coverage.
    if len(page_rows) > reachable:
        if start >= end:
            raise RuntimeError(f"{label}: API returned {len(page_rows)} rows but reports only {reachable} reachable")
        middle = (start + end) // 2
        fetch_range(session, start, middle, rows_out, stats)
        fetch_range(session, middle + 1, end, rows_out, stats)
        return
    if len(page_rows) < reachable:
        raise RuntimeError(f"{label}: received {len(page_rows)} rows, API reports {reachable} reachable")
    if total > reachable:
        raise RuntimeError(f"{label}: incomplete pagination window ({reachable}/{total})")

    for row in page_rows:
        if not row.get("is_final") or row.get("success") is not True:
            continue
        rows_out.append(row)
    stats["ranges"] += 1
    stats["rows"] += len(page_rows)
    if stats["ranges"] % 20 == 0:
        print(f"Validated {stats['ranges']} block ranges; {stats['rows']} extrinsics scanned", flush=True)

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
    # Find the indexed chain head from the newest transfer page.
    head_payload = request_page(session, {"category": "transfers", "success": "true", "page": 1, "page_size": 1}, "chain head")
    if not head_payload["results"]:
        raise RuntimeError("TaoSwap returned no successful transfers")
    head = int(head_payload["results"][0]["block"])
    all_rows = []
    stats = {"ranges": 0, "rows": 0}
    fetch_range(session, 0, head, all_rows, stats)

    edges = defaultdict(dict)
    seen_transfers = set()
    for row in all_rows:
        for leg, leg_index in transfer_legs(row):
            transfer = normalized_transfer(row, leg, leg_index)
            if not transfer or transfer["identity"] in seen_transfers:
                continue
            seen_transfers.add(transfer["identity"])
            if transfer["asset"] == "tao":
                candidates = subnets_by_address.get(transfer["from"], set()) & subnets_by_address.get(transfer["to"], set())
            else:
                candidates = transfer["netuids"]
            for netuid in candidates:
                holders = holders_by_subnet.get(netuid, set())
                if transfer["from"] in holders and transfer["to"] in holders:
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
                "tao": {"complete": True, "from_block": 0, "to_block": head, "complete_from_genesis": False},
                "alpha_source_subnet": {"complete": True, "from_block": 0, "to_block": head, "complete_from_genesis": False},
                "historical_start_verified": False,
            },
            "stats": {"extrinsics_scanned": stats["rows"], "block_ranges_verified": stats["ranges"], "linked_pairs": len(records)},
            "edges": records,
        }
        (OUTPUT_ROOT / f"{netuid}.json").write_text(json.dumps(document, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
    manifest = {
        "version": 2, "updated": updated, "source": "taoswap", "complete": True,
        "subnets": len(verified), "head_block": head,
        "coverage": {"from_block": 0, "to_block": head, "historical_start_verified": False},
        "stats": {"extrinsics_scanned": stats["rows"], "block_ranges_verified": stats["ranges"], "unique_transfers": len(seen_transfers)},
    }
    (OUTPUT_ROOT / "index.json").write_text(json.dumps(manifest, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
    print(f"TaoSwap: {stats['rows']} extrinsics scanned across {stats['ranges']} complete ranges; {len(seen_transfers)} unique transfer legs; {len(verified)} subnets.")


if __name__ == "__main__":
    main()

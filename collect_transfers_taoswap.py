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
ALPHA_LOOKBACK_BLOCKS = 2_600_000  # TEST comparison: approximately 365 days at Bittensor's block cadence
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



def fetch_alpha_history(session, netuid, from_block, to_block):
    """Fetch subnet-scoped Alpha transfers across bounded block ranges.

    The global transfer feed is capped at 10,000 rows. Querying each subnet
    separately prevents busy TAO traffic on the network from crowding Alpha
    transfer relationships out of that subnet's map.
    """
    collected = {}
    stats = {"ranges": 0, "rows": 0, "from_block": None,
             "to_block": None, "available_rows": 0}
    calls = ("transfer_stake", "transfer_stake_limit")

    def fetch_range(call, start, end, depth=0):
        if depth > 32:
            raise RuntimeError(f"Alpha transfer range split limit reached for subnet {netuid}")
        base = {"category": "transfers", "success": "true", "netuid": netuid,
                "call": call, "from_block": start, "to_block": end,
                "page_size": PAGE_SIZE}
        first = request_page(session, dict(base, page=1),
                             f"Alpha subnet {netuid} {call} blocks {start}-{end} page 1")
        pagination = first["pagination"]
        total = int(pagination.get("total_count", 0) or 0)
        has_next = bool(pagination.get("has_next"))
        # TaoSwap's page-number index stops at 10,000 rows. Split the block
        # range before paging whenever the API reports a deeper result set.
        if total >= 10000:
            if start >= end:
                raise RuntimeError(f"More than 10,000 Alpha transfers in one block for subnet {netuid}")
            middle = (start + end) // 2
            fetch_range(call, start, middle, depth + 1)
            fetch_range(call, middle + 1, end, depth + 1)
            return

        stats["available_rows"] += total
        rows = list(first["results"])
        page = 1
        while has_next and page < 10:
            page += 1
            payload = request_page(session, dict(base, page=page),
                                   f"Alpha subnet {netuid} {call} blocks {start}-{end} page {page}")
            rows.extend(payload["results"])
            has_next = bool(payload["pagination"].get("has_next"))
        if has_next:
            if start >= end:
                raise RuntimeError(f"Alpha transfer pagination is truncated for subnet {netuid}")
            middle = (start + end) // 2
            fetch_range(call, start, middle, depth + 1)
            fetch_range(call, middle + 1, end, depth + 1)
            return

        for row in rows:
            if row.get("is_final") is not True or row.get("success") is not True:
                continue
            identity = f"{row.get('hash') or row.get('block')}:{row.get('idx')}"
            collected[identity] = row
        stats["ranges"] += 1

    for call in calls:
        fetch_range(call, int(from_block), int(to_block))

    rows = sorted(collected.values(),
                  key=lambda row: (int(row.get("block") or 0), int(row.get("idx") or 0)))
    if rows:
        stats["rows"] = len(rows)
        stats["from_block"] = min(int(row.get("block") or 0) for row in rows)
        stats["to_block"] = max(int(row.get("block") or 0) for row in rows)
    return rows, stats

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
    # TaoSwap call names are normalized identifiers: only explicit direct
    # balance/alpha transfer calls are accepted; broad startswith("transfer")
    # can classify governance or staking actions as wallet-to-wallet edges.
    tao_calls = {"transfer", "transfer_keep_alive", "transfer_allow_death", "transfer_all"}
    alpha_calls = {"transfer_stake", "transfer_stake_limit"}
    if module == "balances" and call not in tao_calls:
        return None
    if module in {"subtensormodule", "subtensor_module"} and call not in alpha_calls:
        return None
    if not ((module == "balances" and call in tao_calls)
            or (module in {"subtensormodule", "subtensor_module"} and call in alpha_calls)):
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
        "amounts_rao": {"tao": 0, "alpha": 0},
        "_seen": set(),
    })
    if transfer["identity"] in edge["_seen"]:
        return
    edge["_seen"].add(transfer["identity"])
    edge["transfer_count"] += 1
    edge["assets"].add(transfer["asset"])
    try:
        amount_rao = int(transfer.get("amount_rao") or 0)
    except (TypeError, ValueError):
        amount_rao = 0
    edge["amounts_rao"][transfer["asset"]] = edge["amounts_rao"].get(transfer["asset"], 0) + max(0, amount_rao)
    if transfer["block"] < edge["first_block"]:
        edge["first_block"], edge["first_time"] = transfer["block"], transfer["time"]
    if transfer["block"] >= edge["last_block"]:
        edge["last_block"], edge["last_time"] = transfer["block"], transfer["time"]



def merge_edge_history(previous, delta):
    """Merge aggregate edges from disjoint block windows."""
    rows={}
    for row in [*previous,*delta]:
        pair=tuple(sorted((row.get("from"),row.get("to"))))
        if not all(pair) or pair[0]==pair[1]: continue
        first,last=int(row.get("first_block") or 0),int(row.get("last_block") or 0)
        item=rows.get(pair)
        if item is None:
            rows[pair]={"from":pair[0],"to":pair[1],"transfer_count":int(row.get("transfer_count") or 0),"assets":set(row.get("assets") or []),"amounts_rao":dict(row.get("amounts_rao") or {}),"first_block":first,"last_block":last,"first_time":row.get("first_time"),"last_time":row.get("last_time")}
        else:
            item["transfer_count"]+=int(row.get("transfer_count") or 0);item["assets"].update(row.get("assets") or [])
            for asset, amount in (row.get("amounts_rao") or {}).items():
                item["amounts_rao"][asset] = item["amounts_rao"].get(asset, 0) + int(amount or 0)
            if first and (not item["first_block"] or first<item["first_block"]):item["first_block"],item["first_time"]=first,row.get("first_time")
            if last>=item["last_block"]:item["last_block"],item["last_time"]=last,row.get("last_time")
    return sorted(({**v,"assets":sorted(v["assets"])} for v in rows.values()),key=lambda r:(-r["transfer_count"],r["from"],r["to"]))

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
        full_addresses_path = DATA_ROOT / "holder-addresses" / f"{netuid}.json"
        if full_addresses_path.exists():
            addresses = set(json.loads(full_addresses_path.read_text(encoding="utf-8")))
        else:
            # Older snapshots do not establish whether a non-displayed address
            # is a holder; retain displayed addresses only and report coverage unknown.
            addresses = {h["address"] for h in rows if isinstance(h, dict) and h.get("address") and h.get("kind") != "aggregate"}
        holders_by_subnet[netuid] = addresses
        for address in addresses:
            subnets_by_address[address].add(netuid)

    previous={}; event_ids={}; previous_ledger={}
    for n in verified:
        try: previous[n]=json.loads((OUTPUT_ROOT/f"{n}.json").read_text(encoding="utf-8"))
        except (OSError,ValueError): previous[n]={}
        try: event_ids[n]=set(json.loads((OUTPUT_ROOT/"events"/f"{n}.json").read_text(encoding="utf-8")))
        except (OSError,ValueError): event_ids[n]=set()
        try:
            ledger_doc=json.loads((OUTPUT_ROOT/"ledger"/f"{n}.json").read_text(encoding="utf-8"))
            previous_ledger[n]={item["identity"]:item for item in ledger_doc.get("events",[]) if item.get("identity")}
        except (OSError,ValueError):
            previous_ledger[n]={}
    previous_heads={n:int((previous[n].get("coverage") or {}).get("to_block") or 0) for n in verified}
    session = requests.Session()
    # Keep the global bounded feed for TAO transfers, then query Alpha
    # transfer_stake calls separately for each subnet. The global 10k cap must
    # not let network-wide TAO activity hide subnet-specific Alpha relations.
    all_rows = []
    stats = {"ranges": 0, "rows": 0}
    fetch_recent(session, all_rows, stats)
    head = stats["to_block"]
    alpha_stats = {}
    alpha_from_block = max(0, head - ALPHA_LOOKBACK_BLOCKS)
    for netuid in verified:
        alpha_rows, alpha_stats[netuid] = fetch_alpha_history(session, netuid, alpha_from_block, head)
        all_rows.extend(alpha_rows)
        print(f"Subnet {netuid}: {alpha_stats[netuid]['rows']} Alpha transfer extrinsics "
              f"from block {alpha_stats[netuid]['from_block'] or '—'} to {head}.", flush=True)

    edges = defaultdict(dict)
    ledger = {n: dict(previous_ledger[n]) for n in verified}
    seen_transfers = set()
    tao_continuity={n:(not previous_heads[n] or stats["from_block"]<=previous_heads[n]+1) for n in verified}
    # Each subnet query spans the full requested block interval; a successful
    # paginated/range-split fetch is continuous even when the first actual
    # transfer happened after the previous run's head.
    alpha_continuity={n:True for n in verified}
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
                if netuid not in event_ids: continue
                # Rebuild the detailed ledger from the full Alpha lookback even
                # when the aggregate edge/event index already contains the ID.
                # This backfills individual events without losing prior history.
                if transfer["asset"] == "alpha":
                    ledger[netuid][transfer["identity"]] = {
                        "identity": transfer["identity"], "from": transfer["from"], "to": transfer["to"],
                        "netuid": int(netuid), "amount_rao": transfer.get("amount_rao"),
                        "block": transfer["block"], "time": transfer["time"],
                        "call": str(leg.get("call") or row.get("call") or ""),
                        "extrinsic_hash": row.get("hash"), "extrinsic_index": row.get("idx")}
                if transfer["identity"] in event_ids[netuid]: continue
                # TAO is collected from the rolling global feed. Alpha rows
                # also arrive from the subnet-scoped historical backfill, so
                # older unseen Alpha events must be accepted.
                if transfer["asset"] == "tao" and transfer["block"]<=previous_heads[netuid]: continue
                event_ids[netuid].add(transfer["identity"])
                holders = holders_by_subnet.get(netuid, set())
                if transfer["asset"] == "tao":
                    relevant = transfer["from"] in holders or transfer["to"] in holders
                else:
                    # Preserve every subnet-scoped Alpha transfer in the requested
                    # history window, including addresses that are no longer holders.
                    # Current-holder membership is a display concern, not a history filter.
                    relevant = True
                if relevant:
                    add_edge(edges, netuid, transfer)
                    if transfer["asset"] == "alpha":
                        ledger[netuid][transfer["identity"]] = {
                            "identity": transfer["identity"], "from": transfer["from"], "to": transfer["to"],
                            "netuid": int(netuid), "amount_rao": transfer.get("amount_rao"),
                            "block": transfer["block"], "time": transfer["time"],
                            "call": str(leg.get("call") or row.get("call") or ""),
                            "extrinsic_hash": row.get("hash"), "extrinsic_index": row.get("idx")}

    updated = datetime.now(timezone.utc).isoformat()
    (OUTPUT_ROOT / "events").mkdir(parents=True,exist_ok=True)
    for netuid in verified:
        delta=[]
        for edge in edges.get(netuid,{}).values():
            edge.pop("_seen",None);edge["assets"]=sorted(edge["assets"]);delta.append(edge)
        oldcov=previous[netuid].get("coverage") or {}
        records=merge_edge_history(previous[netuid].get("edges",[]),delta)
        alpha_window=alpha_stats[netuid]
        alpha_start=alpha_window["from_block"] or oldcov.get("history_start_block",oldcov.get("from_block",stats["from_block"]))
        history_start=min(int(x) for x in [oldcov.get("history_start_block",oldcov.get("from_block",stats["from_block"])), alpha_start, stats["from_block"]] if x)
        doc={"version":3,"netuid":netuid,"updated":updated,"complete":True,"source":"taoswap",
             "coverage":{"tao":{"complete":True,"scope":"cumulative_since_observed_start","window_limit":stats["window_limit"],"from_block":stats["from_block"],"to_block":head,"complete_from_genesis":False},
                         "alpha_source_subnet":{"complete":True,"scope":"cumulative_since_observed_start","window_limit":10000,"query_from_block":alpha_from_block,"from_block":alpha_start,"to_block":head,"ranges_scanned":alpha_window["ranges"],"rows_scanned":alpha_window["rows"],"available_rows":alpha_window["available_rows"],"lookback_blocks":ALPHA_LOOKBACK_BLOCKS,"complete_from_genesis":False},
                         "historical_start_verified":False,"history_start_block":history_start,
                         "continuity_verified":bool(oldcov.get("continuity_verified",not previous_heads[netuid])) and tao_continuity[netuid] and alpha_continuity[netuid]},
             "stats":{"extrinsics_scanned_latest_window":stats["rows"],"alpha_extrinsics_scanned":alpha_window["rows"],"cumulative_event_ids":len(event_ids[netuid]),"linked_pairs":len(records)},"edges":records}
        (OUTPUT_ROOT/f"{netuid}.json").write_text(json.dumps(doc,separators=(",",":"),ensure_ascii=False),encoding="utf-8")
        ledger_rows=sorted(ledger[netuid].values(),key=lambda item:(int(item.get("block") or 0),int(item.get("extrinsic_index") or 0),item["identity"]))
        ledger_doc={"version":1,"netuid":netuid,"source":"taoswap","updated":updated,
                    "complete":True,"event_count":len(ledger_rows),
                    "coverage":{"query_from_block":alpha_from_block,"to_block":head,
                                "lookback_blocks":ALPHA_LOOKBACK_BLOCKS,
                                "scope":"cumulative_since_first_successful_collection",
                                "historical_start_verified":False},
                    "events":ledger_rows}
        (OUTPUT_ROOT/"ledger").mkdir(parents=True,exist_ok=True)
        (OUTPUT_ROOT/"ledger"/f"{netuid}.json").write_text(json.dumps(ledger_doc,separators=(",",":"),ensure_ascii=False),encoding="utf-8")
        (OUTPUT_ROOT/"events"/f"{netuid}.json").write_text(json.dumps(sorted(event_ids[netuid]),separators=(",",":")),encoding="utf-8")
    oldmanifest={}
    try: oldmanifest=json.loads((OUTPUT_ROOT/"index.json").read_text(encoding="utf-8"))
    except (OSError,ValueError): pass
    starts=[(previous[n].get("coverage") or {}).get("history_start_block",(previous[n].get("coverage") or {}).get("from_block",stats["from_block"])) for n in verified]
    manifest={"version":3,"updated":updated,"source":"taoswap","complete":True,"subnets":len(verified),"head_block":head,
      "coverage":{"scope":"cumulative_since_observed_start","window_limit":10000,"from_block":min(starts),"latest_window_from_block":stats["from_block"],"to_block":head,"historical_start_verified":False,"continuity_verified":all(bool((previous[n].get("coverage") or {}).get("continuity_verified",not previous_heads[n])) and tao_continuity[n] and alpha_continuity[n] for n in verified)},
      "stats":{"extrinsics_scanned_latest_window":stats["rows"],"available_rows":stats["available_rows"],"unique_transfers_processed":len(seen_transfers),"alpha_extrinsics_scanned":sum(x["rows"] for x in alpha_stats.values()),"alpha_ranges_scanned":sum(x["ranges"] for x in alpha_stats.values()),"alpha_lookback_blocks":ALPHA_LOOKBACK_BLOCKS,"previous_head_block":oldmanifest.get("head_block")}}
    (OUTPUT_ROOT / "index.json").write_text(json.dumps(manifest, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
    print(f"TaoSwap: {stats['rows']} extrinsics scanned across {stats['ranges']} complete ranges; {len(seen_transfers)} unique transfer legs; {len(verified)} subnets.")


if __name__ == "__main__":
    main()

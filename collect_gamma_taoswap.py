#!/usr/bin/env python3
"""Collect network-wide Gamma mint events from TaoSwap /events/ for TEST."""
import json, time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
import requests

BASE = "https://api.taoswap.org"
DATA = Path("public/data")
OUT = DATA / "gamma-flows.json"
PAGE_SIZE = 100
MAX_PAGES = 100
RETRIES = 6
DELAY = 0.18
RAO = 1_000_000_000

def request_json(session, url, params=None):
    for attempt in range(RETRIES):
        try:
            response = session.get(url, params=params, timeout=45)
            if response.status_code in (429, 503):
                time.sleep(min(45, float(response.headers.get("Retry-After", 2 ** attempt))))
                continue
            response.raise_for_status()
            payload = response.json()
            time.sleep(DELAY)
            return payload
        except (requests.RequestException, ValueError) as exc:
            if attempt == RETRIES - 1:
                raise RuntimeError(f"TaoSwap request failed: {exc}") from exc
            time.sleep(min(30, 2 ** attempt))
    raise RuntimeError("TaoSwap retries exhausted")

def block_detail(session, block):
    return request_json(session, f"{BASE}/blocks/{block}/")

def latest_block(session):
    payload = request_json(session, f"{BASE}/blocks/", {"page": 1, "page_size": 1})
    rows = payload.get("results") or {}
    if isinstance(rows, dict):
        block = max((int(k) for k in rows), default=0)
    else:
        block = int(rows[0]["id"]) if rows else 0
    if not block:
        raise RuntimeError("Cannot determine TaoSwap head block")
    return block

def cutoff_block(session, head, cutoff):
    head_time = datetime.fromisoformat(block_detail(session, head)["timestamp"].replace("Z", "+00:00"))
    lo, hi = 1, head
    while lo < hi:
        mid = (lo + hi) // 2
        stamp = datetime.fromisoformat(block_detail(session, mid)["timestamp"].replace("Z", "+00:00"))
        if stamp < cutoff:
            lo = mid + 1
        else:
            hi = mid
    return lo

def parse_data(value):
    if isinstance(value, str):
        value = json.loads(value)
    if not isinstance(value, dict):
        raise RuntimeError("Unexpected TaoSwap event data shape")
    return value

def fetch_range(session, method, lo, hi, depth=0):
    """Fetch a block interval; split it when TaoSwap's page-number cap is reached."""
    if lo > hi:
        return []
    collected = []
    for page in range(1, MAX_PAGES + 1):
        payload = request_json(session, f"{BASE}/events/", {
            "section": "SubtensorModule", "method": method,
            "from_block": lo, "to_block": hi, "page": page, "page_size": PAGE_SIZE
        })
        rows = payload.get("results")
        pagination = payload.get("pagination") or {}
        if not isinstance(rows, list):
            raise RuntimeError(f"Invalid TaoSwap events response for {method} blocks {lo}-{hi}")
        collected.extend(rows)
        if not pagination.get("has_next"):
            return collected
    if lo == hi or depth > 24:
        raise RuntimeError(f"Pagination cap remains for {method} in indivisible block range {lo}-{hi}")
    mid = (lo + hi) // 2
    return fetch_range(session, method, lo, mid, depth + 1) + fetch_range(session, method, mid + 1, hi, depth + 1)

def main():
    index = json.loads((DATA / "index.json").read_text(encoding="utf-8"))
    subnets = {int(row["netuid"]): str(row.get("name") or f"SN{row['netuid']}")
               for row in index.get("subnets", []) if int(row.get("netuid", -1)) >= 0}
    if not subnets:
        raise SystemExit("Subnet index is empty; refusing to publish Gamma flows")
    session = requests.Session()
    session.headers.update({"Accept": "application/json", "User-Agent": "BittenMaps-Gamma-Collector/2.0"})
    now = datetime.now(timezone.utc)
    head = latest_block(session)
    cutoffs = {d: cutoff_block(session, head, now - timedelta(days=d)) for d in (1, 7, 30)}
    edges, seen = {}, set()
    total_rows = 0
    coverage = {str(n): {"complete": True, "rows_scanned": 0, "gamma_events": 0,
                         "reached_cutoff": True, "pages_scanned": None} for n in subnets}
    methods = ("GammaMinted", "GammaEmissionMinted")
    for method in methods:
        rows = fetch_range(session, method, cutoffs[30], head)
        total_rows += len(rows)
        for row in rows:
            block, idx = int(row.get("block") or 0), int(row.get("idx") or 0)
            identity = (block, idx, method)
            if identity in seen:
                continue
            seen.add(identity)
            data = parse_data(row.get("data"))
            if method == "GammaMinted":
                target = int(data["netuid"])
                source_type, source = "tao", None
                kind = "mint"
                tao_paid = int(data.get("tao") or 0)
                tao_value = int(data.get("value") or 0)
            else:
                source, target = int(data["netuid"]), int(data["target"])
                source_type, kind = "subnet", "emission_mint"
                tao_paid = int(data.get("tao") or 0)
                tao_value = int(data.get("value") or 0)
            gamma = int(data.get("gamma") or 0)
            if target not in subnets or (source_type == "subnet" and source not in subnets):
                continue
            if tao_value <= 0 and tao_paid <= 0 and gamma <= 0:
                continue
            key = (source_type, source, target, kind)
            edge = edges.setdefault(key, {
                "source_type": source_type, "source_netuid": source, "target_netuid": target,
                "kind": kind, "events": 0, "tao_value_rao": 0, "tao_paid_rao": 0,
                "gamma_rao": 0, "first_time": None, "last_time": None,
                "accounts": set(), "first_block": block, "last_block": block,
                "windows": {w: {"events": 0, "tao_value_rao": 0, "tao_paid_rao": 0, "gamma_rao": 0}
                            for w in ("24h", "7d", "30d")}
            })
            edge["events"] += 1
            edge["tao_value_rao"] += max(0, tao_value)
            edge["tao_paid_rao"] += max(0, tao_paid)
            edge["gamma_rao"] += max(0, gamma)
            for w, days in (("24h", 1), ("7d", 7), ("30d", 30)):
                if block >= cutoffs[days]:
                    bucket = edge["windows"][w]
                    bucket["events"] += 1
                    bucket["tao_value_rao"] += max(0, tao_value)
                    bucket["tao_paid_rao"] += max(0, tao_paid)
                    bucket["gamma_rao"] += max(0, gamma)
            edge["first_block"] = min(edge["first_block"], block)
            edge["last_block"] = max(edge["last_block"], block)
            if data.get("coldkey"):
                edge["accounts"].add(data["coldkey"])
            coverage[str(target)]["rows_scanned"] += 1
            coverage[str(target)]["gamma_events"] += 1
    serialized = []
    for edge in edges.values():
        serialized.append({
            **{k: v for k, v in edge.items() if k != "accounts"},
            "accounts_count": len(edge["accounts"]),
            "tao_value": round(edge["tao_value_rao"] / RAO, 9),
            "tao_paid": round(edge["tao_paid_rao"] / RAO, 9),
            "gamma": round(edge["gamma_rao"] / RAO, 9),
            "windows": {w: {**b, "tao_value": round(b["tao_value_rao"] / RAO, 9),
                            "tao_paid": round(b["tao_paid_rao"] / RAO, 9),
                            "gamma": round(b["gamma_rao"] / RAO, 9)}
                        for w, b in edge["windows"].items()}
        })
    serialized.sort(key=lambda e: (-e["tao_value_rao"], e["source_type"], e["source_netuid"] or 0, e["target_netuid"]))
    snapshot = {
        "source": "taoswap", "complete": True, "updated_at": now.isoformat(),
        "window_days": 30, "cutoff": (now - timedelta(days=30)).isoformat(),
        "subnet_count": len(subnets), "subnets_complete": len(subnets),
        "rows_scanned": total_rows, "events_included": sum(e["events"] for e in serialized),
        "head_block": head, "cutoff_blocks": {str(k): v for k, v in cutoffs.items()},
        "coverage": coverage, "subnets": {str(k): v for k, v in subnets.items()},
        "edges": serialized, "units": {"tao_value": "TAO", "tao_paid": "TAO", "gamma": "Gamma"}
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    tmp = OUT.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(snapshot, ensure_ascii=False, separators=(",", ":"), allow_nan=False), encoding="utf-8")
    tmp.replace(OUT)
    print(f"Published {len(serialized)} Gamma edges from {snapshot['events_included']} events; "
          f"{len(subnets)}/{len(subnets)} subnet windows complete.", flush=True)

if __name__ == "__main__":
    main()

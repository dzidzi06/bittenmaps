#!/usr/bin/env python3
"""Collect verified TaoSwap Gamma mints for the BittenMaps TEST flow map (rolling windows).

Only chain-indexed mint and emission_mint events are included. No inferred
wallet-to-subnet attribution is made.
"""
import json
import os
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

API = "https://api.taoswap.org/v1/gamma/"
DATA = Path("public/data")
OUT = DATA / "gamma-flows.json"
PAGE_SIZE = 100
MAX_PAGES = 100
RETRIES = 6
DELAY = 0.22
WINDOW_DAYS = 30


def get_page(session, netuid, page):
    params = {"netuid": netuid, "page": page, "page_size": PAGE_SIZE}
    for attempt in range(RETRIES):
        try:
            response = session.get(API, params=params, timeout=45)
            if response.status_code in (429, 503):
                time.sleep(min(60, float(response.headers.get("Retry-After", 2 ** attempt))))
                continue
            response.raise_for_status()
            payload = response.json()
            if not isinstance(payload.get("results"), list) or not isinstance(payload.get("pagination"), dict):
                raise RuntimeError(f"Invalid TaoSwap Gamma response for subnet {netuid}")
            time.sleep(DELAY)
            return payload
        except (requests.RequestException, ValueError) as exc:
            if attempt + 1 == RETRIES:
                raise RuntimeError(f"TaoSwap Gamma request failed for subnet {netuid}: {exc}") from exc
            time.sleep(min(30, 2 ** attempt))
    raise RuntimeError(f"TaoSwap Gamma retries exhausted for subnet {netuid}")


def main():
    index = json.loads((DATA / "index.json").read_text(encoding="utf-8"))
    subnets = {int(row["netuid"]): str(row.get("name") or f"SN{row['netuid']}")
               for row in index.get("subnets", []) if int(row.get("netuid", -1)) > 0}
    if not subnets:
        raise SystemExit("Subnet index is empty; refusing to publish Gamma flows")

    cutoff = datetime.now(timezone.utc) - timedelta(days=WINDOW_DAYS)
    session = requests.Session()
    session.headers.update({"Accept": "application/json", "User-Agent": "BittenMaps-Gamma-Collector/1.0"})
    edges = {}
    seen = set()
    coverage = {}
    total_rows = 0
    accepted_rows = 0

    for target in sorted(subnets):
        page = 1
        reached_cutoff = False
        complete = False
        rows_for_subnet = 0
        oldest = None
        newest = None
        while page <= MAX_PAGES:
            payload = get_page(session, target, page)
            rows = payload["results"]
            pagination = payload["pagination"]
            total_rows += len(rows)
            if not rows:
                complete = True
                break
            for row in rows:
                timestamp = row.get("timestamp")
                try:
                    when = datetime.fromisoformat(str(timestamp).replace("Z", "+00:00"))
                    if when.tzinfo is None:
                        when = when.replace(tzinfo=timezone.utc)
                except (TypeError, ValueError):
                    continue
                oldest = when if oldest is None or when < oldest else oldest
                newest = when if newest is None or when > newest else newest
                if when < cutoff:
                    reached_cutoff = True
                    continue
                kind = row.get("kind")
                if kind not in ("mint", "emission_mint"):
                    continue
                target_netuid = int(row.get("netuid") or target)
                if target_netuid != target:
                    continue
                if kind == "mint":
                    source_type, source_netuid = "tao", None
                    tao_rao = int(row.get("tao_rao") or 0)
                    value_rao = tao_rao
                else:
                    source_netuid = row.get("source_netuid")
                    if source_netuid is None:
                        continue
                    source_netuid = int(source_netuid)
                    source_type = "subnet"
                    value_rao = int(row.get("value_rao") or 0)
                    tao_rao = 0
                gamma = int(row.get("gamma") or 0)
                if value_rao <= 0 and gamma <= 0:
                    continue
                identity = (int(row.get("block") or 0), int(row.get("event_idx") or 0), kind)
                if identity in seen:
                    continue
                seen.add(identity)
                key = (source_type, source_netuid, target_netuid, kind)
                edge = edges.setdefault(key, {
                    "source_type": source_type, "source_netuid": source_netuid,
                    "target_netuid": target_netuid, "kind": kind, "events": 0,
                    "tao_value_rao": 0, "tao_paid_rao": 0, "gamma_rao": 0,
                    "first_time": timestamp, "last_time": timestamp,
                    "accounts": set(), "first_block": int(row.get("block") or 0),
                    "last_block": int(row.get("block") or 0),
                    "windows": {
                        "24h": {"events": 0, "tao_value_rao": 0, "tao_paid_rao": 0, "gamma_rao": 0},
                        "7d": {"events": 0, "tao_value_rao": 0, "tao_paid_rao": 0, "gamma_rao": 0},
                        "30d": {"events": 0, "tao_value_rao": 0, "tao_paid_rao": 0, "gamma_rao": 0}
                    }
                })
                edge["events"] += 1
                edge["tao_value_rao"] += max(0, value_rao)
                edge["tao_paid_rao"] += max(0, tao_rao)
                edge["gamma_rao"] += max(0, gamma)
                age = datetime.now(timezone.utc) - when
                for window, days in (("24h", 1), ("7d", 7), ("30d", 30)):
                    if age <= timedelta(days=days):
                        bucket = edge["windows"][window]
                        bucket["events"] += 1
                        bucket["tao_value_rao"] += max(0, value_rao)
                        bucket["tao_paid_rao"] += max(0, tao_rao)
                        bucket["gamma_rao"] += max(0, gamma)
                if timestamp < edge["first_time"]:
                    edge["first_time"] = timestamp
                if timestamp > edge["last_time"]:
                    edge["last_time"] = timestamp
                if row.get("coldkey"):
                    edge["accounts"].add(row["coldkey"])
                block = int(row.get("block") or 0)
                edge["first_block"] = min(edge["first_block"], block)
                edge["last_block"] = max(edge["last_block"], block)
                rows_for_subnet += 1
                accepted_rows += 1
            if reached_cutoff or not pagination.get("has_next"):
                complete = True
                break
            if page >= MAX_PAGES:
                break
            page += 1
        coverage[str(target)] = {
            "complete": complete, "rows_scanned": rows_for_subnet,
            "gamma_events": rows_for_subnet,
            "oldest": oldest.isoformat() if oldest else None,
            "newest": newest.isoformat() if newest else None,
            "reached_cutoff": reached_cutoff,
            "pages_scanned": page
        }
        if not complete:
            print(f"WARNING: subnet {target} reached pagination cap before cutoff", flush=True)

    complete_count = sum(1 for item in coverage.values() if item["complete"])
    serialized = []
    for edge in edges.values():
        serialized.append({
            **{k: v for k, v in edge.items() if k != "accounts"},
            "accounts_count": len(edge["accounts"]),
            "tao_value": round(edge["tao_value_rao"] / 1e9, 9),
            "tao_paid": round(edge["tao_paid_rao"] / 1e9, 9),
            "gamma": round(edge["gamma_rao"] / 1e9, 9),
            "windows": {window: {
                **bucket,
                "tao_value": round(bucket["tao_value_rao"] / 1e9, 9),
                "tao_paid": round(bucket["tao_paid_rao"] / 1e9, 9),
                "gamma": round(bucket["gamma_rao"] / 1e9, 9)
            } for window, bucket in edge["windows"].items()}
        })
    serialized.sort(key=lambda e: (-e["tao_value_rao"], e["source_type"], e["source_netuid"] or 0, e["target_netuid"]))
    snapshot = {
        "source": "taoswap", "complete": complete_count == len(subnets),
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "window_days": WINDOW_DAYS, "cutoff": cutoff.isoformat(),
        "subnet_count": len(subnets), "subnets_complete": complete_count,
        "rows_scanned": total_rows, "events_included": accepted_rows,
        "coverage": coverage,
        "subnets": {str(k): v for k, v in subnets.items()},
        "edges": serialized,
        "units": {"tao_value": "TAO", "tao_paid": "TAO", "gamma": "Gamma"}
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    temporary = OUT.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(snapshot, ensure_ascii=False, separators=(",", ":"), allow_nan=False), encoding="utf-8")
    temporary.replace(OUT)
    print(f"Published {len(serialized)} Gamma edges from {accepted_rows} events; "
          f"{complete_count}/{len(subnets)} subnet windows complete.", flush=True)
    if complete_count != len(subnets):
        raise SystemExit("Gamma snapshot is partial; marked incomplete and not eligible for full-network claims.")


if __name__ == "__main__":
    main()

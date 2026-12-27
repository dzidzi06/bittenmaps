#!/usr/bin/env python3
"""Read-only TaoSwap API probe. Writes a small schema/sample report for TEST validation."""
import json
import os
import time
from pathlib import Path

import requests

BASE = "https://api.taoswap.org"
OUT = Path("taoswap-probe.json")


def main():
    report = {"base_url": BASE, "checked_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "checks": []}
    for label, params in [
        ("transfers", {"category": "transfers", "success": "true", "page": 1, "page_size": 5}),
        ("alpha_transfers", {"category": "transfers", "success": "true", "netuid": 1, "page": 1, "page_size": 5}),
    ]:
        response = requests.get(f"{BASE}/v2/extrinsics/", params=params, timeout=45)
        response.raise_for_status()
        payload = response.json()
        rows = payload.get("results")
        pagination = payload.get("pagination")
        if not isinstance(rows, list) or not isinstance(pagination, dict):
            raise RuntimeError(f"{label}: unexpected response envelope: {list(payload)[:20]}")
        report["checks"].append({
            "label": label,
            "http_status": response.status_code,
            "query": params,
            "top_level_keys": sorted(payload.keys()),
            "pagination": pagination,
            "row_count": len(rows),
            "sample_rows": rows[:3],
        })
    OUT.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False))
    print("TaoSwap read-only probe completed.")


if __name__ == "__main__":
    main()

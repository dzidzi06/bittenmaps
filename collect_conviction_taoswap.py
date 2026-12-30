import json
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

BASE = "https://api.taoswap.org"
OUT = Path("public/data/conviction-locks.json")
SESSION = requests.Session()
SESSION.headers.update({"Accept": "application/json", "User-Agent": "BittenMaps-Conviction-Collector/1.0"})


def get_json(path):
    last = None
    for attempt in range(8):
        try:
            response = SESSION.get(BASE + path, timeout=45)
            if response.status_code == 429 or response.status_code >= 500:
                time.sleep(min(30, 2 ** attempt))
                continue
            response.raise_for_status()
            return response.json()
        except requests.RequestException as exc:
            last = exc
            time.sleep(min(20, 2 ** attempt))
    raise RuntimeError(f"TaoSwap request failed: {path}: {last}")


def unwrap(payload):
    if isinstance(payload, dict):
        if isinstance(payload.get("results"), list):
            return payload["results"]
        if isinstance(payload.get("data"), list):
            return payload["data"]
        if isinstance(payload.get("result"), dict):
            result = payload["result"]
            if isinstance(result.get("results"), list):
                return result["results"]
            return result
    return payload


def main():
    listing = unwrap(get_json("/v2/subnets/"))
    if not isinstance(listing, list) or not listing:
        raise RuntimeError("TaoSwap subnet list is empty or has an unknown schema")

    targets = []
    for row in listing:
        if not isinstance(row, dict):
            continue
        try:
            netuid = int(row.get("id", row.get("netuid")))
        except (TypeError, ValueError):
            continue
        conviction = row.get("conviction") if isinstance(row.get("conviction"), dict) else {}
        total_locked = row.get("total_locked", conviction.get("total_locked", 0))
        if float(total_locked or 0) > 0:
            targets.append((netuid, row))

    print(f"TaoSwap subnet list rows: {len(listing)}; rows with positive total_locked: {len(targets)}")
    if listing:
        first = listing[0]
        print("First subnet keys:", sorted(first.keys()) if isinstance(first, dict) else type(first).__name__)
        print("First subnet lock fields:", {k: first.get(k) for k in ("id", "netuid", "total_locked", "conviction") if isinstance(first, dict) and k in first})
    if not targets:
        raise RuntimeError("TaoSwap list returned no positive total_locked subnets; inspect schema before accepting an empty snapshot")

    subnets = {}
    total_addresses = total_rows = truncated_total = 0
    total_perpetual = total_decaying = 0.0

    for index, (netuid, summary) in enumerate(targets, 1):
        detail = unwrap(get_json(f"/v2/subnets/{netuid}/"))
        conviction = detail.get("conviction") if isinstance(detail, dict) else None
        holders = conviction.get("holders") if isinstance(conviction, dict) else None
        if not isinstance(holders, list):
            raise RuntimeError(f"Subnet {netuid}: invalid detail response or missing conviction.holders[]; keys={sorted(conviction.keys()) if isinstance(conviction, dict) else type(conviction).__name__}")

        locks = {}
        truncated_hotkeys = []
        locker_rows = 0
        for holder in holders:
            if not isinstance(holder, dict):
                continue
            hotkey = holder.get("hotkey")
            lockers = holder.get("lockers") or []
            if holder.get("lockers_truncated") is True:
                truncated_hotkeys.append(hotkey or "unknown")
            count = holder.get("locker_count")
            if isinstance(count, int) and count > len(lockers) and holder.get("lockers_truncated") is not True:
                truncated_hotkeys.append(hotkey or "unknown")

            for locker in lockers:
                if not isinstance(locker, dict):
                    continue
                coldkey = locker.get("coldkey")
                if not isinstance(coldkey, str) or not coldkey:
                    continue
                perpetual = max(0.0, float(locker.get("locked_perpetual") or 0))
                decaying = max(0.0, float(locker.get("locked_decaying") or 0))
                if perpetual <= 0 and decaying <= 0:
                    continue
                entry = locks.setdefault(coldkey, {
                    "locked_alpha": 0.0, "perpetual_alpha": 0.0,
                    "decaying_alpha": 0.0, "hotkeys": []
                })
                entry["locked_alpha"] += perpetual + decaying
                entry["perpetual_alpha"] += perpetual
                entry["decaying_alpha"] += decaying
                if hotkey and hotkey not in entry["hotkeys"]:
                    entry["hotkeys"].append(hotkey)
                locker_rows += 1

        for entry in locks.values():
            for field in ("locked_alpha", "perpetual_alpha", "decaying_alpha"):
                entry[field] = round(entry[field], 9)
            entry["lock_type"] = (
                "mixed" if entry["perpetual_alpha"] > 0 and entry["decaying_alpha"] > 0
                else "perpetual" if entry["perpetual_alpha"] > 0 else "decaying"
            )

        owner = summary.get("owner") or detail.get("owner")
        owner_locked = locks.get(owner, {}).get("locked_alpha", 0.0) if owner else 0.0
        complete = not truncated_hotkeys
        subnets[str(netuid)] = {
            "netuid": netuid, "name": summary.get("name") or detail.get("name"),
            "owner": owner, "owner_locked_alpha": round(owner_locked, 9),
            "locks_by_coldkey": locks, "address_count": len(locks),
            "locker_rows": locker_rows, "truncated_hotkeys": truncated_hotkeys,
            "complete": complete, "as_of_block": conviction.get("as_of_block", summary.get("conviction", {}).get("as_of_block"))
        }
        total_addresses += len(locks)
        total_rows += locker_rows
        truncated_total += len(truncated_hotkeys)
        total_perpetual += sum(x["perpetual_alpha"] for x in locks.values())
        total_decaying += sum(x["decaying_alpha"] for x in locks.values())
        print(f"[{index}/{len(targets)}] subnet {netuid}: {len(locks)} coldkeys, {locker_rows} lock rows, truncated={len(truncated_hotkeys)}")
        time.sleep(0.25)

    output = {
        "source": "taoswap", "complete": truncated_total == 0,
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "subnet_count": len(subnets), "address_count": total_addresses,
        "locker_rows": total_rows, "perpetual_alpha": round(total_perpetual, 9),
        "decaying_alpha": round(total_decaying, 9), "truncated_hotkeys": truncated_total,
        "subnets": subnets
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(output, separators=(",", ":"), ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in output.items() if k != "subnets"}, ensure_ascii=False))
    if not output["complete"]:
        raise SystemExit("INCOMPLETE: TaoSwap truncated at least one hotkey's lockers; TaoStats must remain enabled.")


if __name__ == "__main__":
    main()

import json
import math
import os
import statistics
import time
from collections import defaultdict
from datetime import datetime, timezone

import bittensor as bt
from scalecodec.utils.ss58 import ss58_encode

MODULE = "SubtensorModule"
NETWORK = "archive"
PAGE = 200
RETRIES = 8
# Show at most 250 individual coldkeys; aggregate every remaining holder.
DISPLAY_HOLDERS = 250
REJECTED_MESSAGE = "Donnees ecartees : les totaux ne concordent pas."
EMPTY_MESSAGE = "Aucun stake trouve sur ce subnet."


def plain(x):
    return getattr(x, "value", x)


def address(x):
    x = plain(x)
    if isinstance(x, str) and not x.startswith("0x"):
        return x
    while isinstance(x, (list, tuple)) and len(x) == 1:
        x = x[0]
    if isinstance(x, (list, tuple)):
        x = bytes(x)
    return ss58_encode(x, 42)


def number(x):
    x = plain(x)
    if isinstance(x, dict):
        if "mantissa" in x:
            return int(plain(x["mantissa"])) * 10.0 ** int(plain(x["exponent"]))
        return int(plain(x["bits"])) / 2**64
    return float(x)


def serialize_holders(stakes):
    """Return a bounded detailed list and exact aggregate totals for remaining holders."""
    valid = [(a, float(s)) for a, s in stakes.items()
             if isinstance(a, str) and a and isinstance(s, (int, float))
             and math.isfinite(s) and s > 0]
    valid.sort(key=lambda item: item[1], reverse=True)
    total = sum(s for _, s in valid)
    if not math.isfinite(total) or total <= 0:
        return [], {"count": 0, "total_stake": 0.0, "other_count": 0,
                    "other_stake": 0.0, "top_holder_share": 0.0}

    visible = valid[:DISPLAY_HOLDERS]
    hidden = valid[DISPLAY_HOLDERS:]
    hidden_total = sum(s for _, s in hidden)
    holders = [
        {"address": a, "stake": round(s, 4) or s,
         "share": round(100 * s / total, 4)}
        for a, s in visible
    ]
    if hidden:
        holders.append({
            "address": "__OTHER_HOLDERS__",
            "kind": "aggregate",
            "label": "Autres détenteurs",
            "count": len(hidden),
            "stake": round(hidden_total, 4) or hidden_total,
            "share": round(100 * hidden_total / total, 4),
        })
    summary = {
        "count": len(valid),
        "total_stake": round(total, 4),
        "displayed_count": len(visible),
        "other_count": len(hidden),
        "other_stake": round(hidden_total, 4),
        "top_holder_share": round(100 * visible[0][1] / total, 4) if visible else 0.0,
    }
    return holders, summary


def main():
    subtensor = bt.Subtensor(network=NETWORK)
    block = subtensor.substrate.get_chain_head()
    block_number = subtensor.substrate.get_block_number(block)

    def read(name):
        nonlocal subtensor
        print(f"Lecture de {name}", flush=True)
        count = 0
        start = None
        failures = 0
        while True:
            try:
                result = subtensor.substrate.query_map(
                    MODULE, name, block_hash=block, page_size=PAGE, start_key=start
                )
                records = list(result.records)
            except Exception as error:
                failures += 1
                print(f"  erreur apres {count} lignes (essai {failures}): {error}", flush=True)
                if failures >= RETRIES:
                    raise
                time.sleep(min(60, 5 * failures))
                try:
                    subtensor = bt.Subtensor(network=NETWORK)
                except Exception as reconnect_error:
                    print(f"  reconnexion impossible: {reconnect_error}", flush=True)
                continue
            failures = 0
            for record in records:
                yield record
            count += len(records)
            if records and count % 10000 < PAGE:
                print(f"  {count} lignes...", flush=True)
            if len(records) < PAGE or result.last_key == start:
                break
            start = result.last_key
        print(f"  {count} lignes au total", flush=True)

    pool_alpha = {(address(k[0]), int(plain(k[1]))): number(v) for k, v in read("TotalHotkeyAlpha")}
    pool_shares = {}
    for k, v in read("TotalHotkeySharesV2"):
        n = number(v)
        if n:
            pool_shares[(address(k[0]), int(plain(k[1])))] = n

    pool_epoch = {(address(k[0]), int(plain(k[1]))): int(plain(v)) for k, v in read("AlphaSharePoolEpoch")}
    row_epoch = {}
    for k, v in read("AlphaShareEpoch"):
        row_epoch[(address(k[0]), address(k[1]), int(plain(k[2])))] = int(plain(v))

    stakes = defaultdict(lambda: defaultdict(float))
    for k, v in read("AlphaV2"):
        netuid = int(plain(k[2]))
        if netuid == 0:
            continue
        share = number(v)
        if not math.isfinite(share) or share <= 0:
            continue
        hotkey, coldkey = address(k[0]), address(k[1])
        pool = (hotkey, netuid)
        epoch = pool_epoch.get(pool, 0)
        if epoch and row_epoch.get((hotkey, coldkey, netuid), 0) != epoch:
            continue
        pool_share = pool_shares.get(pool)
        if pool_share and math.isfinite(pool_share) and pool_share > 0:
            stake = share / pool_share * pool_alpha.get(pool, 0) / 1e9
            if math.isfinite(stake) and stake > 0:
                stakes[netuid][coldkey] += stake

    expected = defaultdict(float)
    for (_, netuid), alpha in pool_alpha.items():
        expected[netuid] += alpha / 1e9

    names = {}
    for info in subtensor.get_all_metagraphs_info(block=block_number):
        if info is None or info.netuid == 0:
            continue
        name = info.name
        if isinstance(name, (bytes, list, tuple)):
            name = bytes(name).decode("utf-8", "replace")
        names[info.netuid] = str(name)

    coverage = {n: sum(stakes[n].values()) / expected[n] for n in names if expected[n] > 0}
    for netuid, c in sorted(coverage.items()):
        print(f"subnet {netuid}: couverture {100 * c:.1f} %")
    good = [n for n, c in coverage.items() if math.isfinite(c) and 0.95 <= c <= 1.05]
    if not coverage or len(good) < 0.9 * len(coverage):
        median = statistics.median(coverage.values()) if coverage else 0
        raise SystemExit(f"Controle echoue (mediane {median:.3f}) : donnees non enregistrees")

    os.makedirs("public/data", exist_ok=True)
    index = []
    for netuid in sorted(names):
        holders, summary = serialize_holders(stakes[netuid])
        rejected = netuid in coverage and netuid not in good
        if rejected:
            holders = []
            summary = {"count": 0, "total_stake": 0.0, "displayed_count": 0,
                       "other_count": 0, "other_stake": 0.0, "top_holder_share": 0.0}
        entry = {"netuid": netuid, "name": names[netuid], **summary}
        if rejected:
            entry["quality"] = "rejected"
            entry["empty"] = REJECTED_MESSAGE
        elif not holders:
            entry["quality"] = "empty"
            entry["empty"] = EMPTY_MESSAGE
        else:
            entry["quality"] = "verified"
        if "empty" in entry:
            print(f"subnet {netuid}: {entry['empty']}")
        with open(f"public/data/{netuid}.json", "w", encoding="utf-8") as f:
            json.dump(holders, f, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
        index.append(entry)

    # Index transversal des coldkeys : une entrée par portefeuille et par subnet
    # vérifié. Les fichiers sont séparés par premier caractère SS58 pour rester légers.
    import shutil
    coldkeys_dir = "public/data/coldkeys"
    if os.path.isdir(coldkeys_dir):
        shutil.rmtree(coldkeys_dir)
    os.makedirs(coldkeys_dir, exist_ok=True)
    shards = defaultdict(dict)
    for netuid in sorted(names):
        if netuid not in good:
            continue
        total = sum(stakes[netuid].values())
        if not math.isfinite(total) or total <= 0:
            continue
        for coldkey, stake in stakes[netuid].items():
            if not isinstance(stake, (int, float)) or not math.isfinite(stake) or stake <= 0:
                continue
            shards[coldkey[0]][coldkey] = shards[coldkey[0]].get(coldkey, [])
            shards[coldkey[0]][coldkey].append({
                "netuid": netuid,
                "name": names[netuid],
                "stake": round(stake, 4),
                "share": round(100 * stake / total, 4)
            })
    for prefix, wallets in shards.items():
        for records in wallets.values():
            records.sort(key=lambda item: item["stake"], reverse=True)
        with open(f"{coldkeys_dir}/{prefix}.json", "w", encoding="utf-8") as f:
            json.dump(wallets, f, separators=(",", ":"), ensure_ascii=False, allow_nan=False)

    with open("public/data/index.json", "w") as f:
        updated = datetime.now(timezone.utc).isoformat()
        json.dump({"version": 5, "updated": updated, "block": block_number, "subnets": index}, f, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    print(f"{len(index)} subnets enregistres ; {sum(len(w) for w in shards.values())} coldkeys indexees")


if __name__ == "__main__":
    main()

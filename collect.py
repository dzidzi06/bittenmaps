import json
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
DISPLAY_HOLDERS = 100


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

    # Taille de chaque pool (hotkey, subnet)
    pool_alpha = {(address(k[0]), int(plain(k[1]))): number(v) for k, v in read("TotalHotkeyAlpha")}
    pool_shares = {}
    for k, v in read("TotalHotkeySharesV2"):
        n = number(v)
        if n:
            pool_shares[(address(k[0]), int(plain(k[1])))] = n

    # Les lignes d'un pool ferme puis rouvert ne valent plus rien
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
        if not share:
            continue
        hotkey, coldkey = address(k[0]), address(k[1])
        pool = (hotkey, netuid)
        epoch = pool_epoch.get(pool, 0)
        if epoch and row_epoch.get((hotkey, coldkey, netuid), 0) != epoch:
            continue
        if pool_shares.get(pool):
            stakes[netuid][coldkey] += share / pool_shares[pool] * pool_alpha.get(pool, 0) / 1e9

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

    # Controle : la somme des portefeuilles doit correspondre au total des pools
    coverage = {n: sum(stakes[n].values()) / expected[n] for n in names if expected[n] > 0}
    for netuid, c in sorted(coverage.items()):
        print(f"subnet {netuid}: couverture {100 * c:.1f} %")
    good = [n for n, c in coverage.items() if 0.95 <= c <= 1.05]
    if not coverage or len(good) < 0.9 * len(coverage):
        median = statistics.median(coverage.values()) if coverage else 0
        raise SystemExit(f"Controle echoue (mediane {median:.3f}) : donnees non enregistrees")

    os.makedirs("public/data", exist_ok=True)
    index = []
    for netuid in sorted(names):
        ranked = sorted(
            ((a, s) for a, s in stakes[netuid].items() if s > 0),
            key=lambda item: item[1],
            reverse=True,
        )
        total = sum(stake for _, stake in ranked)
        count = len(ranked)
        visible = ranked[:DISPLAY_HOLDERS]
        hidden = ranked[DISPLAY_HOLDERS:]
        hidden_total = sum(stake for _, stake in hidden)

        holders = [
            {"address": addr, "stake": round(stake, 4), "share": round(100 * stake / total, 4)}
            for addr, stake in visible
        ]
        if hidden:
            holders.append({
                "address": "__OTHER_HOLDERS__",
                "kind": "aggregate",
                "label": "Autres détenteurs",
                "count": len(hidden),
                "stake": round(hidden_total, 4),
                "share": round(100 * hidden_total / total, 4),
            })

        entry = {
            "netuid": netuid,
            "name": names[netuid],
            "count": count,
            "total_stake": round(total, 4),
            "displayed_count": len(visible),
            "other_count": len(hidden),
            "other_stake": round(hidden_total, 4),
            "top_holder_share": round(100 * ranked[0][1] / total, 4) if total else 0,
        }
        if netuid in coverage and netuid not in good:
            holders = []
            entry["quality"] = "rejected"
            entry["empty"] = "Donnees ecartees : les totaux ne concordent pas."
        elif not holders:
            entry["quality"] = "empty"
            entry["empty"] = "Aucun stake trouve sur ce subnet."
        else:
            entry["quality"] = "verified"

        if entry.get("empty"):
            print(f"subnet {netuid}: {entry['empty']}")
        with open(f"public/data/{netuid}.json", "w", encoding="utf-8") as f:
            json.dump(holders, f, separators=(",", ":"), ensure_ascii=False)

        index.append(entry)

    with open("public/data/index.json", "w", encoding="utf-8") as f:
        updated = datetime.now(timezone.utc).isoformat()
        json.dump(
            {"version": 3, "updated": updated, "block": block_number, "subnets": index},
            f,
            separators=(",", ":"),
            ensure_ascii=False,
        )
    print(f"{len(index)} subnets enregistres ; {DISPLAY_HOLDERS} portefeuilles detailles maximum par subnet, solde agrege.")
    

if __name__ == "__main__":
    main()

import json
import os
import statistics
from collections import defaultdict
from datetime import datetime, timezone

import bittensor as bt
from scalecodec.utils.ss58 import ss58_encode

MODULE = "SubtensorModule"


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
    subtensor = bt.Subtensor(network="finney")
    substrate = subtensor.substrate
    block = substrate.get_chain_head()

    def read(name):
        print(f"Lecture de {name}", flush=True)
        count = 0
        for key, value in substrate.query_map(MODULE, name, block_hash=block, page_size=1000):
            count += 1
            yield key, value
        print(f"  {count} lignes", flush=True)

    # Taille de chaque pool (hotkey, subnet)
    pool_alpha = {(address(k[0]), int(plain(k[1]))): number(v) for k, v in read("TotalHotkeyAlpha")}
    pool_shares = {}
    for name in ("TotalHotkeyShares", "TotalHotkeySharesV2"):
        for k, v in read(name):
            n = number(v)
            if n:
                pool_shares[(address(k[0]), int(plain(k[1])))] = n

    # Les lignes d'un pool ferme puis rouvert ne valent plus rien
    pool_epoch = {(address(k[0]), int(plain(k[1]))): int(plain(v)) for k, v in read("AlphaSharePoolEpoch")}
    row_epoch = {}
    for k, v in read("AlphaShareEpoch"):
        row_epoch[(address(k[0]), address(k[1]), int(plain(k[2])))] = int(plain(v))

    shares = {}
    for name in ("Alpha", "AlphaV2"):
        for k, v in read(name):
            netuid = int(plain(k[2]))
            if netuid == 0:
                continue
            n = number(v)
            if n:
                shares[(address(k[0]), address(k[1]), netuid)] = n

    stakes = defaultdict(lambda: defaultdict(float))
    for (hotkey, coldkey, netuid), share in shares.items():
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
    for info in subtensor.get_all_metagraphs_info():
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
        total = sum(stakes[netuid].values())
        top = sorted(stakes[netuid].items(), key=lambda x: x[1], reverse=True)[:100]
        holders = [
            {"address": a, "stake": round(s, 4), "share": round(100 * s / total, 4)}
            for a, s in top
            if s > 0
        ]
        if netuid in coverage and netuid not in good:
            holders = []
        with open(f"public/data/{netuid}.json", "w") as f:
            json.dump(holders, f)
        index.append({"netuid": netuid, "name": names[netuid]})

    with open("public/data/index.json", "w") as f:
        json.dump({"version": 2, "updated": datetime.now(timezone.utc).isoformat(), "subnets": index}, f)
    print(f"{len(index)} subnets enregistres")


if __name__ == "__main__":
    main()

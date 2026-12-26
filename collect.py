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
        total = sum(stakes[netuid].values())
        ranked = sorted(stakes[netuid].items(), key=lambda x: x[1], reverse=True)
        # Publier tous les coldkeys avec un stake positif, pas uniquement le top 100.
        # Les payloads restent petits a l'echelle de la collecte actuelle; le navigateur
        # construit une seule carte par subnet et ne telecharge que le fichier selectionne.
        holders = [
            {"address": a, "stake": round(s, 4) or s, "share": round(100 * s / total, 4)}
            for a, s in ranked
            if s > 0
        ]
        entry = {"netuid": netuid, "name": names[netuid], "count": len(holders)}
        if netuid in coverage and netuid not in good:
            holders = []
            entry["empty"] = "Donnees ecartees : les totaux ne concordent pas."
        elif not holders:
            entry["empty"] = "Aucun stake trouve sur ce subnet."
        if "empty" in entry:
            print(f"subnet {netuid}: {entry['empty']}")
        with open(f"public/data/{netuid}.json", "w") as f:
            json.dump(holders, f, separators=(",", ":"))
        index.append(entry)

    with open("public/data/index.json", "w") as f:
        updated = datetime.now(timezone.utc).isoformat()
        json.dump({"version": 3, "updated": updated, "block": block_number, "subnets": index}, f, separators=(",", ":"))
    print(f"{len(index)} subnets enregistres")


if __name__ == "__main__":
    main()

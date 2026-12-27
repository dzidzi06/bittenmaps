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
REJECTED_MESSAGE = "Donnees ecartees : les totaux ne concordent pas."
EMPTY_MESSAGE = "Aucun alpha attendu dans les pools observes ; absence de stake a confirmer."


def plain(x):
    return getattr(x, "value", x)


def address(x):
    x = plain(x)
    if isinstance(x, str):
        if not x.startswith("0x"):
            return x
        x = bytes.fromhex(x[2:])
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


def stake_diagnostic(expected_alpha, observed_alpha, rejected=False):
    """Describe per-subnet coverage without confusing missing totals with zero stake."""
    expected_alpha = float(expected_alpha)
    observed_alpha = float(observed_alpha)
    coverage = (100.0 * observed_alpha / expected_alpha) if expected_alpha > 0 else None
    if expected_alpha <= 0:
        return {
            "status": "no_expected_alpha",
            "expected_alpha": round(expected_alpha, 4),
            "observed_alpha": round(observed_alpha, 4),
            "coverage_percent": None,
            "message": "Aucun alpha attendu dans les pools observes ; absence de stake non confirmee.",
        }
    if rejected:
        return {
            "status": "coverage_rejected",
            "expected_alpha": round(expected_alpha, 4),
            "observed_alpha": round(observed_alpha, 4),
            "coverage_percent": round(coverage, 2),
            "message": "Couverture des stakes insuffisante ; donnees non fiables.",
        }
    return {
        "status": "verified",
        "expected_alpha": round(expected_alpha, 4),
        "observed_alpha": round(observed_alpha, 4),
        "coverage_percent": round(coverage, 2),
        "message": "Totaux des stakes controles.",
    }


def serialize_holders(stakes):
    """Serialize every valid coldkey individually; no synthetic aggregate holder."""
    valid = [(a, float(s)) for a, s in stakes.items()
             if isinstance(a, str) and a and isinstance(s, (int, float))
             and math.isfinite(s) and s > 0]
    valid.sort(key=lambda item: item[1], reverse=True)
    total = sum(s for _, s in valid)
    if not math.isfinite(total) or total <= 0:
        return [], {"count": 0, "total_stake": 0.0, "displayed_count": 0,
                    "other_count": 0, "other_stake": 0.0, "top_holder_share": 0.0}
    holders = [
        {"address": a, "stake": round(stake, 4) or stake,
         "share": round(100 * stake / total, 4)}
        for a, stake in valid
    ]
    summary = {
        "count": len(valid),
        "total_stake": round(total, 4),
        "displayed_count": len(valid),
        "other_count": 0,
        "other_stake": 0.0,
        "top_holder_share": round(100 * valid[0][1] / total, 4),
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

    subnet_owners = {}
    for netuid in sorted(names):
        try:
            owner_value = subtensor.substrate.query(
                MODULE, "SubnetOwner", [netuid], block_hash=block
            )
            owner_value = plain(owner_value)
            if owner_value:
                raw_owner = owner_value.hex() if isinstance(owner_value, (bytes, bytearray)) else str(owner_value)
                if raw_owner.lower() not in ("0x" + "00" * 32, "00" * 32):
                    owner_address = address(owner_value)
                    if owner_address:
                        subnet_owners[netuid] = owner_address
        except Exception as error:
            print(f"  owner subnet {netuid} indisponible: {error}", flush=True)

    coverage = {n: sum(stakes[n].values()) / expected[n] for n in names if expected[n] > 0}
    for netuid, c in sorted(coverage.items()):
        print(f"subnet {netuid}: couverture {100 * c:.1f} %")
    good = [n for n, c in coverage.items() if math.isfinite(c) and 0.95 <= c <= 1.05]
    if not coverage or len(good) < 0.9 * len(coverage):
        median = statistics.median(coverage.values()) if coverage else 0
        raise SystemExit(f"Controle echoue (mediane {median:.3f}) : donnees non enregistrees")

    os.makedirs("public/data", exist_ok=True)
    index = []
    wallet_index = defaultdict(list)
    for netuid in sorted(names):
        holders, summary = serialize_holders(stakes[netuid])
        rejected = netuid in coverage and netuid not in good
        if rejected:
            holders = []
            summary = {"count": 0, "total_stake": 0.0, "displayed_count": 0,
                       "other_count": 0, "other_stake": 0.0, "top_holder_share": 0.0}
        expected_alpha = float(expected.get(netuid, 0.0))
        observed_alpha = float(sum(stakes[netuid].values()))
        diagnostic = stake_diagnostic(expected_alpha, observed_alpha, rejected)
        entry = {"netuid": netuid, "name": names[netuid], **summary, "diagnostic": diagnostic}
        if netuid in subnet_owners:
            entry["owner"] = subnet_owners[netuid]
            for holder in holders:
                if holder["address"] == subnet_owners[netuid]:
                    holder["is_owner"] = True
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
        if entry["quality"] == "verified":
            for holder in holders:
                if holder.get("kind") != "aggregate":
                    wallet_index[holder["address"]].append({
                        "netuid": netuid,
                        "name": names[netuid],
                        "stake": holder["stake"],
                        "share": holder["share"],
                    })
        with open(f"public/data/{netuid}.json", "w", encoding="utf-8") as f:
            json.dump(holders, f, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
        index.append(entry)

    with open("public/data/index.json", "w") as f:
        updated = datetime.now(timezone.utc).isoformat()
        json.dump({"version": 5, "updated": updated, "block": block_number, "subnets": index}, f, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    wallet_shards = defaultdict(dict)
    for coldkey, entries in wallet_index.items():
        wallet_shards[coldkey[:2]][coldkey] = entries
    if os.path.exists("public/data/wallet-index.json"):
        os.remove("public/data/wallet-index.json")
    shard_dir = "public/data/wallet-index"
    os.makedirs(shard_dir, exist_ok=True)
    for filename in os.listdir(shard_dir):
        if filename.endswith(".json"):
            os.remove(os.path.join(shard_dir, filename))
    for prefix, shard in wallet_shards.items():
        with open(os.path.join(shard_dir, prefix + ".json"), "w", encoding="utf-8") as f:
            json.dump(shard, f, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    print(f"{len(index)} subnets enregistres ; {len(wallet_index)} adresses indexees dans {len(wallet_shards)} fragments")


if __name__ == "__main__":
    main()

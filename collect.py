import json
import os
from collections import defaultdict
from datetime import datetime, timezone

import bittensor as bt


def main():
    subtensor = bt.Subtensor(network="finney")
    infos = subtensor.get_all_metagraphs_info()
    if not infos:
        raise SystemExit("Aucune donnee recue")

    os.makedirs("public/data", exist_ok=True)
    index = []
    for info in infos:
        if info is None or info.netuid == 0:
            continue
        stakes = defaultdict(float)
        for coldkey, stake in zip(info.coldkeys, info.alpha_stake):
            stakes[str(coldkey)] += float(getattr(stake, "tao", stake))
        total = sum(stakes.values())
        top = sorted(stakes.items(), key=lambda x: x[1], reverse=True)[:100]
        holders = [
            {"address": a, "stake": round(s, 4), "share": round(100 * s / total, 4)}
            for a, s in top
            if s > 0
        ]
        with open(f"public/data/{info.netuid}.json", "w") as f:
            json.dump(holders, f)
        name = info.name
        if isinstance(name, (bytes, list, tuple)):
            name = bytes(name).decode("utf-8", "replace")
        index.append({"netuid": info.netuid, "name": str(name)})

    with open("public/data/index.json", "w") as f:
        json.dump({"updated": datetime.now(timezone.utc).isoformat(), "subnets": index}, f)
    print(f"{len(index)} subnets enregistres")


if __name__ == "__main__":
    main()

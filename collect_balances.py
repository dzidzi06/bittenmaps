"""Read native TAO balances for known coldkeys at one finalized chain snapshot.

This module intentionally does not calculate Root stake or Alpha positions.
Those are separate accounting components and must not be inferred from native
System.Account balances.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Iterable

RAO_PER_TAO = 1_000_000_000
DEFAULT_BATCH_SIZE = 100


def _plain(value: Any) -> Any:
    """Unwrap SCALE objects while remaining compatible with plain test values."""
    return getattr(value, "value", value)


def _account_data(account_info: Any) -> dict:
    info = _plain(account_info)
    if not isinstance(info, dict):
        raise ValueError("System.Account returned an unexpected decoded value")
    data = _plain(info.get("data"))
    if not isinstance(data, dict):
        raise ValueError("System.Account.data is missing or invalid")
    return data


def fetch_native_balances(substrate: Any, addresses: Iterable[str], block_hash: str,
                          batch_size: int = DEFAULT_BATCH_SIZE) -> dict:
    """Fetch free/reserved TAO for each address at exactly block_hash.

    A successful query_multi response may omit keys with no stored account.
    Such keys represent the chain's default AccountInfo (zero native balance).
    An RPC/decode failure raises instead of fabricating zeroes.
    """
    unique = sorted({str(a).strip() for a in addresses if str(a).strip()})
    if not block_hash:
        raise ValueError("A fixed block_hash is required for a coherent snapshot")
    if batch_size < 1:
        raise ValueError("batch_size must be positive")

    balances = {}
    for offset in range(0, len(unique), batch_size):
        batch = unique[offset:offset + batch_size]
        keys = [
            substrate.create_storage_key("System", "Account", [address])
            for address in batch
        ]
        key_to_address = {key.to_hex(): address for key, address in zip(keys, batch)}
        response = substrate.query_multi(keys, block_hash=block_hash)
        returned = {}
        for storage_key, scale_value in response:
            key_hex = storage_key.to_hex()
            address = key_to_address.get(key_hex)
            if address is None:
                raise ValueError("query_multi returned an unrequested storage key")
            data = _account_data(scale_value)
            free = int(_plain(data.get("free", 0)))
            reserved = int(_plain(data.get("reserved", 0)))
            if free < 0 or reserved < 0:
                raise ValueError("Negative native balance returned by chain")
            returned[address] = {"free_rao": free, "reserved_rao": reserved}

        # query_multi succeeded for every requested key. Missing storage entries
        # are the chain default AccountInfo, i.e. confirmed zero native balance.
        for address in batch:
            balances[address] = returned.get(
                address, {"free_rao": 0, "reserved_rao": 0}
            )

    return {
        "source": "subtensor:System.Account",
        "block_hash": block_hash,
        "unit": "rao",
        "rao_per_tao": RAO_PER_TAO,
        "updated": datetime.now(timezone.utc).isoformat(),
        "coverage": {
            "requested": len(unique),
            "received": len(balances),
            "complete": len(balances) == len(unique),
        },
        "accounts": balances,
    }


def _load_known_addresses(data_root: str = "public/data") -> set[str]:
    """Collect all current holders and observed transfer counterparties."""
    import json
    import os

    addresses: set[str] = set()
    holder_root = os.path.join(data_root, "holder-addresses")
    if os.path.isdir(holder_root):
        for filename in os.listdir(holder_root):
            if not filename.endswith(".json"):
                continue
            with open(os.path.join(holder_root, filename), encoding="utf-8") as handle:
                rows = json.load(handle)
            if isinstance(rows, list):
                addresses.update(str(row) for row in rows if isinstance(row, str) and row)

    transfer_root = os.path.join(data_root, "transfers")
    if os.path.isdir(transfer_root):
        for filename in os.listdir(transfer_root):
            if not filename.endswith(".json") or filename == "index.json":
                continue
            with open(os.path.join(transfer_root, filename), encoding="utf-8") as handle:
                payload = json.load(handle)
            if not isinstance(payload, dict) or not isinstance(payload.get("edges"), list):
                continue
            for edge in payload["edges"]:
                if isinstance(edge, dict):
                    for field in ("from", "to"):
                        value = edge.get(field)
                        if isinstance(value, str) and value:
                            addresses.add(value)
    return addresses


def main() -> None:
    import json
    import os
    import bittensor as bt

    data_root = "public/data"
    alpha_root = os.path.join(data_root, "alpha-holdings")
    if not os.path.isdir(alpha_root):
        raise SystemExit("Alpha snapshots missing; run collect.py first")

    # All subnet Alpha files must refer to the same chain snapshot.
    alpha_files = [
        os.path.join(alpha_root, name)
        for name in os.listdir(alpha_root) if name.endswith(".json")
    ]
    if not alpha_files:
        raise SystemExit("No Alpha snapshots found")
    snapshots = []
    for path in alpha_files:
        with open(path, encoding="utf-8") as handle:
            snapshots.append(json.load(handle))
    block_hashes = {item.get("block_hash") for item in snapshots}
    if len(block_hashes) != 1 or not next(iter(block_hashes)):
        raise SystemExit("Alpha snapshots do not share one verified block hash")
    block_hash = next(iter(block_hashes))

    addresses = _load_known_addresses(data_root)
    # Root-only holders may not appear in any subnet Alpha holder list.
    root_path = os.path.join(data_root, "root-holdings.json")
    with open(root_path, encoding="utf-8") as handle:
        root_snapshot = json.load(handle)
    if root_snapshot.get("block_hash") != block_hash:
        raise SystemExit("Root and Alpha snapshots use different blocks")
    root_accounts = root_snapshot.get("accounts")
    if not isinstance(root_accounts, dict):
        raise SystemExit("Root account snapshot is invalid")
    addresses.update(a for a in root_accounts if isinstance(a, str) and a)
    # Include every exact Alpha holder, not only the Top-1,000 display list.
    for snapshot in snapshots:
        accounts = snapshot.get("accounts")
        if isinstance(accounts, dict):
            addresses.update(a for a in accounts if isinstance(a, str) and a)

    subtensor = bt.Subtensor(network="archive")
    native = fetch_native_balances(
        subtensor.substrate, addresses, block_hash=block_hash
    )
    native["block"] = snapshots[0].get("block")
    native["alpha_snapshot_count"] = len(snapshots)
    native["coverage"]["address_sources"] = [
        "holder-addresses", "transfer-counterparties", "all-alpha-holders"
    ]

    output = os.path.join(data_root, "balances-native.json")
    temporary = output + ".tmp"
    with open(temporary, "w", encoding="utf-8") as handle:
        json.dump(native, handle, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    os.replace(temporary, output)
    print(
        f"Native balances written: {native['coverage']['received']} / "
        f"{native['coverage']['requested']} addresses at block {native['block']}"
    )


if __name__ == "__main__":
    main()

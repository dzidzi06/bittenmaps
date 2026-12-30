"""Read native TAO balances for known coldkeys at one finalized chain snapshot.

This module intentionally does not calculate Root stake or Alpha positions.
Those are separate accounting components and must not be inferred from native
System.Account balances.
"""
from __future__ import annotations

from datetime import datetime, timezone
import time
from typing import Any, Iterable

RAO_PER_TAO = 1_000_000_000
DEFAULT_BATCH_SIZE = 25
MAX_BATCH_RETRIES = 4
RETRY_BASE_SECONDS = 2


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

    def read_batch(batch: list[str], depth: int = 0) -> None:
        """Retry transient RPC failures, then split oversized/problematic batches."""
        keys = [
            substrate.create_storage_key("System", "Account", [account])
            for account in batch
        ]
        key_to_address = {key.to_hex(): account for key, account in zip(keys, batch)}
        last_error = None
        for attempt in range(MAX_BATCH_RETRIES):
            try:
                response = substrate.query_multi(keys, block_hash=block_hash)
                returned = {}
                for storage_key, scale_value in response:
                    account = key_to_address.get(storage_key.to_hex())
                    if account is None:
                        raise ValueError("query_multi returned an unrequested storage key")
                    data = _account_data(scale_value)
                    free = int(_plain(data.get("free", 0)))
                    reserved = int(_plain(data.get("reserved", 0)))
                    if free < 0 or reserved < 0:
                        raise ValueError("Negative native balance returned by chain")
                    returned[account] = {"free_rao": free, "reserved_rao": reserved}
                # Only a successful query can establish that omitted keys are zero.
                for account in batch:
                    balances[account] = returned.get(
                        account, {"free_rao": 0, "reserved_rao": 0}
                    )
                return
            except (ValueError, TypeError, KeyError):
                # Decode/schema errors are not transient RPC errors: never hide them.
                raise
            except Exception as error:
                last_error = error
                if attempt + 1 < MAX_BATCH_RETRIES:
                    delay = min(30, RETRY_BASE_SECONDS * (2 ** attempt))
                    print(
                        f"RPC native TAO: lot {len(batch)}, tentative "
                        f"{attempt + 1}/{MAX_BATCH_RETRIES}; nouvel essai dans {delay}s: {error}",
                        flush=True,
                    )
                    time.sleep(delay)

        # A large query_multi can fail while smaller requests still work.
        # Split recursively, preserving the exact same block hash.
        if len(batch) > 1:
            midpoint = len(batch) // 2
            print(
                f"RPC native TAO: division du lot {len(batch)} en "
                f"{len(batch[:midpoint])}+{len(batch[midpoint:])}",
                flush=True,
            )
            read_batch(batch[:midpoint], depth + 1)
            read_batch(batch[midpoint:], depth + 1)
            return
        raise RuntimeError(
            f"Native TAO RPC failed for one address after {MAX_BATCH_RETRIES} attempts: "
            f"{last_error}"
        ) from last_error

    total_batches = (len(unique) + batch_size - 1) // batch_size
    for offset in range(0, len(unique), batch_size):
        batch = unique[offset:offset + batch_size]
        read_batch(batch)
        completed = min(offset + len(batch), len(unique))
        if completed == len(unique) or (offset // batch_size + 1) % 20 == 0:
            print(
                f"Native TAO balances: {completed}/{len(unique)} addresses "
                f"({offset // batch_size + 1}/{total_batches} base batches)",
                flush=True,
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
    from concurrent.futures import ThreadPoolExecutor, as_completed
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

    ordered_addresses = sorted(addresses)
    worker_count = max(1, min(
        int(os.environ.get("NATIVE_TAO_WORKERS", "4")),
        len(ordered_addresses) or 1
    ))
    shards = [ordered_addresses[i::worker_count] for i in range(worker_count)]
    print(
        f"Native TAO collection: {len(ordered_addresses)} addresses, "
        f"{worker_count} parallel RPC workers, fixed block {block_hash}",
        flush=True,
    )

    def collect_shard(index: int, shard: list[str]) -> dict:
        # Each worker owns a separate Subtensor/RPC client; no shared connection
        # is used across threads. All workers query the exact same finalized hash.
        client = bt.Subtensor(network="archive")
        print(
            f"Native TAO worker {index + 1}/{worker_count}: "
            f"{len(shard)} addresses",
            flush=True,
        )
        result = fetch_native_balances(
            client.substrate, shard, block_hash=block_hash
        )
        return result["accounts"]

    accounts = {}
    with ThreadPoolExecutor(max_workers=worker_count) as executor:
        futures = {
            executor.submit(collect_shard, index, shard): index
            for index, shard in enumerate(shards) if shard
        }
        for future in as_completed(futures):
            shard_accounts = future.result()
            overlap = accounts.keys() & shard_accounts.keys()
            if overlap:
                raise RuntimeError("Duplicate addresses returned across TAO shards")
            accounts.update(shard_accounts)
            print(
                f"Native TAO progress: {len(accounts)}/{len(ordered_addresses)} "
                f"addresses completed",
                flush=True,
            )

    if len(accounts) != len(ordered_addresses):
        raise RuntimeError(
            f"Native TAO coverage incomplete: {len(accounts)}/{len(ordered_addresses)}"
        )

    native = {
        "source": "subtensor:System.Account",
        "block_hash": block_hash,
        "unit": "rao",
        "rao_per_tao": RAO_PER_TAO,
        "updated": datetime.now(timezone.utc).isoformat(),
        "coverage": {
            "requested": len(ordered_addresses),
            "received": len(accounts),
            "complete": True,
            "address_sources": [
                "holder-addresses", "transfer-counterparties", "all-alpha-holders"
            ],
            "parallel_workers": worker_count,
        },
        "accounts": accounts,
        "block": snapshots[0].get("block"),
        "alpha_snapshot_count": len(snapshots),
    }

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

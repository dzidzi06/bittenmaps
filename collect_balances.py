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

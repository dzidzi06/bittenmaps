import unittest

from collect_balances import fetch_native_balances, RAO_PER_TAO


class FakeKey:
    def __init__(self, address):
        self.address = address

    def to_hex(self):
        return "key:" + self.address


class FakeScale:
    def __init__(self, value):
        self.value = value


class FakeSubstrate:
    def __init__(self, rows=None, fail=False):
        self.rows = rows or {}
        self.fail = fail
        self.calls = []

    def create_storage_key(self, module, item, params):
        assert (module, item) == ("System", "Account")
        return FakeKey(params[0])

    def query_multi(self, keys, block_hash=None):
        self.calls.append((list(keys), block_hash))
        if self.fail:
            raise RuntimeError("RPC unavailable")
        result = []
        for key in keys:
            if key.address in self.rows:
                result.append((key, FakeScale({"data": FakeScale(self.rows[key.address])})))
        return result


class NativeBalanceTests(unittest.TestCase):
    def test_reads_free_and_reserved_at_one_snapshot(self):
        substrate = FakeSubstrate({
            "wallet-a": {"free": 2_500_000_000, "reserved": 300_000_000}
        })
        result = fetch_native_balances(substrate, ["wallet-a"], "0xblock")
        self.assertEqual(result["accounts"]["wallet-a"], {
            "free_rao": 2_500_000_000, "reserved_rao": 300_000_000
        })
        self.assertEqual(substrate.calls[0][1], "0xblock")
        self.assertEqual(RAO_PER_TAO, 1_000_000_000)
        self.assertTrue(result["coverage"]["complete"])

    def test_successfully_absent_storage_key_is_confirmed_zero(self):
        result = fetch_native_balances(FakeSubstrate(), ["never-funded"], "0xblock")
        self.assertEqual(result["accounts"]["never-funded"], {
            "free_rao": 0, "reserved_rao": 0
        })

    def test_rpc_failure_raises_instead_of_reporting_zero(self):
        with self.assertRaisesRegex(RuntimeError, "RPC unavailable"):
            fetch_native_balances(FakeSubstrate(fail=True), ["wallet"], "0xblock")

    def test_deduplicates_and_batches_addresses(self):
        substrate = FakeSubstrate()
        result = fetch_native_balances(
            substrate, ["b", "a", "a", "c"], "0xblock", batch_size=2
        )
        self.assertEqual(list(result["accounts"]), ["a", "b", "c"])
        self.assertEqual([len(call[0]) for call in substrate.calls], [2, 1])
        self.assertTrue(all(call[1] == "0xblock" for call in substrate.calls))

    def test_requires_fixed_block_hash(self):
        with self.assertRaisesRegex(ValueError, "block_hash"):
            fetch_native_balances(FakeSubstrate(), ["wallet"], "")


if __name__ == "__main__":
    unittest.main()

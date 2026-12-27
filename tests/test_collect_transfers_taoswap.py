import unittest
from collect_transfers_taoswap import normalized_transfer, transfer_legs, add_edge


class TaoSwapNormalizationTests(unittest.TestCase):
    def test_tao_transfer(self):
        row = {"block": 10, "idx": 2, "hash": "0xabc", "timestamp": "t", "signer": "A",
               "module": "Balances", "call": "transfer_keep_alive", "success": True,
               "params": {"from": "A", "to": "B", "amount_rao": 123}}
        leg, idx = next((x, i) for x, i in [(row, -1)])
        transfer = normalized_transfer(row, leg, idx)
        self.assertEqual((transfer["from"], transfer["to"], transfer["asset"]), ("A", "B", "tao"))
        self.assertEqual(transfer["amount_rao"], 123)

    def test_alpha_transfer(self):
        row = {"block": 11, "idx": 4, "hash": "0xdef", "timestamp": "t", "signer": "A"}
        leg = {"module": "SubtensorModule", "call": "transfer_stake", "success": True,
               "params": {"from": "A", "to": "B", "origin_netuid": 1, "destination_netuid": 3, "amount_rao": 99}}
        transfer = normalized_transfer(row, leg, -1)
        self.assertEqual(transfer["asset"], "alpha")
        self.assertEqual(transfer["netuids"], {1, 3})

    def test_batch_uses_successful_transfer_subcalls_only(self):
        row = {"module": "Utility", "call": "batch_all", "sub_calls": [
            {"idx": 0, "module": "SubtensorModule", "call": "transfer_stake", "success": True,
             "params": {"from": "A", "to": "B", "origin_netuid": 1}},
            {"idx": 1, "module": "Balances", "call": "transfer_keep_alive", "success": False,
             "params": {"from": "A", "to": "C"}},
        ]}
        legs = list(transfer_legs(row))
        self.assertEqual(len(legs), 1)
        self.assertEqual(legs[0][1], 0)
        transfer = normalized_transfer({"block": 12, "idx": 8, "hash": "0x123"}, *legs[0])
        self.assertEqual(transfer["to"], "B")

    def test_duplicate_extrinsic_leg_not_counted_twice(self):
        edges = {}
        row = {"block": 1, "idx": 1, "hash": "0x1", "timestamp": "t"}
        leg = {"module": "Balances", "call": "transfer_keep_alive",
               "params": {"from": "A", "to": "B", "amount_rao": 1}}
        transfer = normalized_transfer(row, leg, -1)
        add_edge(edges, 1, transfer)
        add_edge(edges, 1, transfer)
        self.assertEqual(edges[1][("A", "B")]["transfer_count"], 1)


if __name__ == "__main__":
    unittest.main()

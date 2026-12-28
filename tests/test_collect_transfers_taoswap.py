import unittest
from collect_transfers_taoswap import normalized_transfer, transfer_legs, add_edge, merge_edge_history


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

    def test_rejects_non_transfer_subcalls(self):
        row = {"block": 12, "idx": 8, "hash": "0x123"}
        leg = {"module": "Balances", "call": "set_identity", "success": True,
               "params": {"from": "A", "to": "B"}}
        self.assertIsNone(normalized_transfer(row, leg, -1))

    def test_duplicate_extrinsic_leg_not_counted_twice(self):
        edges = {}
        row = {"block": 1, "idx": 1, "hash": "0x1", "timestamp": "t"}
        leg = {"module": "Balances", "call": "transfer_keep_alive",
               "params": {"from": "A", "to": "B", "amount_rao": 1}}
        transfer = normalized_transfer(row, leg, -1)
        add_edge(edges, 1, transfer)
        add_edge(edges, 1, transfer)
        self.assertEqual(edges[1][("A", "B")]["transfer_count"], 1)

    def test_cumulative_edge_merge_combines_asset_counts_and_bounds(self):
        old=[{"from":"A","to":"B","transfer_count":3,"assets":["tao"],"first_block":2,"last_block":5,"first_time":"t2","last_time":"t5"}]
        delta=[{"from":"B","to":"A","transfer_count":2,"assets":["alpha"],"first_block":8,"last_block":9,"first_time":"t8","last_time":"t9"}]
        merged=merge_edge_history(old,delta)
        self.assertEqual(len(merged),1);self.assertEqual(merged[0]["transfer_count"],5)
        self.assertEqual(merged[0]["assets"],["alpha","tao"])
        self.assertEqual((merged[0]["first_block"],merged[0]["last_block"]),(2,9))

    def test_cumulative_edge_merge_keeps_history_on_empty_delta(self):
        old=[{"from":"A","to":"B","transfer_count":4,"assets":["tao"],"first_block":1,"last_block":3}]
        self.assertEqual(merge_edge_history(old,[])[0]["transfer_count"],4)


if __name__ == "__main__":
    unittest.main()

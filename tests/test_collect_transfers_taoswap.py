import unittest
import collect_transfers_taoswap as tao
from collect_transfers_taoswap import normalized_transfer, transfer_legs, add_edge, merge_edge_history, fetch_alpha_history


class TaoSwapNormalizationTests(unittest.TestCase):
    def test_alpha_lookback_targets_365_days(self):
        self.assertEqual(tao.ALPHA_LOOKBACK_BLOCKS, 2_600_000)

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

    def test_edge_sums_exact_amounts_in_rao_by_asset(self):
        edges = {}
        row = {"block": 1, "idx": 1, "hash": "0x1", "timestamp": "t"}
        leg = {"module": "Balances", "call": "transfer_keep_alive",
               "params": {"from": "A", "to": "B", "amount_rao": "2500000000"}}
        transfer = normalized_transfer(row, leg, -1)
        add_edge(edges, 1, transfer)
        row2 = {"block": 2, "idx": 1, "hash": "0x2", "timestamp": "t"}
        leg2 = {"module": "Balances", "call": "transfer_keep_alive",
                "params": {"from": "B", "to": "A", "amount_rao": 500000000}}
        add_edge(edges, 1, normalized_transfer(row2, leg2, -1))
        self.assertEqual(edges[1][("A", "B")]["amounts_rao"]["tao"], 3000000000)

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


    def test_alpha_history_queries_the_requested_subnet_and_call(self):
        class Response:
            status_code = 200
            headers = {}
            def __init__(self, payload): self.payload = payload
            def raise_for_status(self): pass
            def json(self): return self.payload

        class Session:
            def __init__(self): self.calls = []
            def get(self, url, params, timeout):
                self.calls.append(dict(params))
                rows = [{"block": 8, "idx": 1, "hash": "0xalpha", "module": "SubtensorModule",
                         "call": "transfer_stake", "success": True, "is_final": True, "signer": "A",
                         "params": {"from": "A", "to": "B", "origin_netuid": 64}}] if params["call"] == "transfer_stake" else []
                return Response({"results": rows, "pagination": {"total_count": len(rows), "has_next": False}})

        session = Session()
        old_delay = tao.REQUEST_DELAY
        tao.REQUEST_DELAY = 0
        try:
            rows, stats = fetch_alpha_history(session, 64, 0, 100)
        finally:
            tao.REQUEST_DELAY = old_delay
        self.assertEqual(len(rows), 1)
        self.assertEqual(stats["rows"], 1)
        self.assertTrue(all(call["netuid"] == 64 for call in session.calls))
        self.assertTrue(all(call["from_block"] == 0 and call["to_block"] == 100 for call in session.calls))
        self.assertIn("transfer_stake", {call["call"] for call in session.calls})

    def test_alpha_history_splits_ranges_above_offset_limit(self):
        class Response:
            status_code = 200
            headers = {}
            def __init__(self, payload): self.payload = payload
            def raise_for_status(self): pass
            def json(self): return self.payload

        class Session:
            def __init__(self): self.ranges = []
            def get(self, url, params, timeout):
                lo, hi = int(params["from_block"]), int(params["to_block"])
                self.ranges.append((lo, hi))
                if (lo, hi) == (0, 100):
                    total, rows, more = 12001, [], True
                else:
                    total, more = 1, False
                    rows = [{"block": lo, "idx": 0, "hash": f"0x{lo}", "module": "SubtensorModule",
                             "call": "transfer_stake", "success": True, "is_final": True, "signer": "A",
                             "params": {"from": "A", "to": f"B{lo}", "origin_netuid": 64}}] if params["call"] == "transfer_stake" else []
                return Response({"results": rows, "pagination": {"total_count": total, "has_next": more}})

        session = Session()
        old_delay = tao.REQUEST_DELAY
        tao.REQUEST_DELAY = 0
        try:
            rows, stats = fetch_alpha_history(session, 64, 0, 100)
        finally:
            tao.REQUEST_DELAY = old_delay
        self.assertIn((0, 100), session.ranges)
        self.assertIn((0, 50), session.ranges)
        self.assertIn((51, 100), session.ranges)
        self.assertEqual(len(rows), 2)
        self.assertEqual(stats["ranges"], 4)



if __name__ == "__main__":
    unittest.main()

import unittest

from collect_transfers import add_edge, fetch_all


class FakeResponse:
    def __init__(self, payload, status_code=200):
        self.payload = payload
        self.status_code = status_code
        self.headers = {}
        self.text = ""

    def json(self):
        return self.payload


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def get(self, url, params, headers, timeout):
        self.calls.append(dict(params))
        return self.responses.pop(0)


def payload(rows, cursor=None, complete=True):
    return {
        "data": rows,
        "meta": {
            "at": {"finalized": True},
            "coverage": {
                "from_height": 0 if complete else 100,
                "to_height": 500,
                "complete_from_genesis": complete,
            },
            "page": {"next_cursor": cursor},
        },
    }


class TransferCollectorTests(unittest.TestCase):
    def test_edges_aggregate_direct_transfers_only(self):
        edges = {}
        add_edge(edges, 12, {
            "from": "wallet-B", "to": "wallet-A", "height": 20,
            "time": "2026-01-02T00:00:00Z",
        }, "tao")
        add_edge(edges, 12, {
            "from": "wallet-A", "to": "wallet-B", "height": 10,
            "time": "2026-01-01T00:00:00Z",
        }, "alpha")
        add_edge(edges, 12, {
            "from": "wallet-A", "to": "wallet-A", "height": 30,
            "time": "2026-01-03T00:00:00Z",
        }, "tao")

        edge = edges[12][("wallet-A", "wallet-B")]
        self.assertEqual(edge["transfer_count"], 2)
        self.assertEqual(edge["assets"], {"tao", "alpha"})
        self.assertEqual(edge["first_block"], 10)
        self.assertEqual(edge["last_block"], 20)
        self.assertEqual(len(edges[12]), 1)

    def test_pagination_continues_until_cursor_is_null(self):
        session = FakeSession([
            FakeResponse(payload([{"id": "1-1"}], cursor="next")),
            FakeResponse(payload([], cursor=None)),
        ])
        iterator = fetch_all(session, {"asset": "tao"}, "TEST")
        self.assertEqual(next(iterator)["id"], "1-1")
        with self.assertRaises(StopIteration) as stopped:
            next(iterator)
        coverage, pages, rows = stopped.exception.value
        self.assertTrue(coverage["complete_from_genesis"])
        self.assertEqual(pages, 2)
        self.assertEqual(rows, 1)
        self.assertEqual(session.calls[1]["cursor"], "next")

    def test_incomplete_genesis_coverage_is_rejected(self):
        session = FakeSession([FakeResponse(payload([], complete=False))])
        iterator = fetch_all(session, {"asset": "alpha", "netuid": 12}, "TEST")
        with self.assertRaisesRegex(RuntimeError, "historique incomplet"):
            next(iterator)

    def test_stale_api_response_is_rejected(self):
        response = FakeResponse(payload([]))
        response.headers["X-BTAI-Stale"] = "true"
        iterator = fetch_all(FakeSession([response]), {"asset": "tao"}, "TEST")
        with self.assertRaisesRegex(RuntimeError, "réponse périmée"):
            next(iterator)


if __name__ == "__main__":
    unittest.main()

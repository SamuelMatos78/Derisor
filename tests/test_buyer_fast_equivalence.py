"""Decision-preservation check for parallel exact Buyer calculations."""
from copy import deepcopy
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from Buyer.purchase import analyze_shop

ROOT=Path(__file__).resolve().parents[1]


class FastGraphEquivalence(unittest.TestCase):
    def test_parallel_tarot_target_evaluations_preserve_exact_report(self):
        state=json.loads((ROOT/"tests/fixtures/buyer-shop.json").read_text(encoding="utf-8"))
        state["buyer"]={**state.get("buyer",{}),"model":"graph-v3"}
        with patch("Buyer.response.MAX_TAROT_WORKERS",1):
            serial=analyze_shop(deepcopy(state))
        with patch("Buyer.response.MAX_TAROT_WORKERS",4):
            parallel=analyze_shop(deepcopy(state))
        self.assertEqual(parallel,serial)
        self.assertEqual(parallel["status"],"evaluated")
        self.assertEqual(parallel["recommended"],serial["recommended"])
        self.assertGreater(parallel["priority_cache"]["hits"],0)


if __name__=="__main__":
    unittest.main()

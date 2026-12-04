import unittest

from app.domain.contracts import DEMOS, POLICY, RECORDS
from app.domain.engine import evaluate
from app.domain.workflow import apply


class CapacityBreakerTests(unittest.TestCase):
    actor = {"actor": "claimant-1"}
    query = DEMOS[0][0]
    exposure = {**query, "slot": "RB-N1", "reference": "visit-1"}
    failures = [{"id": f"RB-OF-{index}", "kind": "offer", "channel": "mobile", "outcome": "failed",
                 "feedback_minute": 692 + index} for index in range(3)]

    def run_search(self, records, policy=POLICY, minute=700):
        return evaluate({**self.query, "minute": minute}, records, policy, self.actor)

    def test_insufficient_sample_preserves_service(self):
        self.assertEqual(self.run_search(RECORDS + self.failures[:2])["items"][0]["id"], "RB-N1")

    def test_breaker_diverts_channel(self):
        result = self.run_search(RECORDS + self.failures)
        self.assertEqual((result["items"][0]["id"], result["channels_isolated"]), ("RB-N2", 1))

    def test_past_cooldown_allows_a_deterministic_probe(self):
        rows = RECORDS + self.failures
        open_for_probe = {**POLICY, "probe_percent": 100}
        self.assertEqual(self.run_search(rows, open_for_probe, 714)["items"][0]["mode"], "probe")
        self.assertEqual(self.run_search(rows, {**POLICY, "probe_percent": 0}, 714)["items"][0]["id"], "RB-N2")

    def test_future_and_corrupt_receipts_are_not_sampled(self):
        rows = RECORDS + [{**item, "feedback_minute": 701} for item in self.failures]
        rows += [{**item, "feedback_minute": True} for item in self.failures]
        self.assertEqual(self.run_search(rows)["items"][0]["id"], "RB-N1")

    def test_capacity_update_suppresses_unavailable_class(self):
        change = apply("set-capacity", {"slot": "RB-N1", "remaining": 0, "minute": 700},
                       RECORDS, POLICY, self.actor)["changes"][0]
        self.assertEqual(self.run_search([change, *RECORDS[1:]])["items"][0]["id"], "RB-N2")

    def test_only_principal_can_attach_one_real_receipt(self):
        offer = apply("issue-offer", self.exposure, RECORDS, POLICY, self.actor)["changes"][0]
        reply = {"offer": offer["id"], "minute": 703, "outcome": "failed"}
        with self.assertRaises(ValueError):
            apply("confirm-offer", reply, RECORDS + [offer], POLICY, {"actor": "other"})
        with self.assertRaises(ValueError):
            apply("confirm-offer", {**reply, "outcome": "attended"}, RECORDS + [offer], POLICY, self.actor)
        first = apply("confirm-offer", reply, RECORDS + [offer], POLICY, self.actor)["changes"][0]
        self.assertTrue(apply("confirm-offer", reply, RECORDS + [first], POLICY, self.actor)["response"]["duplicate"])

    def test_exposure_token_is_not_issued_for_suppressed_result(self):
        with self.assertRaises(ValueError):
            apply("issue-offer", self.exposure, RECORDS + self.failures, POLICY, self.actor)

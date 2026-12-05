import unittest
from concurrent.futures import ThreadPoolExecutor

from app import inventory, releases
from app.access import Actor
from app.domain.contracts import DEMOS, POLICY, RECORDS
from app.domain.engine import evaluate
from app.domain.workflow import apply
from app.errors import BusinessError, Conflict
from tests.support import CatalogCase, PUBLISHER, VIEWER

QUERY = {"site": "north", "minute": 716, "until": 940, "intro": True}
CLASSES = [
    {"id": "K1", "kind": "class", "title": "kiosk early", "site": "north", "channel": "mobile",
     "start": 740, "finish": 780, "remaining": 4, "intro": True},
    {"id": "K2", "kind": "class", "title": "kiosk late", "site": "north", "channel": "mobile",
     "start": 880, "finish": 920, "remaining": 4, "intro": True},
]
FAILURES = [{"id": f"K-OF-{index}", "kind": "offer", "channel": "mobile", "outcome": "failed",
             "feedback_minute": 692 + index} for index in range(3)]
PROBE_POLICY = {**POLICY, "probe_percent": 100}


def probe(key, issued, start, finish, outcome=None, minute=None):
    row = {"id": key, "kind": "offer", "owner": "probe-owner", "slot": "K1", "channel": "mobile",
           "mode": "probe", "issued": issued, "start": start, "finish": finish}
    if outcome is not None:
        row.update(outcome=outcome, feedback_minute=minute)
    return row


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


class ProbeQuotaTests(unittest.TestCase):
    actor = {"actor": "probe-viewer"}
    failures = FAILURES

    def run_search(self, rows, minute=716, policy=PROBE_POLICY):
        return evaluate({**QUERY, "minute": minute}, rows, policy, self.actor)

    def ids(self, rows, minute=716, policy=PROBE_POLICY):
        return [(item["id"], item["mode"]) for item in self.run_search(rows, minute, policy)["items"]]

    def test_after_cooldown_probe_mode_is_deterministic(self):
        rows = CLASSES + self.failures
        self.assertEqual(self.ids(rows), [("K1", "probe"), ("K2", "probe")])

    def test_two_pending_probe_credentials_hold_the_quota(self):
        rows = CLASSES + self.failures + [probe("P1", 715, 740, 780), probe("P2", 715, 740, 780)]
        self.assertEqual(self.ids(rows), [])
        one = CLASSES + self.failures + [probe("P1", 715, 740, 780)]
        self.assertEqual(self.ids(one), [("K1", "probe"), ("K2", "probe")])

    def test_expired_pending_credentials_still_occupy_until_timeout_then_reisolate(self):
        rows = CLASSES + self.failures + [probe("P1", 715, 740, 780), probe("P2", 715, 740, 780)]
        self.assertEqual(self.ids(rows, 820), [])
        # Timed out without a receipt: the channel re-isolates for another cooldown.
        self.assertEqual(self.ids(rows, 841), [])
        self.assertEqual(self.ids(rows, 861), [("K2", "probe")])

    def test_single_probe_failure_reisolates_without_an_ordinary_threshold_sample(self):
        # The ordinary failures age out of the window, so only one failed probe receipt
        # remains: it still closes the channel for another cooldown.
        rows = CLASSES + self.failures + [probe("P1", 770, 780, 800, "failed", 790)]
        self.assertEqual(self.ids(rows, 791), [])
        self.assertEqual(self.ids(rows, 811), [("K2", "probe")])

    def test_two_attended_receipts_in_one_probe_cycle_restore_standard(self):
        receipts = [probe("P1", 715, 740, 780, "attended", 750),
                    probe("P2", 716, 740, 780, "attended", 751)]
        rows = CLASSES + self.failures + receipts
        self.assertEqual(self.ids(rows, 752), [("K2", "standard")])
        self.assertEqual(self.ids(rows[:-1], 752), [("K2", "probe")])

    def test_failed_probe_receipt_reisolates_and_previous_cycle_results_do_not_count(self):
        receipts = [probe("P1", 715, 740, 780, "attended", 750),
                    probe("P2", 716, 740, 780, "attended", 751)]
        rows = CLASSES + self.failures + receipts + [probe("P3", 730, 740, 780, "failed", 735)]
        self.assertEqual(self.ids(rows, 736), [])
        # At 756 the new failure's cooldown has elapsed; the earlier attended receipts
        # belong to the previous probe and cannot stand in for this one, so the channel
        # opens half-open instead of returning to standard recommendations.
        self.assertEqual(self.ids(rows, 756)[0][1], "probe")


class ProbeWorkflowTests(unittest.TestCase):
    actor = {"actor": "claimant-1"}
    failures = FAILURES

    def test_retrying_the_same_application_reuses_its_credential(self):
        rows = CLASSES + self.failures
        first = apply("issue-offer", {**QUERY, "slot": "K1", "reference": "visit-1"}, rows, PROBE_POLICY, self.actor)
        offer = first["changes"][0]
        retry = apply("issue-offer", {**QUERY, "minute": 718, "slot": "K1", "reference": "visit-1"},
                      rows + [offer], PROBE_POLICY, self.actor)
        self.assertEqual(retry["response"], {"offer": offer["id"], "slot": "K1"})
        self.assertNotIn("changes", retry)
        with self.assertRaises(ValueError):
            apply("issue-offer", {**QUERY, "slot": "K2", "reference": "visit-1"},
                  rows + [offer], PROBE_POLICY, self.actor)

    def test_third_distinct_application_is_refused_while_two_are_pending(self):
        rows = CLASSES + self.failures
        issued = rows
        for index in range(2):
            issued = issued + [apply("issue-offer", {**QUERY, "slot": "K1", "reference": f"visit-{index}"},
                                    issued, PROBE_POLICY, {"actor": f"claimant-{index}"})["changes"][0]]
        with self.assertRaises(ValueError):
            apply("issue-offer", {**QUERY, "slot": "K1", "reference": "visit-3"},
                  issued, PROBE_POLICY, {"actor": "claimant-3"})


class ProbePersistenceTests(CatalogCase):
    query = {**QUERY, "minute": 716}

    def seed_probe_channel(self):
        generation = self.seed()
        with self.catalog.store.transaction(write=True) as db:
            inventory.ingest(db, [{"id": row["id"], "sequence": 1, "record": row} for row in FAILURES])
            release = releases.publish(db, 1, generation, "test")
        staged = self.edit("stage", {"policy": PROBE_POLICY}, "probe-policy")
        published = self.edit("publish", {"revision": staged["revision"], "expected_generation": release["generation"]},
                              "probe-release")
        return published["generation"]

    def issue(self, generation, reference, key, actor=VIEWER):
        return self.edit("operate", {"command": "issue-offer", "expected_generation": generation,
                                     "payload": {**self.query, "slot": "RB-N1", "reference": reference}},
                         key, actor)

    def search_ids(self):
        return [(item["id"], item["mode"]) for item in self.catalog.search(VIEWER, self.query)["items"]]

    def test_credentials_survive_rollback_and_pending_still_hold_the_quota(self):
        generation = self.seed_probe_channel()
        first = self.issue(generation, "visit-a", "a")
        second = self.issue(first["generation"], "visit-b", "b", Actor("probe-claimant-2", "viewer"))
        self.assertEqual(len({first["response"]["offer"], second["response"]["offer"]}), 2)
        before = self.search_ids()
        self.assertEqual([item for item in before if item[0] == "RB-N1"], [])

        rolled = self.edit("rollback", {"expected_generation": second["generation"], "target_generation": generation},
                           "rollback", PUBLISHER)
        self.assertEqual(self.search_ids(), before)
        self.assertEqual(self.issue(rolled["generation"], "visit-a", "a-retry")["response"]["offer"],
                         first["response"]["offer"])

        ticket = second["response"]["offer"]
        self.edit("operate", {"command": "confirm-offer", "expected_generation": rolled["generation"],
                              "payload": {"offer": ticket, "minute": 750, "outcome": "attended"}},
                  "receipt", Actor("probe-claimant-2", "viewer"))
        # One confirmation frees a slot; the other credential still occupies one.
        self.assertIn(("RB-N1", "probe"), self.search_ids())

    def test_concurrent_applications_never_exceed_two_probe_credentials(self):
        generation = self.seed_probe_channel()
        attempts = [f"visit-{index}" for index in range(4)]

        def attempt(reference):
            try:
                for _ in range(12):
                    try:
                        return True, self.issue(self.catalog.status()["generation"], reference,
                                                "key-" + reference, Actor("probe-" + reference, "viewer"))
                    except Conflict:
                        continue
            except BusinessError:
                return False, None
            raise AssertionError("no generation settled")

        with ThreadPoolExecutor(max_workers=4) as pool:
            outcomes = list(pool.map(attempt, attempts))
        accepted = [rows for ok, rows in outcomes if ok]
        self.assertEqual(len(accepted), 2)
        self.assertEqual(len({rows["response"]["offer"] for rows in accepted}), 2)
        with self.catalog.store.transaction() as db:
            offers = [row for row in inventory.rows_at_head(db) if row[2].get("kind") == "offer"
                      and row[2].get("owner", "").startswith("probe-")]
        self.assertEqual(len(offers), 2)

    def test_concurrent_retries_of_one_application_share_a_credential(self):
        generation = self.seed_probe_channel()

        def attempt(_):
            for _ in range(12):
                try:
                    return self.issue(self.catalog.status()["generation"], "shared-visit",
                                      f"same-app-{_}", Actor("probe-retry", "viewer"))
                except Conflict:
                    continue
            raise AssertionError("no generation settled")

        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(attempt, range(4)))
        self.assertEqual({result["response"]["offer"] for result in results},
                         {results[0]["response"]["offer"]})
        with self.catalog.store.transaction() as db:
            offers = [row for row in inventory.rows_at_head(db) if row[2].get("kind") == "offer"
                      and row[2].get("owner", "").startswith("probe-")]
        self.assertEqual(len(offers), 1)


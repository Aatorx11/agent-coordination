import sqlite3
import unittest
from unittest.mock import Mock

from coordinator import Coordinator, Task, parcel, predicates


class DispatchTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.controller = Coordinator(self.db)
        self.controller.observe(1, {"bin": {"available": True}, "parcel": {"bin": "A"}})
        self.send = Mock(return_value=True)

    def test_a_timeout_blocks_the_same_task_and_new_tasks(self):
        self.send.side_effect = TimeoutError
        self.assertEqual(self.controller.submit("operator", parcel(), self.send), "outcome_unknown")
        with self.assertRaises(ValueError):
            self.controller.submit("operator", parcel(), self.send)
        # New coordinator, same local store. Changing the ID cannot bypass the hold.
        retry = Coordinator(self.db)
        with self.assertRaises(RuntimeError):
            retry.submit("operator", parcel("move-2"), self.send)
        retry.observe(2, {})
        self.assertEqual(retry.status("move-1"), "outcome_unknown")
        retry.observe(3, {"parcel": {"bin": "B"}})
        self.assertEqual(retry.status("move-1"), "completed")
        self.send.assert_called_once_with("move-1")

    def test_acknowledgement_is_not_completion(self):
        self.assertEqual(self.controller.submit("operator", parcel(), self.send), "acknowledged")
        self.controller.observe(2, {"parcel": {"bin": "A"}})
        self.assertEqual(self.controller.status("move-1"), "acknowledged")
        self.controller.observe(3, {"parcel": {"bin": "B"}})
        self.assertEqual(self.controller.status("move-1"), "completed")

    def test_an_intent_is_committed_before_dispatch(self):
        seen = []
        def inspect(task_id):
            seen.append((self.db.in_transaction, self.controller.status(task_id)))
            return True
        self.controller.submit("operator", parcel(), inspect)
        self.assertEqual(seen, [(False, "pending")])

    def test_a_satisfied_goal_needs_no_call(self):
        self.controller.observe(2, {"bin": {"available": True}, "parcel": {"bin": "B"}})
        self.assertEqual(self.controller.submit("operator", parcel(version=2), self.send), "completed")
        self.send.assert_not_called()

    def test_roles_and_takeover(self):
        for actor in ("player", "programmer"):
            with self.assertRaises(PermissionError):
                self.controller.submit(actor, parcel(), self.send)
        self.controller.paused = True
        with self.assertRaises(PermissionError):
            self.controller.submit("operator", parcel(), self.send)
        self.send.assert_not_called()

    def test_stale_task_or_observation(self):
        self.controller.observe(2, {})
        with self.assertRaises(ValueError):
            self.controller.submit("operator", parcel(), self.send)
        with self.assertRaises(ValueError):
            self.controller.observe(2, {"parcel": {"bin": "B"}})
        self.send.assert_not_called()

    def test_missing_and_false_are_distinct(self):
        self.controller.observe(2, {})
        self.assertEqual(self.controller.submit("operator", parcel(version=2), self.send),
                         "observation_missing")
        self.controller.observe(3, {"bin": {"available": False}})
        self.assertEqual(self.controller.submit("operator", parcel(version=3), self.send), "blocked")
        self.assertEqual(predicates([{"path": "x", "equals": True}], {"x": 1}), [False])
        self.send.assert_not_called()

    def test_invalid_goals_are_rejected_before_the_callback(self):
        for goal in ([], [{"path": "parcel..bin", "equals": "B"}]):
            with self.assertRaises(ValueError):
                self.controller.submit("operator", Task("bad", 1, [], goal), self.send)
        self.send.assert_not_called()
        self.assertEqual(self.controller.status("bad"), "unseen")


if __name__ == "__main__":
    unittest.main()

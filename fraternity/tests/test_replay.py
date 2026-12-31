"""The state comes from replaying the movements, in one body and in the order."""

from datetime import date

from dateutil.relativedelta import relativedelta

from odoo.exceptions import UserError, ValidationError
from odoo.tests import tagged

from .common import FraternityCommon


@tagged("post_install", "-at_install")
class TestReplay(FraternityCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.in_a = cls._membership(cls.purser_a, cls.lodge_a)
        cls.in_b = cls._membership(cls.purser_a, cls.lodge_b)
        cls.standing = cls.purser_a.standing_ids

    def _authorized(self, membership, name, day=None):
        return self._move(
            membership,
            f"fraternity.movement_type_{name}",
            day,
            reason="x",
            authorization_ref="GL 1/2026",
            authorization_date=self.today,
        )

    def test_a_body_does_not_lift_what_another_recorded(self):
        """Suspending and forgiving him in A cleaned the expulsion of B."""
        self._authorized(self.in_b, "expulsion", self.today - relativedelta(days=3))
        self.assertEqual(self.standing.state, "expelled")
        self._move(self.in_a, "fraternity.movement_type_suspension", self.today - relativedelta(days=2), reason="x")
        self.assertEqual(self.standing.state, "expelled")
        self._move(self.in_a, "fraternity.movement_type_lifting", self.today - relativedelta(days=1))
        self.assertEqual(self.standing.state, "expelled")
        self.assertFalse(self.in_a.can_attend)

    def test_each_body_lifts_its_own_suspension(self):
        self._move(self.in_a, "fraternity.movement_type_suspension", reason="x", date_end=self.today)
        self._move(self.in_b, "fraternity.movement_type_suspension", reason="x")
        self._move(self.in_a, "fraternity.movement_type_lifting")
        self.assertEqual(self.standing.state, "suspended")
        self._move(self.in_b, "fraternity.movement_type_lifting")
        self.assertEqual(self.standing.state, "active")
        self.assertTrue(self.in_a.can_attend)

    def test_reinstatement_after_an_expulsion(self):
        self._authorized(self.in_b, "expulsion", self.today - relativedelta(days=3))
        self.assertEqual((self.in_b.state, self.in_a.state, self.in_a.can_attend), ("ended", "active", False))
        self._authorized(self.in_b, "reinstatement", self.today - relativedelta(days=1))
        self.assertEqual((self.in_b.state, self.standing.state, self.in_a.can_attend), ("active", "active", True))

    def test_whoever_is_expelled_does_not_join_elsewhere(self):
        lodge = self._create_body("Lamp of the West", "78", self.type_lodge, self.grand)
        self._authorized(self.in_b, "expulsion")
        with self.assertRaises(ValidationError) as caught:
            self._join(self.purser_a, lodge, kind="honorary")
            membership = self._membership(self.purser_a, lodge)
            self._move(membership, "fraternity.movement_type_resignation")
            self._move(membership, "fraternity.movement_type_affiliation")
        self.assertIn("standing", str(caught.exception))
        self.assertNotIn("xpel", str(caught.exception))

    def test_death_is_the_last_word_until_it_is_cancelled(self):
        death = self._move(self.in_a, "fraternity.movement_type_death")
        self.assertEqual((self.standing.state, self.in_a.state, self.in_b.public_state), ("deceased", "ended", "deceased"))
        with self.assertRaises(ValidationError):
            self._authorized(self.in_a, "reinstatement")
        death.action_cancel()
        self.assertEqual((self.standing.state, self.in_a.state, self.in_b.public_state), ("active", "active", "active"))

    def test_cancelling_the_expulsion(self):
        expulsion = self._authorized(self.in_b, "expulsion")
        expulsion.action_cancel()
        self.assertEqual((self.in_b.state, self.standing.state, self.in_a.can_attend), ("active", "active", True))
        with self.assertRaises(UserError):
            expulsion.action_cancel()

    def test_a_future_suspension_says_nothing_until_its_day(self):
        day = self.today + relativedelta(days=5)
        movement = self._move(self.in_b, "fraternity.movement_type_suspension", day, reason="x")
        self.assertEqual((self.standing.state, self.in_a.can_attend), ("active", True))
        self.assertFalse(self.in_a.activity_ids)
        self.assertFalse(self.in_a._bears_dues_on(day) != self.in_a._bears_dues_on(self.today))
        movement.action_cancel()
        self.assertFalse(self.in_a.activity_ids)
        self.assertEqual(self.standing._fold(day)["state"], "active")

    def test_the_past_is_not_changed_against_what_came_after(self):
        self._move(self.in_a, "fraternity.movement_type_leave", self.today - relativedelta(months=2), date_end=self.today)
        with self.assertRaises(ValidationError):  # the leave would bring him back
            self._move(self.in_a, "fraternity.movement_type_resignation", self.today - relativedelta(months=3))
        with self.assertRaises(ValidationError):
            self.in_a.movement_ids.filtered(lambda m: m.kind == "initial").action_cancel()
        self.assertEqual(self.in_a.state, "leave")

    def test_a_type_of_another_order_is_refused(self):
        order = self.env["fraternity.order"].create({"name": "Order of the Harbour", "code": "test_harbour"})
        other = self.env["fraternity.movement.type"].create(
            {"name": "x", "code": "x", "order_id": order.id, "membership_state": "ended", "kind": "resignation"}
        )
        with self.assertRaises(ValidationError):
            self.env["fraternity.movement"].create({"membership_id": self.in_a.id, "type_id": other.id})

    def test_dates_of_whoever_comes_back(self):
        self._move(self.in_b, "fraternity.movement_type_resignation", date(2022, 1, 1))
        self.assertEqual((self.in_b.date_start, self.in_b.date_end), (date(2020, 1, 15), date(2022, 1, 1)))
        self._move(self.in_b, "fraternity.movement_type_affiliation", date(2023, 1, 1))
        self.assertEqual((self.in_b.state, self.in_b.date_start, self.in_b.date_end), ("active", date(2020, 1, 15), False))
        self.assertEqual(self.in_b._fold(date(2022, 6, 1))["state"], "ended")
        self.assertFalse(self.in_b._bears_dues_on(date(2022, 6, 1)))

    def test_the_daily_task_goes_on_when_one_body_fails(self):
        """A single wrong movement left all the lodges without the daily task."""
        day = self.today + relativedelta(days=5)
        bad = self._move(self.in_a, "fraternity.movement_type_resignation", day)
        good = self._move(self._membership(self.master_a, self.lodge_a), "fraternity.movement_type_resignation", day)
        self.env.cr.execute("UPDATE fraternity_movement SET date_effective = %s WHERE id IN %s", (self.today, (bad.id, good.id)))
        self.env.invalidate_all()
        Movement = type(bad)
        original = Movement._apply

        def _apply(records):
            if records == bad:
                raise ValidationError("It fails")
            return original(records)

        self.patch(Movement, "_apply", _apply)
        with self.assertLogs("odoo.addons.fraternity.models.fraternity_membership", "ERROR"):
            self.env["fraternity.membership"]._cron_daily()
        self.assertEqual((bad.applied, good.applied), (False, True))

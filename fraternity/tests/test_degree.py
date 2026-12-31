from dateutil.relativedelta import relativedelta

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged

from .common import FraternityCommon


@tagged("post_install", "-at_install")
class TestDegree(FraternityCommon):
    def _propose(self, member, degree, day=None):
        membership = self._membership(member, self.lodge_a)
        return self._as(self.env["fraternity.degree.award"], self.user_secretary_a).create(
            {"membership_id": membership.id, "degree_id": degree.id, "date": day or self.today}
        )

    def test_presiding_officer_approves(self):
        award = self._propose(self.novice_a, self.degree_2)
        with self.assertRaises(UserError):
            award.action_done()
        with self.assertRaises(AccessError):
            award.action_approve()
        award.with_user(self.user_presiding_a).action_approve()
        award.action_done()
        self.assertEqual(self.novice_a.degree_id, self.degree_2)
        self.assertEqual(self._membership(self.novice_a, self.lodge_a).degree_id, self.degree_2)

    def test_minimum_time_and_dispensation(self):
        award = self._propose(self.novice_a, self.degree_2)
        self.novice_a.award_ids.filtered(lambda a: a.degree_id == self.degree_1).date = self.today - relativedelta(months=1)
        award.invalidate_recordset()
        self.assertIn("3 months", award.unmet_requirements)
        award.with_user(self.user_presiding_a).action_approve()
        with self.assertRaises(ValidationError) as caught:
            award.action_done()
        self.assertIn("Great Keeper", str(caught.exception))
        award.action_cancel()
        award = self._propose(self.novice_a, self.degree_2)
        award.write({"dispensation": True, "dispensation_reason": "Moves abroad", "dispensation_ref": "GL 9/2026"})
        award.with_user(self.user_presiding_a).action_approve()
        award.action_done()
        self.assertEqual(award.state, "done")

    def test_degree_that_requires_another(self):
        award = self._propose(self.novice_a, self.degree_3)
        self.assertIn("Flamebearer", award.unmet_requirements)

    def test_two_degrees_in_one_ceremony(self):
        self.degree_3.rule_ids.min_months = 0
        wizard = self._as(self.env["fraternity.award.wizard"], self.user_secretary_a).create(
            {
                "membership_ids": [(6, 0, self._membership(self.novice_a, self.lodge_a).ids)],
                "degree_ids": [(6, 0, (self.degree_3 | self.degree_2).ids)],
            }
        )
        awards = self.env["fraternity.degree.award"].search(wizard.action_propose()["domain"])
        awards.with_user(self.user_presiding_a).action_approve()
        awards.with_user(self.user_secretary_a).action_done()
        self.assertEqual(self.novice_a.degree_id, self.degree_3)

    def test_users_that_hold_a_degree(self):
        user = self._create_portal_user(self.novice_a)
        self.assertEqual(user.fraternity_degree_ids, self.degree_1)
        self.assertIn(self.user_secretary_a, self._holders(self.degree_3))
        self._give_degree(self.novice_a, self.lodge_a, self.degree_2, self.today)
        self.assertIn(user, self._holders(self.degree_2))
        self.novice_a.award_ids.filtered(lambda a: a.degree_id == self.degree_2).action_cancel()
        self.assertNotIn(user, self._holders(self.degree_2))

    def test_suspended_member_loses_reserved_content(self):
        user = self._create_portal_user(self.purser_a)
        self.assertIn(user, self._holders(self.degree_3))
        self._move(self._membership(self.purser_a, self.lodge_b), "fraternity.movement_type_suspension", reason="x")
        self.assertNotIn(user, self._holders(self.degree_3))

    def test_a_new_lower_degree_reaches_who_holds_the_higher(self):
        user = self._create_portal_user(self.master_a)
        middle = self.env["fraternity.degree"].create({"name": "Embers", "track_id": self.track.id, "sequence": 15})
        self.assertIn(user, self._holders(middle))
        self.assertIn(self.user_supervisor, self._holders(middle))

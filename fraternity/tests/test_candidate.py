from dateutil.relativedelta import relativedelta

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import Form, tagged

from .common import FraternityCommon


@tagged("post_install", "-at_install")
class TestCandidate(FraternityCommon):
    def _candidate(self, **values):
        return self._as(self.env["fraternity.candidate"], self.user_secretary_a).create(
            {
                "name": "Emilio Prueba Luz",
                "email": "emilio@example.com",
                "phone": "600000000",
                "birth_date": "1990-05-05",
                "body_id": self.lodge_a.id,
                "sponsor_ids": [(4, self._membership(self.scribe_a, self.lodge_a).id)],
                "report_ids": [(0, 0, {"content": "Report", "favourable": "yes"})],
                **values,
            }
        )

    def _accept(self, candidate):
        candidate.action_investigate()
        candidate.action_ballot()
        candidate.action_accept()

    def test_the_body_is_already_written(self):
        form = Form(self._as(self.env["fraternity.candidate"], self.user_secretary_a))
        self.assertEqual(form.body_id, self.lodge_a)

    def test_from_petition_to_member(self):
        candidate = self._candidate()
        self.assertFalse(self.env["res.partner"].search([("email", "=", "emilio@example.com")]))
        self._accept(candidate)
        candidate.write({"admission_date": self.today, "admission_degree_id": self.degree_1.id})
        with self.assertRaises(ValidationError):  # the number arrives before the ceremony
            candidate.action_admit()
        candidate._set_received_number("1500", "GL 15/2026")
        candidate.action_admit()
        membership = candidate.membership_id
        self.assertEqual((membership.state, membership.number, membership.degree_id), ("active", "1500", self.degree_1))
        self.assertFalse(candidate.report_ids)
        self.assertEqual(membership.member_id.partner_id.sudo().fraternity_company_ids, self.lodge_a.company_id)
        # He then receives the next degree.
        award = self.env["fraternity.degree.award"].create(
            {"membership_id": membership.id, "degree_id": self.degree_2.id, "date": self.today}
        )
        self.assertTrue(award.unmet_requirements)

    def test_automatic_number(self):
        self.grand.member_number_mode = "auto"
        candidate = self._candidate()
        self._accept(candidate)
        candidate.action_assign_number()
        self.assertTrue(candidate.number)
        other = self._candidate(name="Fabio Prueba", email="fabio@example.com")
        self._accept(other)
        other.action_assign_number()
        self.assertNotEqual(candidate.number, other.number)

    def test_rejection_keeps_the_minimum_and_then_nothing(self):
        candidate = self._candidate()
        self.env["ir.attachment"].create({"name": "cv.txt", "raw": b"x", "res_model": candidate._name, "res_id": candidate.id})
        candidate.action_investigate()
        candidate.action_ballot()
        candidate.action_reject()
        self.assertFalse(candidate.report_ids or candidate.phone or candidate.birth_date or candidate.sponsor_ids)
        self.assertFalse(
            self.env["ir.attachment"].search([("res_model", "=", candidate._name), ("res_id", "=", candidate.id)])
        )
        with self.assertRaises(ValidationError):
            self._candidate(name="Emilio P. Luz", email="EMILIO@example.com")
        candidate.sudo().wait_until = self.today - relativedelta(days=1)
        self.env["fraternity.membership"]._cron_daily()
        self.assertFalse(candidate.exists())

    def test_steps_cannot_be_skipped(self):
        candidate = self._candidate()
        with self.assertRaises(UserError):
            candidate.action_accept()
        with self.assertRaises(AccessError):
            candidate.write({"state": "accepted"})
        with self.assertRaises(AccessError):
            candidate.write({"number": "1"})

    def test_votes_have_no_place(self):
        """The only trace of a ballot is its date and its result."""
        names = set(self.env["fraternity.candidate"]._fields) | set(self.env["fraternity.candidate.report"]._fields)
        self.assertFalse([name for name in names if "vote" in name])

    def test_treasurer_and_other_lodges_do_not_see_it(self):
        candidate = self._candidate()
        self.assertFalse(self.env["fraternity.candidate"].with_user(self.user_treasurer_a).has_access("read"))
        self.assertFalse(self._as(self.env["fraternity.candidate"], self.user_secretary_b).search([("id", "=", candidate.id)]))

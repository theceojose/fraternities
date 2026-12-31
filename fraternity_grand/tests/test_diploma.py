from datetime import date

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged

from .common import FraternityGrandCommon


@tagged("post_install", "-at_install")
class TestDiploma(FraternityGrandCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.template = cls.env["fraternity.diploma.template"].create(
            {"name": "Diploma of Flamebearer", "body_id": cls.grand.id, "degree_ids": [(4, cls.degree_2.id)], "next_number": 41, "signers": "Great Keeper, Great Scribe"}
        )

    def _award(self, member, body, degree):
        award = self._as(self.env["fraternity.degree.award"], self.user_secretary_a).create(
            {"membership_id": self._membership(member, body).id, "degree_id": degree.id, "date": self.today}
        )
        self._as(award, self.user_presiding_a).action_approve()
        award.action_done()
        return award

    def test_a_degree_brings_its_diploma(self):
        award = self._award(self.novice_a, self.lodge_a, self.degree_2)
        diploma = award.sudo().diploma_ids
        self.assertEqual((diploma.number, diploma.member_name, diploma.state), ("D/00041", "Diego Norte Gil", "issued"))
        self.assertEqual(self.template.next_number, 42)
        for text in ("Diego Norte Gil", "Flamebearer", "Lamp of the North", "Great Light of Testland"):
            self.assertIn(text, diploma.text)
        # The issuer and the lodge read it; another lodge does not.
        self.assertTrue(self._as(diploma, self.user_grand_secretary).read(["number"]))
        self.assertTrue(self._as(diploma, self.user_secretary_a).read(["number"]))
        self.assertFalse(self._as(self.env["fraternity.diploma"], self.user_secretary_c).search([]))
        # Only the issuer delivers it.
        with self.assertRaises(AccessError):
            self._as(diploma, self.user_secretary_a).action_deliver()
        with self.assertRaises(AccessError):
            self._as(diploma, self.user_grand_secretary).write({"member_name": "x"})
        self._as(diploma, self.user_grand_secretary).action_deliver()
        self.assertEqual(diploma.date_delivered, self.today)

    def test_no_diploma_without_a_type_or_in_a_load(self):
        self.assertFalse(self.env["fraternity.diploma"].search([]))
        self.template.active = False
        self.assertFalse(self._award(self.novice_a, self.lodge_a, self.degree_2).sudo().diploma_ids)

    def test_a_cancelled_degree_cancels_it(self):
        award = self._award(self.novice_a, self.lodge_a, self.degree_2)
        award.action_cancel()
        self.assertEqual(award.sudo().diploma_ids.state, "cancelled")
        with self.assertRaises(UserError):
            self._as(award.sudo().diploma_ids, self.user_grand_secretary).action_print()

    def test_text(self):
        with self.assertRaises(ValidationError):
            self.template.text = "%(password)s"
        with self.assertRaises(ValidationError):
            self.template.text = "100 % of %(member)s"

    def test_page(self):
        diploma = self._award(self.novice_a, self.lodge_a, self.degree_2).sudo().diploma_ids
        html = self.env["ir.actions.report"]._render_qweb_html("fraternity_grand.report_diploma", diploma.ids)[0].decode()
        for text in ("Diploma of Flamebearer", "Diego Norte Gil", "Great Scribe", "D/00041"):
            self.assertIn(text, html)
        self.assertNotIn("logo", html.lower().split("<main")[-1])

    def test_visits(self):
        Visit = self._as(self.env["fraternity.visit"], self.user_provincial)
        visit = Visit.create({"body_id": self.lodge_c.id, "date": date(2026, 2, 1), "report": "<p>All in order</p>", "office_id": self.office_provincial_secretary.id})
        self.assertEqual(visit.author_body_id, self.province)
        visit.action_deliver()
        everybody = {
            self.user_provincial_supervision: True,
            self.user_grand_secretary_supervision: True,
            self.user_presiding_c: False,
            self.user_presiding_a: False,
        }
        for user, reads in everybody.items():
            found = self._as(self.env["fraternity.visit"], user, all_companies=True).search([])
            self.assertEqual(bool(found), reads, user.login)
        visit.shared = True
        self.assertTrue(self._as(self.env["fraternity.visit"], self.user_presiding_c).search([]))
        self.assertFalse(self._as(self.env["fraternity.visit"], self.user_presiding_a).search([]))
        self.assertFalse(self.env["fraternity.visit"].with_user(self.user_secretary_c).has_access("read") and self._as(self.env["fraternity.visit"], self.user_secretary_c).search([]))
        with self.assertRaises(UserError):
            visit.report = "<p>Other</p>"
        with self.assertRaises(ValidationError):
            Visit.create({"body_id": self.lodge_c.id, "date": date(2099, 1, 1), "report": "<p>x</p>"})
        with self.assertRaises(AccessError):
            Visit.create({"body_id": self.lodge_a.id, "report": "<p>x</p>"})

    def test_districts(self):
        District = self._as(self.env["fraternity.district"], self.user_grand_secretary)
        north = District.create({"name": "North", "member_body_ids": [(4, self.lodge_a.id)]})
        self.assertEqual(north.body_id, self.grand)
        with self.assertRaises(ValidationError):
            District.create({"name": "South", "member_body_ids": [(4, self.lodge_a.id)]})

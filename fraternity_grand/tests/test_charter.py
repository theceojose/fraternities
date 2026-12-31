from unittest.mock import patch

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged

from .common import FraternityGrandCommon


@tagged("post_install", "-at_install")
class TestCharter(FraternityGrandCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["fraternity.dues.template"].create(
            [
                {"name": "Lodge", "body_id": cls.grand.id, "amount": 20.0},
                {"name": "Jurisdiction", "body_id": cls.grand.id, "amount": 8.0, "payee": "superior"},
            ]
        )

    def _officers(self, body):
        """The first officers, as the form of the base adds them."""
        degrees = (self.degree_1, self.degree_2, self.degree_3)
        scribe = self._create_member("Mateo Puerto Roca", body, "4001", degrees)
        purser = self._create_member("Nestor Puerto Vela", body, "4002", degrees)
        self._install(scribe, body, self.office_secretary)
        self._install(purser, body, self.office_treasurer)
        return scribe, purser

    def test_a_lodge_ready_to_use(self):
        """From the charter to the first dues."""
        charter = self._charter()
        creator = self.user_grand_secretary
        before = creator.company_ids
        charter.action_create_body()
        body = charter.sudo().body_id
        company = body.company_id
        self.assertEqual((charter.state, body.parent_id, body.number), ("done", self.grand, "78"))
        self.assertFalse(company.parent_id)
        self.assertEqual(company.name, "Lamp of the Harbour 78")
        self.assertEqual(company.chart_template, "generic_coa")
        journals = self.env["account.journal"].search([("company_id", "=", company.id)])
        self.assertLessEqual({"bank", "cash", "sale", "purchase"}, set(journals.mapped("type")))
        plans = body.treasury_ids.plan_ids
        self.assertEqual({(plan.name, plan.amount, plan.payee) for plan in plans}, {("Lodge", 20.0, "body"), ("Jurisdiction", 8.0, "superior")})
        # Whoever pressed the button does not keep the company, and the supervision gets it.
        self.assertEqual(creator.company_ids, before)
        self.assertNotIn(company, self.env.ref("base.user_root").company_ids)
        self.assertIn(company, self.user_grand_secretary_supervision.company_ids)
        self.assertIn(company, self.user_grand_treasurer_supervision.company_ids)
        self.assertNotIn(company, self.user_provincial_supervision.company_ids)
        # The accesses wait for the first officers and then open by themselves.
        self.assertEqual(set(body.access_ids.mapped("state")), {"draft"})
        scribe, purser = self._officers(body)
        self.assertEqual(set(body.access_ids.mapped("state")), {"active"})
        secretary = body._get_officer_users("secretary")
        self.assertEqual(secretary.company_ids, company)
        self.assertEqual(self._as(self.env["fraternity.membership"], secretary).search_count([]), 2)
        # The first dues.
        treasurer = body._get_officer_users("treasurer")
        month = self.today.replace(day=1)
        run = self._as(self.env["fraternity.dues.run"], treasurer).create({"body_id": body.id, "date_from": month, "date_to": month})
        run.action_prepare()
        run.action_issue()
        self.assertEqual(run.amount_total, 56.0)
        self.assertEqual(run.charge_ids.move_id.mapped("state"), ["posted", "posted"])
        self.assertEqual(run.charge_ids.membership_id.member_id, scribe | purser)

    def test_under_a_province(self):
        charter = self._charter(parent_id=self.province.id)
        charter.action_create_body()
        self.assertIn(charter.sudo().body_id.company_id, self.user_provincial_supervision.company_ids)

    def test_who_creates(self):
        with self.assertRaises(AccessError):
            self._charter(self.user_secretary_a)
        charter = self._charter()
        with self.assertRaises(AccessError):
            self._as(charter, self.user_grand_master).action_create_body()
        with self.assertRaises(AccessError):
            self._as(charter, self.user_grand_secretary_supervision, all_companies=True).action_create_body()
        with self.assertRaises(AccessError):
            charter.write({"state": "done"})
        with self.assertRaises(UserError):
            charter.action_create_body()
            charter.action_create_body()

    def test_queue(self):
        first, second = self._charter(name="Lamp of the Bay", number="81"), self._charter(name="Lamp of the North", number="12", secretary_login=False, treasurer_login=False)
        third = self._charter(name="Lamp of the Cape", number="83", secretary_login="scribe.k@office.example.com", treasurer_login=False)
        charters = first | second | third
        charters.action_queue()
        with patch.object(self.env.registry["ir.cron"], "_commit_progress", return_value=100.0) as progress:
            self.env["fraternity.charter"]._cron_create_bodies()
        self.assertEqual(progress.call_count, 4, "Each body is saved on its own")
        self.assertEqual(charters.mapped("state"), ["done", "failed", "done"])
        self.assertIn("Lamp of the North 12", second.error)
        self.assertFalse(second.sudo().body_id)

    def test_place(self):
        with self.assertRaises(ValidationError):
            self._charter(type_id=self.type_grand.id)
        other = self._create_body("Another Light", "00", self.type_grand)
        with self.assertRaises(AccessError):
            self._charter(parent_id=other.id)
        charter = self._charter()
        with self.assertRaises(ValidationError):
            charter.sudo().parent_id = other

    def _close(self, body, user=None, **values):
        return self._as(self.env["fraternity.close.body.wizard"], user or self.user_grand_secretary).create(
            {"body_id": body.id, "reason": "Too few members", **values}
        )

    def test_closing(self):
        body, company = self.lodge_c, self.lodge_c.company_id
        with self.assertRaises(UserError):
            self._close(body).action_close()
        self.assertEqual(self._close(body).member_count, 2)
        with self.assertRaises(AccessError):
            self._close(body, self.user_provincial).action_close()
        resignation = self.env.ref("fraternity.movement_type_resignation")
        self._close(body, way_out="end", type_id=resignation.id).action_close()
        self.assertEqual((body.state, body.date_closed, company.active), ("closed", self.today, False))
        self.assertEqual(set(body.with_context(active_test=False).membership_ids.mapped("state")), {"ended"})
        self.assertFalse(self.user_secretary_c.active)
        self.assertNotIn(company, self.user_provincial_supervision.with_context(active_test=False).company_ids)
        self.assertTrue(self.master_c.exists())
        with self.assertRaises(UserError):
            self._close(body).action_close()

    def test_closing_with_a_transfer(self):
        body = self.lodge_c
        self._close(body, way_out="transfer", destination_id=self.lodge_a.id).action_close()
        self.assertEqual(body.state, "active")
        transfers = self._as(self.env["fraternity.transfer"], self.user_secretary_a).search([("state", "=", "requested")])
        self.assertEqual(len(transfers), 2)
        transfers.action_accept()
        self._close(body).action_close()
        self.assertEqual(body.state, "closed")
        self.assertEqual(self._membership(self.master_c, self.lodge_a).state, "active")

    def test_a_province_with_lodges_is_not_closed(self):
        with self.assertRaises(UserError):
            self._close(self.province).action_close()
        with self.assertRaises(AccessError):
            self._close(self.grand).action_close()

from unittest.mock import patch

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import Form, tagged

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

    def test_a_province_with_its_secretary(self):
        """Its offices have other names, and its secretary has two users."""
        charter = self._charter(
            name="Western Lantern", number="P2", type_id=self.type_province.id, treasurer_login=False,
            secretary_login="lantern.w@office.example.com", supervision_login="lantern.w.reads@office.example.com",
        )  # fmt: skip
        charter.action_create_body()
        body = charter.sudo().body_id
        self.assertEqual(body.access_ids.office_id, self.office_provincial_secretary)
        self.assertEqual(set(body.access_ids.mapped("kind")), {"working", "supervision"})
        self._first_officer(charter, self.office_provincial_secretary, "4101").action_add()
        self.assertEqual(body.access_ids.mapped("state"), ["active", "active"])

    def _first_officer(self, charter, office, number, user=None, name="Mateo Puerto Roca", **values):
        action = self._as(charter, user or self.user_grand_secretary).action_add_officer()
        Wizard = self._as(self.env["fraternity.member.add.wizard"], user or self.user_grand_secretary)
        form = Form(Wizard.with_context(**action["context"]))
        form.name, form.number, form.date_joined, form.office_id = name, number, "2015-01-15", office
        for field, value in values.items():
            form[field] = value
        for index, day in enumerate(("2015-01-15", "2016-01-15", "2017-01-15")):
            with form.degree_line_ids.edit(index) as line:
                line.date = day
        return form.save()

    def test_the_first_officers(self):
        """The Grand Secretary puts them, once each, and never reads the lodge."""
        charter = self._charter()
        with self.assertRaises(UserError):
            charter.action_add_officer()
        charter.action_create_body()
        body = charter.sudo().body_id
        before = self.user_grand_secretary.company_ids
        self._first_officer(charter, self.office_secretary, "4001").action_add()
        self.assertEqual(body.access_ids.filtered(lambda a: a.role == "secretary").state, "active")
        self.assertEqual(body.term_ids.mapped("state"), ["active"])
        self.assertEqual(self.user_grand_secretary.company_ids, before)
        self.assertFalse(self._as(self.env["fraternity.membership"], self.user_grand_secretary).search([("body_id", "=", body.id)]))
        # The second secretary is a matter of the lodge, and so is everybody else.
        for office, number in ((self.office_secretary, "4003"), (self.env["fraternity.office"], "4004")):
            wizard = self._first_officer(charter, self.office_treasurer, number, name="Otro Puerto Faro")
            wizard.office_id = office
            with self.assertRaises(UserError):
                wizard.action_add()
        wizard = self._first_officer(charter, self.office_treasurer, "4005", name="Otro Puerto Faro")
        wizard.state = "leave"
        with self.assertRaises(ValidationError):
            wizard.action_add()
        # Whoever is already in another body waits for the answer.
        action = self._first_officer(charter, self.office_treasurer, "3002", name="Gaspar Este Lira").action_add()
        self.assertEqual(action["tag"], "display_notification")
        self.assertEqual(self.env["fraternity.entry.request"].search([("body_id", "=", body.id)]).state, "waiting")

    def test_nobody_else_puts_first_officers(self):
        charter = self._charter()
        charter.action_create_body()
        for user in (self.user_grand_master, self.user_grand_secretary_supervision, self.user_secretary_a):
            with self.assertRaises(AccessError):
                self._as(charter, user).action_add_officer()
        # Nor in a lodge that did not come from a charter of the own body.
        for user, body in ((self.user_grand_secretary, self.lodge_b), (self.user_secretary_a, charter.sudo().body_id), (self.user_secretary_a, self.lodge_b)):
            with self.assertRaises(AccessError):
                self._as(self.env["fraternity.member.add.wizard"], user).create(
                    {"body_id": body.id, "name": "Mateo Puerto Roca", "number": "4001", "date_joined": "2015-01-15", "office_id": self.office_secretary.id}
                ).action_add()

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

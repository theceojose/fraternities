from datetime import date

from odoo.exceptions import AccessError, ValidationError
from odoo.tests import new_test_user, tagged

from .common import FraternityAccountCommon


@tagged("post_install", "-at_install")
class TestAccess(FraternityAccountCommon):
    """The treasurer of A is a member of B, which is the case to watch."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        helper = cls()
        helper._issue(cls.user_treasurer_a, date(2026, 1, 1), date(2026, 1, 31))
        helper._issue(cls.user_treasurer_b, date(2026, 1, 1), date(2026, 1, 31), body=cls.lodge_b)
        cls.move_a = helper._charges(cls._membership(cls.novice_a, cls.lodge_a)).move_id
        cls.move_b = helper._charges(cls._membership(cls.purser_a, cls.lodge_b)).move_id
        cls.payment_b = helper._pay(cls.move_b, 5.0)
        cls.env.flush_all()
        cls.env.invalidate_all()

    def test_treasurer_does_not_see_the_other_body(self):
        user, company_b = self.user_treasurer_a, self.lodge_b.company_id
        for name in (
            "account.move",
            "account.move.line",
            "account.payment",
            "account.journal",
            "fraternity.treasury",
            "fraternity.dues.plan",
            "fraternity.dues.run",
            "fraternity.dues.charge",
            "fraternity.charity.entry",
        ):
            with self.subTest(name):
                self.assertFalse(self._as(self.env[name], user).search([("company_id", "=", company_b.id)]))
        self.assertFalse(self._as(self.env["account.account"], user).search([("company_ids", "in", company_b.ids)]))
        for record in (self.move_b, self.payment_b, self.move_b.journal_id, self.treasury_b, self.plan_b, self.move_b.fraternity_charge_ids):
            with self.subTest(record._name), self.assertRaises(AccessError):
                self._as(record, user).read([])
            with self.subTest(record._name), self.assertRaises(AccessError):
                self._as(record, user).write({"write_uid": user.id})
        # The other company in the context changes nothing: it is not his.
        with self.assertRaises(AccessError):
            self.env["account.move"].with_user(user).with_context(allowed_company_ids=(self.lodge_a | self.lodge_b).company_id.ids).search([])

    def test_treasurer_cannot_undo_what_the_other_body_reconciled(self):
        """Odoo has no rule of company for these models."""
        partial = self.move_b.line_ids.matched_credit_ids
        self.assertTrue(partial)
        with self.assertRaises(AccessError):
            self._as(partial, self.user_treasurer_a).unlink()
        self._pay(self.move_b, 35.0)
        full = self.move_b.line_ids.full_reconcile_id
        self.assertTrue(full)
        with self.assertRaises(AccessError):
            self._as(full, self.user_treasurer_a).unlink()
        method_line = self.move_b.journal_id.search([("company_id", "=", self.move_b.company_id.id), ("type", "=", "cash")], limit=1).inbound_payment_method_line_ids
        with self.assertRaises(AccessError):
            self._as(method_line, self.user_treasurer_a).write({"name": "x"})
        with self.assertRaises(AccessError):
            self._as(method_line.payment_method_id, self.user_treasurer_a).write({"name": "x"})
        # In his own body he can.
        payment = self._pay(self.move_a, 25.0, self.user_treasurer_a)
        self.assertEqual(self.move_a.payment_state, "paid")
        self._as(self.move_a.line_ids.matched_credit_ids, self.user_treasurer_a).unlink()
        self.assertEqual(self.move_a.payment_state, "not_paid")
        self.assertTrue(payment)

    def test_treasurer_reads_his_balance_only_in_his_body(self):
        """He owes in both; the contact is the same in both."""
        partner = self._as(self.purser_a.partner_id, self.user_treasurer_a)
        self.assertEqual(partner.credit, 25.0)
        here = self._as(self._membership(self.purser_a, self.lodge_a), self.user_treasurer_a)
        self.assertEqual(here.dues_balance, 25.0)
        with self.assertRaises(AccessError):
            self._as(self._membership(self.purser_a, self.lodge_b), self.user_treasurer_a).read(["dues_balance"])

    def test_treasurer_works_in_his_body(self):
        move = self._as(self.move_a, self.user_treasurer_a)
        self._pay(move, 25.0, self.user_treasurer_a)
        self.assertEqual(move.payment_state, "paid")
        supplier = self._as(self.env["res.partner"], self.user_treasurer_a).create({"name": "Papeleria Inventada"})
        supplier.phone = "600"
        bill = self._as(self.env["account.move"], self.user_treasurer_a).create(
            {
                "move_type": "in_invoice",
                "partner_id": supplier.id,
                "invoice_date": date(2026, 1, 8),
                "invoice_line_ids": [(0, 0, {"name": "Paper", "price_unit": 12.0})],
            }
        )
        bill.action_post()
        self.assertEqual(bill.company_id, self.lodge_a.company_id)
        with self.assertRaises(AccessError):
            self._as(self.novice_a.partner_id, self.user_treasurer_a).write({"phone": "601"})

    def test_treasurer_settings_and_protected_records(self):
        self._as(self.treasury_a, self.user_treasurer_a).due_days = 15
        charge = self._as(self.move_a.fraternity_charge_ids, self.user_treasurer_a)
        with self.assertRaises(AccessError):
            charge.write({"amount": 1.0})
        with self.assertRaises(AccessError):
            self._as(self.env["fraternity.dues.charge"], self.user_treasurer_a).create(
                {"membership_id": charge.membership_id.id, "plan_id": charge.plan_id.id, "month": date(2025, 1, 1), "amount": 1}
            )
        with self.assertRaises(AccessError):
            charge.run_id.write({"state": "draft"})
        with self.assertRaises(AccessError):
            self._as(self.env["fraternity.charity.entry"], self.user_treasurer_a).create(
                {"body_id": self.lodge_a.id, "amount": 1, "state": "posted"}
            )
        # Another body, even one he can read: its superior body.
        with self.assertRaises(AccessError):
            self._as(self.env["fraternity.dues.run"], self.user_treasurer_a).create(
                {"body_id": self.grand.id, "date_from": date(2026, 1, 1), "date_to": date(2026, 1, 31)}
            )

    def test_secretary_and_presiding_see_the_balance_and_no_entries(self):
        membership = self._membership(self.novice_a, self.lodge_a)
        for user in (self.user_secretary_a, self.user_presiding_a):
            with self.subTest(user.login):
                self.assertEqual(self._as(membership, user).read(["dues_balance", "dues_status"])[0]["dues_balance"], 25.0)
                for name in ("account.move", "account.move.line", "account.payment", "fraternity.dues.charge", "fraternity.dues.run"):
                    self.assertFalse(self._as(self.env[name], user).has_access("read"), name)
                with self.assertRaises(AccessError):
                    self._as(membership, user).read(["dues_charge_ids"])

    def test_supervisor_reads_and_writes_nothing(self):
        user = self.user_supervisor
        for move in (self.move_a, self.move_b):
            move = self._as(move, user, all_companies=True)
            self.assertTrue(move.name)
            for call in (
                lambda move=move: move.write({"ref": "x"}),
                lambda move=move: move.button_draft(),
                lambda move=move: move.button_cancel(),
                lambda move=move: self._pay(move, 1.0, user),
                lambda move=move: move.copy(),
            ):
                with self.assertRaises(AccessError), self.env.cr.savepoint():
                    call()
        for record in (self.treasury_a, self.plan_a, self.move_a.fraternity_charge_ids.run_id):
            record = self._as(record, user, all_companies=True)
            self.assertTrue(record.display_name)
            with self.assertRaises(AccessError):
                record.write({"write_uid": user.id})
        run = self._as(self.move_a.fraternity_charge_ids.run_id, user, all_companies=True)
        with self.assertRaises(AccessError):
            run.action_undo()
        membership = self._as(self._membership(self.novice_a, self.lodge_a), user, all_companies=True)
        self.assertEqual(membership.dues_balance, 25.0)
        for call in (membership.action_send_dues_reminder, membership.action_credit_unowed):
            with self.assertRaises(AccessError):
                call()

    def test_accounting_rights_and_companies(self):
        companies = (self.lodge_a | self.lodge_b).company_id
        for group in ("account.group_account_invoice", "account.group_account_user", "account.group_account_manager"):
            with self.subTest(group), self.assertRaises(ValidationError):
                new_test_user(
                    self.env, login=f"two.{group}", groups=group, company_id=companies[0].id, company_ids=[(6, 0, companies.ids)]
                )
        with self.assertRaises(ValidationError):
            self.user_supervisor.group_ids = [(4, self.env.ref("account.group_account_invoice").id)]
        with self.assertRaises(ValidationError):
            self.user_treasurer_a.company_ids = [(4, self.lodge_b.company_id.id)]
        # The administrator of the installation is the exception.
        self.env.ref("base.user_admin").company_ids = [(4, company.id) for company in companies]

    def test_bank_accounts_of_the_members(self):
        """Odoo shows every internal user the accounts without a company."""
        Bank = self.env["res.partner.bank"]
        there = self._as(Bank, self.user_treasurer_b).create({"acc_number": "ES000001", "partner_id": self.master_b.partner_id.id})
        here = self._as(Bank, self.user_treasurer_a).create({"acc_number": "ES000002", "partner_id": self.master_a.partner_id.id})
        self.assertEqual(self._as(Bank, self.user_treasurer_a).search([("id", "in", (there | here).ids)]), here)

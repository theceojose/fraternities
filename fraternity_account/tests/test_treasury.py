from datetime import date

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import Form, tagged

from .common import FraternityAccountCommon


@tagged("post_install", "-at_install")
class TestTreasury(FraternityAccountCommon):
    def test_setup(self):
        treasury = self.treasury_a
        self.assertEqual(self.lodge_a._setup_treasury(), treasury, "Calling it again changes nothing")
        journals = self.env["account.journal"].search([("company_id", "=", self.lodge_a.company_id.id)])
        self.assertTrue({"bank", "cash", "sale", "purchase"} <= set(journals.mapped("type")))
        self.assertEqual(treasury.charity_account_id.company_ids, self.lodge_a.company_id)
        self.assertNotIn(treasury.charity_account_id, journals.default_account_id)
        self.assertFalse(treasury.product_id.taxes_id)
        self.assertEqual(len(treasury.plan_ids), 1)
        for journal in journals.filtered(lambda j: j.type == "cash"):
            self.assertEqual(journal.inbound_payment_method_line_ids.payment_account_id, journal.default_account_id)

    def test_setup_by_hand(self):
        body = self._create_body("Lamp of the East", "56", self.type_lodge, self.grand)
        manager = self.env.ref("base.user_admin")
        manager.company_ids = [(4, body.company_id.id)]
        wizard = self.env["fraternity.treasury.setup"].with_user(manager).with_context(
            default_body_id=body.id, allowed_company_ids=body.company_id.ids
        )
        with Form(wizard) as form:
            form.chart_template = "generic_coa"
            form.acc_number = "ES9121000418450200051332"
        form.record.action_setup()
        treasury = self.env["fraternity.treasury"].search([("body_id", "=", body.id)])
        self.assertTrue(treasury)
        bank = self.env["account.journal"].search([("company_id", "=", body.company_id.id), ("type", "=", "bank")], limit=1)
        self.assertEqual(bank.bank_account_id.sanitized_acc_number, "ES9121000418450200051332")
        self.assertTrue(bank.bank_account_id.allow_out_payment, "Without this Odoo refuses to post the invoices")
        self._set_plan(treasury, 10.0)
        self._create_member("Gloria Este Mar", body, "5601")
        run = self.env["fraternity.dues.run"].with_company(body.company_id).create(
            {"body_id": body.id, "date_from": date(2026, 1, 1), "date_to": date(2026, 1, 31)}
        )
        run.action_prepare()
        run.action_issue()
        self.assertEqual(run.charge_ids.move_id.partner_bank_id, bank.bank_account_id)
        with self.assertRaises(AccessError):
            self.env["fraternity.treasury.setup"].with_user(self.user_treasurer_a).create({"body_id": self.lodge_a.id})

    def test_issue_without_a_treasury(self):
        body = self._create_body("Lamp of the West", "78", self.type_lodge, self.grand)
        run = self.env["fraternity.dues.run"].create({"body_id": body.id, "date_from": date(2026, 1, 1), "date_to": date(2026, 1, 31)})
        with self.assertRaises(UserError):
            run.action_prepare()
        member = self._create_member("Hugo Oeste Mar", body, "7801")
        with self.assertRaises(UserError):
            member.membership_ids._create_opening_balance(10.0, date(2026, 1, 1))

    def test_charity_fund(self):
        Entry = self._as(self.env["fraternity.charity.entry"], self.user_treasurer_a)
        collected = Entry.create({"amount": 80.0, "date": date(2026, 2, 3)})
        self.assertEqual(collected.body_id, self.lodge_a)
        collected.action_post()
        self.env.invalidate_all()
        self.assertEqual(self.treasury_a.charity_balance, 80.0)
        with self.assertRaises(ValidationError):
            Entry.create({"kind": "out", "amount": 10.0})
        with self.assertRaises(UserError):
            Entry.create({"kind": "out", "amount": 81.0, "concept": "Food bank"}).action_post()
        Entry.create({"kind": "out", "amount": 30.0, "concept": "Food bank", "date": date(2026, 2, 4)}).action_post()
        self.env.invalidate_all()
        self.assertEqual(self.treasury_a.charity_balance, 50.0)
        self.assertEqual(self.treasury_b.charity_balance, 0.0)
        self.assertFalse(collected.move_id.partner_id, "Nobody's name is recorded")
        with self.assertRaises(UserError):
            collected.amount = 5.0
        with self.assertRaises(UserError):
            collected.unlink()
        collected.action_cancel()
        self.assertEqual((collected.state, collected.move_id.state), ("cancelled", "cancel"))

    def test_report(self):
        capitation = self.env["fraternity.dues.plan"].create(
            {"name": "Capitation", "body_id": self.lodge_a.id, "amount": 5.0, "payee": "superior", "date_start": date(2026, 1, 1)}
        )
        self._membership(self.novice_a, self.lodge_a)._create_opening_balance(40.0, date(2025, 12, 31))
        self._issue(self.user_treasurer_a, date(2026, 1, 1), date(2026, 1, 31))
        self._issue(self.user_treasurer_a, date(2026, 2, 1), date(2026, 2, 28))
        first = self._charges(self._membership(self.master_a, self.lodge_a))[0].move_id
        self._pay(first, 30.0, self.user_treasurer_a, day=date(2026, 1, 15))
        second = self._charges(self._membership(self.scribe_a, self.lodge_a))[0].move_id
        self._pay(second, 10.0, self.user_treasurer_a, journal_type="bank", day=date(2026, 2, 10))
        self._as(self.env["fraternity.charity.entry"], self.user_treasurer_a).create({"amount": 80.0, "date": date(2026, 1, 20)}).action_post()
        report = self._as(self.env["fraternity.treasury.report"], self.user_treasurer_a).create(
            {"date_from": date(2026, 1, 1), "date_to": date(2026, 1, 31)}
        )
        data = report._get_data()
        self.assertEqual({row["name"]: (row["months"], row["issued"]) for row in data["dues"]}, {self.plan_a.name: (4, 100.0), capitation.name: (4, 20.0)})
        account = data["members"]
        self.assertEqual(
            [account[key] for key in ("opening", "issued", "credited", "collected", "pending")], [40.0, 120.0, 0.0, 30.0, 130.0]
        )
        self.assertEqual(data["charity"], {"opening": 0.0, "in": 80.0, "out": 0.0, "closing": 80.0})
        self.assertEqual(sum(row["closing"] for row in data["accounts"]), 30.0, "Cash; the charity fund goes apart")
        report.date_to = date(2026, 2, 28)
        account, accounts = report._get_data()["members"], report._get_data()["accounts"]
        self.assertEqual((account["collected"], account["pending"]), (40.0, 240.0))
        self.assertEqual(account["pending"], sum(self._membership(m, self.lodge_a).dues_balance for m in (self.master_a, self.scribe_a, self.purser_a, self.novice_a)))
        self.assertEqual(sum(row["closing"] for row in accounts), 40.0, "The transfer waits for the bank statement and is counted")

    def test_report_page_and_scope(self):
        self._issue(self.user_treasurer_a, date(2026, 1, 1), date(2026, 1, 31))
        for user in (self.user_treasurer_a, self.user_presiding_a, self.user_supervisor):
            with self.subTest(user.login):
                companies = user == self.user_supervisor
                report = self._as(self.env["fraternity.treasury.report"], user, all_companies=companies).create(
                    {"body_id": self.lodge_a.id, "date_from": date(2026, 1, 1), "date_to": date(2026, 1, 31)}
                )
                self.assertIn(self.plan_a.name, report.content)
                html = self.env["ir.actions.report"].with_user(user).with_context(allowed_company_ids=user.company_ids.ids)._render_qweb_html(
                    "fraternity_account.report_treasury", report.ids
                )[0].decode()
                self.assertIn(self.plan_a.name, html)
                for member in (self.novice_a, self.master_a):
                    self.assertNotIn(member.name, html, "The report has no names")
        # The officers of A read the form of the superior body, not its money.
        report = self._as(self.env["fraternity.treasury.report"], self.user_presiding_a).create({"body_id": self.grand.id})
        with self.assertRaises(AccessError):
            report.content  # noqa: B018
        with self.assertRaises(AccessError):
            self._as(self.env["fraternity.treasury.report"], self.user_secretary_a).create({"body_id": self.lodge_a.id})

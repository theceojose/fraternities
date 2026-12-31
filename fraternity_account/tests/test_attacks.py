"""What the treasurer could do, or read, with the requests of his browser.

Each case was possible, or gave a wrong amount, before the review.
"""

from datetime import date

from psycopg2.errors import UniqueViolation

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged
from odoo.tools import mute_logger

from odoo.addons.fraternity.tests.common import CANARY

from .common import FraternityAccountCommon


@tagged("post_install", "-at_install")
class TestAttacks(FraternityAccountCommon):
    def _refused(self, *args, error=UserError, **kwargs):
        with self.assertRaises(error) as caught, self.env.cr.savepoint():
            self._rpc(*args, **kwargs)
        self.env.invalidate_all()
        self.assertNotIn(CANARY.lower(), str(caught.exception).lower())
        return caught.exception

    # What the other body has ----------------------------------------------

    def test_the_number_of_an_entry_does_not_give_its_text(self):
        """Its name has the concept, the reference and the bank account."""
        self._issue(self.user_treasurer_b, date(2026, 1, 1), date(2026, 1, 31), body=self.lodge_b)
        move = self._charges(self._membership(self.purser_a, self.lodge_b)).move_id
        move.ref = f"{CANARY} ref"
        journal = move.journal_id
        journal.name = f"{CANARY} journal"
        account = self.env["res.partner.bank"].create({"acc_number": f"{CANARY} 1", "partner_id": self.master_b.partner_id.id})
        document = self.env["ir.attachment"].create({"name": f"{CANARY}.pdf", "raw": b"x", "res_model": "account.move", "res_id": move.id})
        user = self.user_treasurer_a
        for model, field, record in (
            ("account.move", "reversed_entry_id", move),
            ("account.move", "auto_post_origin_id", move),
            ("account.move", "journal_id", journal),
            ("account.move", "partner_bank_id", account),
            ("account.move", "message_main_attachment_id", document),
            ("account.move.send.wizard", "move_id", move),
            ("account.move.line", "move_id", move),
            ("account.payment", "partner_bank_id", account),
            ("mail.message", "account_audit_log_move_id", move),
        ):
            with self.subTest(model=model, field=field):
                spec = {field: {"fields": {"display_name": {}}}, "display_name": {}}
                self._refused(user, model, "create", [{field: record.id}])
                self._refused(user, model, "onchange", [], {field: record.id}, [field], spec)
                self._refused(user, model, "onchange", [], {}, [], spec, context={f"default_{field}": record.id})

    def test_a_filter_does_not_tell_who_else_invoices(self):
        """The contact is one for both bodies, and Odoo compares the numbers."""
        self._issue(self.user_treasurer_b, date(2026, 1, 1), date(2026, 1, 31), body=self.lodge_b)
        partner = self.purser_a.partner_id
        there = self._charges(self._membership(self.purser_a, self.lodge_b)).move_id
        there_bank = self._as(self.env["res.partner.bank"], self.user_treasurer_b).create({"acc_number": "B 1", "partner_id": partner.id})
        for domain in (
            [("invoice_ids", "!=", False)],
            [("invoice_ids", "in", there.ids)],
            [("bank_ids", "!=", False)],
            [("bank_ids", "in", there_bank.ids)],
        ):
            self.assertFalse(self._rpc(self.user_treasurer_a, "res.partner", "search", [("id", "=", partner.id), *domain]), domain)
        self._issue(self.user_treasurer_a, date(2026, 1, 1), date(2026, 1, 31))
        domain = [("id", "=", partner.id), ("invoice_ids", "!=", False)]
        self.assertTrue(self._rpc(self.user_treasurer_a, "res.partner", "search", domain))

    def test_the_contact_does_not_count_the_invoices_of_others(self):
        self._issue(self.user_treasurer_b, date(2026, 1, 1), date(2026, 1, 31), body=self.lodge_b)
        for user in (self.user_treasurer_a, self.user_secretary_a, self.user_presiding_a):
            [values] = self._rpc(user, "res.partner", "read", self.purser_a.partner_id.ids, ["customer_rank", "supplier_rank"])
            self.assertFalse(values["customer_rank"] or values["supplier_rank"])

    def test_the_bank_account_of_a_member_is_of_whoever_wrote_it(self):
        partner = self.purser_a.partner_id
        a, b = self.user_treasurer_a, self.user_treasurer_b
        [there] = self._rpc(b, "res.partner.bank", "create", [{"acc_number": "ES 111", "partner_id": partner.id}])
        self.assertFalse(self._rpc(a, "res.partner.bank", "search", [("partner_id", "=", partner.id)]))
        self._refused(a, "res.partner.bank", "read", [there], ["acc_number", "create_uid"])
        self._refused(a, "res.partner.bank", "write", [there], {"acc_number": "ES 999"})
        # The same number again: no error tells that the other one has it.
        [here] = self._rpc(a, "res.partner.bank", "create", [{"acc_number": "ES 111", "partner_id": partner.id}])
        self.assertFalse(self._rpc(a, "res.partner.bank", "read", [here], ["duplicate_bank_partner_ids"])[0]["duplicate_bank_partner_ids"])
        # And the reconciliation of the bank takes its own.
        Bank = self._as(self.env["res.partner.bank"], a)
        company = self.lodge_a.company_id
        self.assertEqual(Bank._find_or_create_bank_account("ES 111", partner.with_env(Bank.env), company).id, here)
        [other] = self._rpc(b, "res.partner.bank", "create", [{"acc_number": "ES 222", "partner_id": partner.id}])
        found = Bank._find_or_create_bank_account("ES 222", partner.with_env(Bank.env), company)
        self.assertNotEqual(found.id, other)
        self.assertEqual(found.sudo().fraternity_company_id, company)

    def test_letters_sent_by_post_are_of_each_body(self):
        """Odoo shows every internal user the name and the address of all."""
        if "snailmail.letter" not in self.env:
            self.skipTest("The letters by post are not installed")
        self._issue(self.user_treasurer_b, date(2026, 1, 1), date(2026, 1, 31), body=self.lodge_b)
        move = self._charges(self._membership(self.master_b, self.lodge_b)).move_id
        letter = self.env["snailmail.letter"].with_company(self.lodge_b.company_id).create(
            {"model": "account.move", "res_id": move.id, "partner_id": move.partner_id.id}
        )
        for user in (self.user_secretary_a, self.user_treasurer_a, self.user_presiding_a):
            self.assertFalse(self._rpc(user, "snailmail.letter", "search", []))
            self._refused(user, "snailmail.letter", "read", letter.ids, ["partner_id"])
        self.assertEqual(self._rpc(self.user_treasurer_b, "snailmail.letter", "search", []), letter.ids)

    def test_budgets_and_reports_are_not_for_everybody(self):
        """The modules of OCA open them to any internal user."""
        found = 0
        for model, values in (
            ("mis.report", {"name": "x"}),
            ("mis.report.style", {"name": "x"}),
            ("account.age.report.configuration", {"name": "x", "line_ids": [(0, 0, {"name": "x", "inferior_limit": 30})]}),
            ("crossovered.budget", {"name": "x", "date_from": "2026-01-01", "date_to": "2026-12-31"}),
        ):
            if model not in self.env:
                continue
            found += 1
            record = self.env[model].with_company(self.lodge_a.company_id).create(values)
            for user in (self.user_secretary_a, self.user_presiding_a):
                self.assertFalse(self._as(self.env[model], user)._filtered_access("read"), model)
                self.assertFalse(self._as(record, user)._filtered_access("read"), model)
            for user in (self.user_secretary_a, self.user_presiding_a, self.user_supervisor):
                self.assertFalse(self._as(record, user)._filtered_access("write"), model)
        if not found:
            self.skipTest("None of these modules is installed")

    # Protected states -----------------------------------------------------

    def test_defaults_do_not_choose_a_state(self):
        user = self.user_treasurer_a
        for model, field, value, values, expected in (
            ("fraternity.charity.entry", "state", "posted", {"amount": 5.0}, "draft"),
            ("fraternity.dues.run", "state", "done", {}, "draft"),
        ):
            [record] = self._rpc(user, model, "create", [values], context={f"default_{field}": value})
            self.assertEqual(self.env[model].browse(record)[field], expected, model)
            self._rpc(user, "ir.default", "set", model, field, value, True)
            [record] = self._rpc(user, model, "create", [values])
            self.assertEqual(self.env[model].browse(record)[field], expected, model)

    def test_a_default_does_not_free_a_new_member_from_the_dues(self):
        user = self.user_secretary_a
        self._rpc(user, "ir.default", "set", "fraternity.membership", "dues_opening_date", "2099-01-01", True)
        [wizard] = self._rpc(
            user, "fraternity.member.add.wizard", "create", [{"name": "Hugo Prueba Sol", "date_joined": "2020-01-01", "number": "1700"}]
        )
        self._rpc(user, "fraternity.member.add.wizard", "action_add", [wizard])
        member = self.env["fraternity.member"].search([("name", "=", "Hugo Prueba Sol")])
        self.assertTrue(member.membership_ids)
        self.assertFalse(member.membership_ids.dues_opening_date)

    # Amounts --------------------------------------------------------------

    def test_the_charity_fund_is_never_below_zero(self):
        Entry = self._as(self.env["fraternity.charity.entry"], self.user_treasurer_a)
        collected = Entry.create({"amount": 100.0})
        collected.action_post()
        given = Entry.create([{"kind": "out", "amount": 80.0, "concept": "Food bank"} for _index in range(2)])
        with self.assertRaises(UserError), self.env.cr.savepoint():
            given.action_post()  # both at once: each one alone fits
        self.env.invalidate_all()
        given[0].action_post()
        with self.assertRaises(UserError):
            collected.action_cancel()
        self.env.invalidate_all()
        self.assertEqual(self.treasury_a.charity_balance, 20.0)

    def test_the_entry_of_the_charity_fund_is_not_changed_by_hand(self):
        entry = self._as(self.env["fraternity.charity.entry"], self.user_treasurer_a).create({"amount": 100.0})
        entry.action_post()
        self._refused(self.user_treasurer_a, "account.move", "button_draft", entry.move_id.ids)
        self.assertEqual(entry.move_id.state, "posted")
        entry.action_cancel()
        self.assertEqual(entry.move_id.state, "cancel")

    def test_a_proposal_belongs_to_its_months(self):
        """The issue said March, and the invoices, January."""
        run = self._run(self.user_treasurer_a, date(2026, 1, 1), date(2026, 1, 31))
        self.assertTrue(run.charge_ids)
        run.write({"date_from": date(2026, 3, 1), "date_to": date(2026, 3, 31)})
        self.assertFalse(run.charge_ids)
        run.action_issue()
        self.assertEqual(set(run.charge_ids.mapped("month")), {date(2026, 3, 1)})
        self.assertIn("2026", run.charge_ids[0].invoice_line_id.name)

    def test_a_forgotten_proposal_does_not_hide_its_months(self):
        """The automatic issue left out January for ever, and said nothing."""
        user = self.user_treasurer_a
        forgotten = self._run(user, date(2026, 1, 1), date(2026, 1, 31))
        run = self._issue(user, date(2026, 1, 1), date(2026, 2, 28))
        self.assertEqual(set(run.charge_ids.mapped("month")), {date(2026, 1, 1), date(2026, 2, 1)})
        with self.assertRaises(UserError):  # and nobody pays January twice
            forgotten.action_issue()
        membership = self._membership(self.novice_a, self.lodge_a)
        self.assertEqual(self._charges(membership).mapped("month"), [date(2026, 1, 1), date(2026, 2, 1)])

    def test_an_invoice_of_dues_stays_with_its_member(self):
        """The debt went to another member, and nobody asked the first one again."""
        self._issue(self.user_treasurer_a, date(2026, 1, 1), date(2026, 1, 31))
        move = self._as(self._charges(self._membership(self.novice_a, self.lodge_a)).move_id, self.user_treasurer_a)
        move.button_draft()
        for values in (
            {"partner_id": self.master_a.partner_id.id},
            {"fraternity_membership_id": self._membership(self.master_a, self.lodge_a).id},
        ):
            with self.assertRaises(ValidationError), self.env.cr.savepoint():
                move.write(values)
                self.env.flush_all()
            self.env.invalidate_all()

    def test_cancel_and_issue_again_with_another_price(self):
        user, membership = self.user_treasurer_a, self._membership(self.novice_a, self.lodge_a)
        self._issue(user, date(2026, 1, 1), date(2026, 3, 31))
        move = self._as(self._charges(membership).move_id, user)
        wizard = move.env["account.move.reversal"].with_context(active_model="account.move", active_ids=move.ids)
        # "Reverse and create invoice" lost the count of the months.
        with self.assertRaises(UserError):
            wizard.create({"journal_id": move.journal_id.id}).modify_moves()
        move.button_draft()
        move.button_cancel()
        self.assertFalse(self._charges(membership))
        self.plan_a.amount = 30.0
        run = self._issue(user, date(2026, 1, 1), date(2026, 3, 31))
        self.assertEqual(run.charge_ids.membership_id, membership)
        self.env.invalidate_all()
        figures = self._figures(membership)
        self.assertEqual((figures["balance"], figures["months"]), (90.0, 3))
        # The invoice that was cancelled cannot come back beside the new one.
        with self.assertRaises(UniqueViolation), mute_logger("odoo.sql_db"), self.env.cr.savepoint():
            move.button_draft()
            self.env.flush_all()

    def test_a_credit_note_forgives_and_is_not_charged_again(self):
        user, membership = self.user_treasurer_a, self._membership(self.novice_a, self.lodge_a)
        self._issue(user, date(2026, 1, 1), date(2026, 1, 31))
        move = self._as(self._charges(membership).move_id, user)
        wizard = move.env["account.move.reversal"].with_context(active_model="account.move", active_ids=move.ids)
        action = wizard.create({"journal_id": move.journal_id.id}).refund_moves()
        credit = move.browse(action["res_id"])
        if credit.state == "draft":
            credit.action_post()
        self.env.invalidate_all()
        figures = self._figures(membership)
        self.assertEqual((figures["balance"], figures["review"], figures["months"]), (0.0, 0.0, 0))
        self.assertFalse(self._run(user, date(2026, 1, 1), date(2026, 1, 31)).charge_ids)

    def test_supervision_does_not_reach_these_buttons(self):
        self._issue(self.user_treasurer_a, date(2026, 1, 1), date(2026, 1, 31))
        move = self._charges(self._membership(self.novice_a, self.lodge_a)).move_id
        self._refused(self.user_supervisor, "account.move", "button_draft", move.ids, error=AccessError)

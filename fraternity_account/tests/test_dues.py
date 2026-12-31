from datetime import date
from unittest.mock import patch

from dateutil.relativedelta import relativedelta
from freezegun import freeze_time
from psycopg2 import IntegrityError

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged
from odoo.tools import mute_logger

from .common import FraternityAccountCommon


@tagged("post_install", "-at_install")
class TestDues(FraternityAccountCommon):
    def test_issue_twice_never_charges_twice(self):
        first = self._issue(self.user_treasurer_a, date(2026, 1, 1), date(2026, 1, 31))
        self.assertEqual(first.member_count, 4)
        self.assertEqual(first.amount_total, 100.0)
        self.assertEqual(set(first.charge_ids.move_id.mapped("state")), {"posted"})
        second = self._run(self.user_treasurer_a, date(2026, 1, 1), date(2026, 1, 31))
        self.assertFalse(second.charge_ids)
        with self.assertRaises(UserError):
            second.action_issue()
        # A longer issue only takes the months that are missing.
        third = self._issue(self.user_treasurer_a, date(2026, 1, 1), date(2026, 3, 31))
        self.assertEqual({charge.month.month for charge in third.charge_ids}, {2, 3})
        with self.assertRaises(UserError):
            first.action_issue()

    @mute_logger("odoo.sql_db")
    def test_database_refuses_the_same_month(self):
        """Two issues at the same time: the second one fails, never doubles."""
        run = self._issue(self.user_treasurer_a, date(2026, 1, 1), date(2026, 1, 31))
        charge = run.charge_ids[0].sudo()
        other = self._issue(self.user_treasurer_a, date(2026, 2, 1), date(2026, 2, 28))
        with self.assertRaises(IntegrityError), self.env.cr.savepoint():
            charge.copy({"invoice_line_id": other.charge_ids[0].invoice_line_id.id, "run_id": False})
            self.env.flush_all()

    def test_one_invoice_keeps_the_months(self):
        run = self._issue(self.user_treasurer_a, date(2026, 1, 1), date(2026, 12, 31))
        membership = self._membership(self.novice_a, self.lodge_a)
        charges = run.charge_ids.filtered(lambda c: c.membership_id == membership)
        self.assertEqual(len(charges), 12)
        self.assertEqual(len(charges.move_id), 1)
        move = charges.move_id
        self.assertEqual(move.amount_total, 300.0)
        self.assertFalse(move.invoice_line_ids.tax_ids, "Dues carry no tax by default")
        self.assertEqual(move.fraternity_membership_id, membership)
        self.assertNotIn(self.novice_a.name, " ".join(move.line_ids.mapped(lambda l: l.name or "")))
        self.assertEqual(move.company_id, self.lodge_a.company_id)

    def test_yearly_amount_is_shared_out(self):
        self.plan_a.write({"amount": 100.0, "period": "yearly"})
        amounts = [self.plan_a._get_month_amount(date(2026, month, 1)) for month in range(1, 13)]
        self.assertAlmostEqual(sum(amounts), 100.0)
        self.assertTrue(all(8.3 <= amount <= 8.4 for amount in amounts))
        self.plan_a.period = "quarterly"
        amounts = [self.plan_a._get_month_amount(date(2026, month, 1)) for month in range(4, 7)]
        self.assertAlmostEqual(sum(amounts), 100.0)

    def test_closing_case(self):
        """Exemption, mid-year join, partial payment and leaver with debt."""
        late = self._create_member("Elena Norte Paz", self.lodge_a, "1005", since=date(2026, 6, 10))
        honorary = self._create_member("Fermin Norte Luz", self.lodge_a, "1006", kind="honorary")
        self.env["fraternity.dues.exemption"].create(
            {"membership_id": self._membership(self.scribe_a, self.lodge_a).id, "date_start": date(2026, 4, 1), "date_end": date(2026, 9, 30)}
        )
        leaver = self._membership(self.novice_a, self.lodge_a)
        self._issue(self.user_treasurer_a, date(2026, 1, 1), date(2026, 6, 30))
        # He leaves in September without paying; an exclusion does not wait for the debt.
        self._move(leaver, "fraternity.movement_type_exclusion", day=date(2026, 9, 15), reason="Unpaid")
        self._issue(self.user_treasurer_a, date(2026, 1, 1), date(2026, 12, 31))
        balances = {
            "whole year": (self.master_a, 300.0),
            "exempt from April to September": (self.scribe_a, 150.0),
            "joined on June 10: from July": (late, 150.0),
            "honorary": (honorary, 0.0),
            "left on September 15: until September": (self.novice_a, 225.0),
        }
        for case, (member, amount) in balances.items():
            with self.subTest(case):
                self.assertEqual(self._figures(self._membership(member, self.lodge_a))["balance"], amount)
        # Partial payment: 60 of the first invoice, of 150.
        paid = self._membership(self.master_a, self.lodge_a)
        first = self._charges(paid)[0].move_id
        self._pay(first, 60.0, self.user_treasurer_a)
        self.assertEqual(self._figures(paid)["balance"], 240.0)
        pending = {charge.month.month: charge.amount_residual for charge in self._charges(paid) if charge.move_id == first}
        self.assertEqual(pending, {1: 0.0, 2: 0.0, 3: 15.0, 4: 25.0, 5: 25.0, 6: 25.0})

    def test_member_of_two_bodies(self):
        self._issue(self.user_treasurer_a, date(2026, 1, 1), date(2026, 2, 28))
        self._issue(self.user_treasurer_b, date(2026, 1, 1), date(2026, 2, 28), body=self.lodge_b)
        here, there = (self._membership(self.purser_a, body) for body in (self.lodge_a, self.lodge_b))
        self.assertEqual((self._figures(here)["balance"], self._figures(there)["balance"]), (50.0, 80.0))
        self._pay(self._charges(here).move_id, 50.0, self.user_treasurer_a)
        self.assertEqual((here.dues_status, there.dues_status), ("ok", "debt"))
        self.assertEqual((self._figures(here)["balance"], self._figures(there)["balance"]), (0.0, 80.0))
        self.assertTrue(here.in_good_standing)
        self.assertFalse(there.in_good_standing)

    def test_leave_does_not_pay(self):
        membership = self._membership(self.novice_a, self.lodge_a)
        self._move(membership, "fraternity.movement_type_leave", day=date(2026, 3, 1), date_end=date(2026, 5, 31), reason="Work")
        self._move(membership, "fraternity.movement_type_return", day=date(2026, 6, 1))
        self._issue(self.user_treasurer_a, date(2026, 1, 1), date(2026, 7, 31))
        self.assertEqual([charge.month.month for charge in self._charges(membership)], [1, 2, 6, 7])

    def test_exempt_by_age_and_years(self):
        self.novice_a.birth_date = date(1956, 5, 20)
        self.plan_a.exempt_age = 70
        self._issue(self.user_treasurer_a, date(2026, 1, 1), date(2026, 12, 31))
        self.assertEqual([c.month.month for c in self._charges(self._membership(self.novice_a, self.lodge_a))], [1, 2, 3, 4, 5])
        plan = self.env["fraternity.dues.plan"].create(
            {"name": "Insurance", "body_id": self.lodge_a.id, "amount": 3.0, "date_start": date(2026, 1, 1), "exempt_years": 6}
        )
        # Everybody joined on January 15, 2020: six years later nobody pays.
        run = self._run(self.user_treasurer_a, date(2026, 1, 1), date(2026, 12, 31), plan_ids=[(6, 0, plan.ids)])
        self.assertEqual({charge.month.month for charge in run.charge_ids}, {1})

    def test_overdue_by_instalment(self):
        """Odoo writes in the invoice the date of the last instalment."""
        term = self.env["account.payment.term"].create(
            {
                "name": "Two halves",
                "company_id": self.lodge_a.company_id.id,
                "line_ids": [
                    (0, 0, {"value": "percent", "value_amount": 50, "nb_days": 0}),
                    (0, 0, {"value": "percent", "value_amount": 50, "nb_days": 180}),
                ],
            }
        )
        with freeze_time("2026-04-10"):
            self._issue(self.user_treasurer_a, date(2026, 1, 1), date(2026, 12, 31), payment_term_id=term.id)
            membership = self._membership(self.novice_a, self.lodge_a)
            move = self._charges(membership).move_id
            self.assertGreater(move.invoice_date_due, date(2026, 4, 10))
            figures = self._figures(membership)
            self.assertEqual((figures["balance"], figures["overdue"], figures["status"]), (300.0, 150.0, "debt"))
            self.assertEqual(figures["months"], 4, "January to April; the later ones have not arrived")
            self._pay(move, 150.0)
            self.assertEqual(self._figures(membership)["status"], "ok")

    def test_unmatched_payment_is_not_debt(self):
        self._issue(self.user_treasurer_a, date(2026, 1, 1), date(2026, 1, 31))
        membership = self._membership(self.novice_a, self.lodge_a)
        self._loose_payment(self.novice_a, self.lodge_a, 10.0)
        self.assertEqual(self._figures(membership)["status"], "debt")
        self._loose_payment(self.novice_a, self.lodge_a, 15.0)
        figures = self._figures(membership)
        self.assertEqual((figures["status"], figures["review"], figures["balance"]), ("review", 25.0, 25.0))
        self.env.invalidate_all()
        self.assertTrue(membership.in_good_standing)

    def test_statement_line_waiting_is_to_review(self):
        self._issue(self.user_treasurer_a, date(2026, 1, 1), date(2026, 1, 31))
        bank = self.env["account.journal"].search([("company_id", "=", self.lodge_a.company_id.id), ("type", "=", "bank")], limit=1)
        self.env["account.bank.statement.line"].create(
            {"journal_id": bank.id, "date": date(2026, 1, 20), "amount": 25.0, "payment_ref": "Transfer", "partner_id": self.novice_a.partner_id.id}
        )
        self.assertEqual(self._figures(self._membership(self.novice_a, self.lodge_a))["status"], "review")

    def test_search_by_status(self):
        self._issue(self.user_treasurer_a, date(2026, 1, 1), date(2026, 1, 31))
        paid, review = (self._membership(m, self.lodge_a) for m in (self.master_a, self.scribe_a))
        self._pay(self._charges(paid).move_id, 25.0)
        self._loose_payment(self.scribe_a, self.lodge_a, 25.0)
        Membership = self._as(self.env["fraternity.membership"], self.user_secretary_a)
        everyone = Membership.search([])
        debt = Membership.search([("dues_status", "=", "debt")])
        self.assertEqual(debt.member_id, self.purser_a | self.novice_a)
        self.assertEqual(Membership.search([("dues_status", "=", "review")]), review)
        self.assertEqual(Membership.search([("dues_status", "=", "ok")]), paid)
        self.assertEqual(Membership.search([("dues_status", "!=", "debt")]), everyone - debt)
        self.assertEqual(Membership.search([("in_good_standing", "=", True)]), everyone - debt)
        self.assertEqual(Membership.search([("in_good_standing", "=", False)]), debt)

    # Corrections -----------------------------------------------------------

    def test_undo(self):
        run = self._issue(self.user_treasurer_a, date(2026, 1, 1), date(2026, 1, 31))
        run.action_undo()
        self.assertEqual(set(run.charge_ids.mapped("state")), {"cancelled"})
        again = self._issue(self.user_treasurer_a, date(2026, 1, 1), date(2026, 1, 31))
        self.assertEqual(len(again.charge_ids), 4)
        self._pay(again.charge_ids[0].move_id, 5.0)
        with self.assertRaises(UserError):
            again.action_undo()
        # The cancelled invoice cannot come back: the month would be double.
        with self.assertRaises(Exception), mute_logger("odoo.sql_db"), self.env.cr.savepoint():
            run.charge_ids.move_id.button_draft()
            self.env.flush_all()

    def test_dues_invoice_is_not_changed_by_hand(self):
        run = self._issue(self.user_treasurer_a, date(2026, 1, 1), date(2026, 1, 31))
        move = run.charge_ids[0].move_id
        move.button_draft()
        with self.assertRaises(ValidationError):
            move.invoice_line_ids.price_unit = 1.0
        with self.assertRaises(UserError):
            move.unlink()

    def test_credit_months_charged_in_advance(self):
        self._issue(self.user_treasurer_a, date(2026, 1, 1), date(2026, 12, 31))
        membership = self._membership(self.novice_a, self.lodge_a)
        self._pay(self._charges(membership).move_id, 300.0)
        self._move(membership, "fraternity.movement_type_resignation", day=date(2026, 9, 30))
        tasks = membership.activity_ids.filtered(lambda a: a.user_id == self.user_treasurer_a)
        self.assertEqual(len(tasks), 1)
        self._as(membership, self.user_treasurer_a).action_credit_unowed()
        self.assertEqual([charge.month.month for charge in self._charges(membership)], list(range(1, 10)))
        figures = self._figures(membership)
        self.assertEqual((figures["balance"], figures["review"]), (0.0, 75.0))
        with self.assertRaises(UserError):
            self._as(membership, self.user_treasurer_a).action_credit_unowed()
        with self.assertRaises(AccessError):
            self._as(membership, self.user_secretary_a).action_credit_unowed()

    def test_credit_of_an_unpaid_receipt(self):
        self._issue(self.user_treasurer_a, date(2026, 1, 1), date(2026, 12, 31))
        membership = self._membership(self.novice_a, self.lodge_a)
        self._move(membership, "fraternity.movement_type_exclusion", day=date(2026, 9, 30), reason="Unpaid")
        self._as(membership, self.user_treasurer_a).action_credit_unowed()
        figures = self._figures(membership)
        self.assertEqual((figures["balance"], figures["review"], figures["months"]), (225.0, 0.0, 9))

    # Debt and movements ----------------------------------------------------

    def test_debt_blocks_the_resignation(self):
        self._issue(self.user_treasurer_a, date(2026, 1, 1), date(2026, 12, 31))
        membership = self._membership(self.novice_a, self.lodge_a)
        movement = self._as(self.env["fraternity.movement"], self.user_secretary_a).create(
            {
                "membership_id": membership.id,
                "type_id": self.env.ref("fraternity.movement_type_resignation").id,
                "date_effective": date(2026, 6, 30),
            }
        )
        with self.assertRaises(ValidationError):
            movement.action_confirm()
        # Six months are owed: the rest of the year does not hold him.
        self._pay(self._charges(membership).move_id, 150.0)
        movement.action_confirm()
        self.assertEqual(movement.state, "done")

    def test_debt_blocks_the_transfer_and_is_not_told(self):
        membership = self._membership(self.novice_a, self.lodge_a)
        Transfer = self._as(self.env["fraternity.transfer"], self.user_secretary_a)
        transfer = Transfer.create({"membership_id": membership.id, "destination_number": "34"})
        transfer.action_request()
        self._issue(self.user_treasurer_a, date(2026, 1, 1), date(2026, 1, 31))
        own, other = (self._as(transfer, user) for user in (self.user_secretary_a, self.user_secretary_b))
        with self.assertRaises(ValidationError) as origin:
            Transfer.create({"membership_id": membership.id, "destination_number": "34"}).action_request()
        with self.assertRaises(ValidationError) as destination:
            other.action_accept()
        self.assertNotEqual(str(origin.exception), str(destination.exception))
        self.assertEqual(own.state, "requested")

    def test_removal_is_proposed_once(self):
        membership = self._membership(self.novice_a, self.lodge_a)
        self._issue(self.user_treasurer_a, date(2026, 1, 1), date(2026, 2, 28))
        self.treasury_a._follow_up()
        self.assertFalse(membership.dues_removal_on)
        self._issue(self.user_treasurer_a, date(2026, 3, 1), date(2026, 3, 31))
        self.env.invalidate_all()
        self.treasury_a._follow_up()
        tasks = membership.activity_ids.filtered(lambda a: a.user_id == self.user_secretary_a)
        self.assertEqual(len(tasks), 1)
        self.assertEqual(membership.state, "active", "Nobody is removed automatically")
        tasks.unlink()
        self.treasury_a._follow_up()
        self.assertFalse(membership.activity_ids.filtered(lambda a: a.user_id == self.user_secretary_a))
        for move in self._charges(membership).move_id:
            self._pay(move, move.amount_residual)
        self.env.invalidate_all()
        self.treasury_a._follow_up()
        self.assertFalse(membership.dues_removal_on)

    # Automatic issue -------------------------------------------------------

    def _run_cron(self, method="_cron_issue_dues"):
        with patch.object(self.env.registry["ir.cron"], "_commit_progress", return_value=100.0) as progress:
            getattr(self.env["fraternity.treasury"], method)()
        return progress

    @freeze_time("2026-05-14")
    def test_cron(self):
        self.treasury_a.issue_auto = "monthly"
        self.treasury_b.issue_auto = "yearly"
        self._run_cron()
        self.assertEqual([c.month.month for c in self._charges(self._membership(self.novice_a, self.lodge_a))], [1, 2, 3, 4, 5])
        there = self._charges(self._membership(self.master_b, self.lodge_b))
        self.assertEqual((len(there), len(there.move_id)), (12, 1))
        runs = self.env["fraternity.dues.run"].search_count([])
        self._run_cron()
        self.assertEqual(self.env["fraternity.dues.run"].search_count([]), runs, "Nothing new the second day")

    @freeze_time("2026-05-14")
    @mute_logger("odoo.addons.fraternity_account.models.fraternity_treasury")
    def test_cron_failure_does_not_stop_the_others(self):
        self.treasury_a.issue_auto = "monthly"
        self.treasury_b.issue_auto = "monthly"
        issue = type(self.env["fraternity.treasury"])._issue_due

        def fail_in_a(treasury):
            if treasury == self.treasury_a:
                raise UserError("Broken on purpose")
            return issue(treasury)

        with patch.object(self.env.registry["fraternity.treasury"], "_issue_due", fail_in_a):
            progress = self._run_cron()
        self.assertEqual(progress.call_count, 1 + len(self.env["fraternity.treasury"].search([("issue_auto", "!=", "no")])))
        self.assertFalse(self._charges(self._membership(self.novice_a, self.lodge_a)))
        self.assertTrue(self._charges(self._membership(self.master_b, self.lodge_b)))
        self.assertTrue(self.lodge_a.activity_ids.filtered(lambda a: a.user_id == self.user_treasurer_a))

    # Opening balance -------------------------------------------------------

    def test_the_import_posts_the_opening_debt(self):
        """The secretary loads the list; the debt becomes an entry."""
        membership = self._membership(self.novice_a, self.lodge_a)
        loader = self._as(self.env["fraternity.member.loader"], self.user_secretary_a)
        self.assertTrue(loader._import_opening_balance(membership, 45.5, date(2026, 3, 31)))
        self.assertEqual(membership.dues_opening_move_id.amount_total, 45.5)

    def test_who_owed_nothing_is_charged_from_the_same_day(self):
        """The plan begins in January, and the balances of the list are of the end of March."""
        loader = self._as(self.env["fraternity.member.loader"], self.user_secretary_a)
        row = {**loader._new_row(), "kind": "principal", "date_joined": date(2020, 1, 15), "action": "new"}
        rows = [{**row, "row": 2, "name": "Nadia Norte Luz", "debt": 0.0}, {**row, "row": 3, "name": "Olga Norte Mar", "debt": 45.5}]
        memberships, _requests, without_debt = loader._load(self.lodge_a, rows, date(2026, 3, 31))
        self.assertFalse(without_debt)
        self.assertEqual(memberships.sudo().mapped("dues_opening_date"), [date(2026, 3, 31)] * 2)
        self._issue(self.user_treasurer_a, date(2026, 1, 1), date(2026, 5, 31))
        for membership in memberships:
            self.assertEqual([charge.month.month for charge in self._charges(membership)], [4, 5], membership.member_name)
        # Nobody chooses to be free for years.
        with self.assertRaises(UserError):
            loader._load(self.lodge_a, [{**rows[0], "name": "Quima Norte Rey"}], date.today() + relativedelta(months=2))
        # Without a treasury there are no dues yet.
        memberships, _requests, _without = self.env["fraternity.member.loader"]._load(self.grand, [{**rows[0], "name": "Pilar Alta Luz"}], date(2026, 3, 31))
        self.assertFalse(memberships.sudo().dues_opening_date)

    def test_opening_balance(self):
        membership = self._membership(self.novice_a, self.lodge_a)
        move = membership._create_opening_balance(120.0, date(2026, 3, 31))
        self.assertEqual((move.state, move.amount_total, move.fraternity_membership_id), ("posted", 120.0, membership))
        self.assertEqual(move.invoice_line_ids.account_id.account_type, "equity", "It is not income of this year")
        self.assertEqual(self._figures(membership)["status"], "debt")
        self.assertEqual(membership._create_opening_balance(120.0, date(2026, 3, 31)), move, "Loading twice changes nothing")
        with self.assertRaises(UserError):
            membership._create_opening_balance(90.0, date(2026, 3, 31))
        # The months up to that day are in the balance.
        self._issue(self.user_treasurer_a, date(2026, 1, 1), date(2026, 5, 31))
        self.assertEqual([charge.month.month for charge in self._charges(membership)], [4, 5])
        # In favour of the member.
        other = self._membership(self.scribe_a, self.lodge_a)
        other._create_opening_balance(-30.0, date(2026, 3, 31))
        self.assertEqual(self._figures(other)["review"], 30.0)
        # The secretary loads the list and has no accounting rights.
        mine = self._as(self._membership(self.master_a, self.lodge_a), self.user_secretary_a)
        mine._create_opening_balance(10.0, date(2026, 3, 31))
        self.assertEqual(mine.dues_balance, 10.0 + 25.0 * 5, "What was charged before stays")
        with self.assertRaises(AccessError):
            mine.write({"dues_opening_date": date(2026, 1, 1)})

    def test_months_before_the_start_are_not_charged(self):
        self.plan_a.date_start = date(2026, 1, 1) + relativedelta(months=5)
        run = self._run(self.user_treasurer_a, date(2026, 1, 1), date(2026, 7, 31))
        self.assertEqual({charge.month.month for charge in run.charge_ids}, {6, 7})

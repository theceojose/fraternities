from datetime import date
from unittest.mock import patch

from freezegun import freeze_time

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged
from odoo.tools.misc import format_date

from .common import FraternityGrandCommon


@tagged("post_install", "-at_install")
class TestCapita(FraternityGrandCommon):
    """Lodge A: Arturo, Benito, Carlos and Diego. Lodge B: two principal
    members, and Carlos as a secondary one. Lodge C, of the province: two."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.treasury = cls.grand._setup_treasury(chart_template="generic_coa")
        Rate = cls.env["fraternity.capita.rate"]
        cls.rate_old = Rate.create({"name": "Fifty years", "body_id": cls.grand.id, "amount": 0.0, "min_years": 50, "sequence": 1, "date_from": date(2026, 1, 1)})
        cls.rate = Rate.create({"name": "Members", "body_id": cls.grand.id, "amount": 8.0, "sequence": 5, "date_from": date(2026, 1, 1)})

    def _run(self, month, user=None, body=None):
        run = self._as(self.env["fraternity.capita.run"], user or self.user_grand_treasurer).create({"body_id": (body or self.grand).id, "month": month})
        run.action_prepare()
        return run

    def _issue(self, month, **kwargs):
        run = self._run(month, **kwargs)
        run.action_issue()
        return run

    def _statement(self, run, body):
        return run.sudo().statement_ids.filtered(lambda s: s.body_id == body)

    def _lines(self, run, body):
        return {(line.month.month, line.rate_id.name): line.quantity for line in self._statement(run, body).line_ids}

    def test_month_by_month(self):
        """An admission, a leave, an exempt member and a movement recorded late."""
        lodge = self.lodge_a
        with freeze_time("2026-03-01"):
            march = self._issue("2026-03-01")
        self.assertEqual(self._lines(march, lodge), {(3, "Members"): 4})
        self.assertEqual(self._lines(march, self.lodge_b), {(3, "Members"): 2}, "The secondary member is charged once, in his lodge")
        self.assertEqual(self._statement(march, lodge).amount, 32.0)
        with freeze_time("2026-03-10"):
            # He joins in the middle of the month, so he pays from the next one.
            new = self._create_member("Oscar Norte Lago", lodge, "1010", (self.degree_1,), since=date(2026, 3, 10))
        with freeze_time("2026-04-01"):
            april = self._issue("2026-04-01")
        self.assertEqual(self._lines(april, lodge), {(4, "Members"): 5})
        with freeze_time("2026-04-20"):
            # On leave from the 15th: April is his, May is not.
            self._move(self._membership(new, lodge), "fraternity.movement_type_leave", day=date(2026, 4, 15), date_end=date(2026, 12, 31), reason="Work abroad")
            # Fifty years in the order on the 1st of May.
            self.master_a.award_ids.sorted("date")[0].sudo().date = date(1976, 4, 30)
        with freeze_time("2026-05-01"):
            may = self._issue("2026-05-01")
        self.assertEqual(self._lines(may, lodge), {(5, "Members"): 3, (5, "Fifty years"): 1})
        self.assertEqual(self._statement(may, lodge).amount, 24.0)
        with freeze_time("2026-05-15"):
            # Recorded late: he resigned on the 20th of March.
            self._move(self._membership(self.novice_a, lodge), "fraternity.movement_type_resignation", day=date(2026, 3, 20))
        with freeze_time("2026-06-01"):
            june = self._issue("2026-06-01")
        self.assertEqual(
            self._lines(june, lodge), {(6, "Members"): 2, (6, "Fifty years"): 1, (5, "Members"): -1, (4, "Members"): -1}
        )
        statement = self._statement(june, lodge)
        self.assertEqual((statement.amount, statement.corrections), (0.0, -16.0))
        with freeze_time("2026-07-01"):
            july = self._issue("2026-07-01")
        self.assertEqual(self._lines(july, lodge), {(7, "Members"): 2, (7, "Fifty years"): 1}, "A correction is charged once")
        moves = (march | april | may | june | july).sudo().statement_ids.filtered(lambda s: s.body_id == lodge).move_id
        self.assertEqual(sum(moves.mapped("amount_total_signed")), 32.0 + 40.0 + 24.0 + 0.0 + 16.0)

    def test_the_invoice_has_numbers_and_no_names(self):
        run = self._issue("2026-03-01")
        move = self._statement(run, self.lodge_a).move_id
        self.assertEqual((move.state, move.partner_id, move.company_id), ("posted", self.lodge_a.company_id.partner_id, self.grand.company_id))
        text = " ".join(move.invoice_line_ids.mapped("name"))
        self.assertEqual(text, f"Members: {format_date(self.env, date(2026, 3, 1), date_format='MMMM y')}")
        self.assertEqual((move.invoice_line_ids.quantity, move.amount_total), (4, 32.0))
        for word in ("Norte", "Lamp", "Lighthouse", self.lodge_a.name):
            self.assertNotIn(word, text)
        self.assertFalse(move.invoice_line_ids.tax_ids)

    def test_a_credit_note_if_the_corrections_are_more(self):
        self._issue("2026-03-01")
        for member in (self.master_b, self.scribe_b):
            for term in member.term_ids:
                term._end(self.today)
            self._move(self._membership(member, self.lodge_b), "fraternity.movement_type_resignation", day=date(2026, 2, 10))
        run = self._issue("2026-04-01")
        move = self._statement(run, self.lodge_b).move_id
        self.assertEqual((move.move_type, move.amount_total), ("out_refund", 16.0))

    def test_the_province_charges_its_own(self):
        self.province._setup_treasury(chart_template="generic_coa")
        treasurer = self._create_province_treasurer()
        rate = {"name": "Province", "body_id": self.province.id, "amount": 3.0, "date_from": date(2026, 1, 1)}
        self._as(self.env["fraternity.capita.rate"], treasurer).create(rate)
        run = self._issue("2026-03-01", user=treasurer, body=self.province)
        self.assertEqual(run.sudo().statement_ids.body_id, self.lodge_c)
        self.assertEqual(run.amount_total, 6.0)
        grand = self._issue("2026-03-01")
        self.assertIn(self.lodge_c, grand.sudo().statement_ids.body_id, "And the superior body charges it too")

    def _create_province_treasurer(self):
        office = self.env["fraternity.office"].create(
            {"name": "Lantern Purser", "code": "provincial_grand_treasurer", "order_id": self.order.id, "body_type_ids": [(4, self.type_province.id)]}
        )
        member = self._create_member("Paulo Este Rio", self.province, "9950", (self.degree_1,), kind="direct")
        self._install(member, self.province, office)
        return self._open_access(self.province, office, "purser.p@office.example.com").user_id

    def test_prices(self):
        self._issue("2026-03-01")
        with self.assertRaises(UserError):
            self._as(self.rate, self.user_grand_treasurer).amount = 9.0
        self.rate.date_to = date(2026, 3, 31)
        new = self.rate.create({"name": "Members from April", "body_id": self.grand.id, "amount": 9.0, "date_from": date(2026, 4, 1)})
        run = self._issue("2026-04-01")
        self.assertEqual(self._lines(run, self.lodge_a), {(4, "Members from April"): 4})
        self.assertEqual(new.date_from, date(2026, 4, 1))
        with self.assertRaises(ValidationError):
            self.rate.create({"name": "Of a lodge", "body_id": self.lodge_a.id, "amount": 9.0})

    def test_only_lodges_with_changes_are_counted_again(self):
        march = self._issue("2026-03-01")
        march.sudo().issued_on = "2099-01-01"  # as if everything had been written before
        april = self._run("2026-04-01")
        self.assertFalse(april._get_changed_bodies(self.lodge_a | self.lodge_b))
        self.env.flush_all()
        self.env.cr.execute("UPDATE fraternity_movement SET write_date = '2099-01-01' WHERE membership_id = %s", [self._membership(self.novice_a, self.lodge_a).id])
        self.env.invalidate_all()
        self.assertEqual(april._get_changed_bodies(self.lodge_a | self.lodge_b), self.lodge_a)

    def test_a_month_charged_late_does_not_hide_a_change(self):
        """April is charged after May, and does not look back."""
        self._issue("2026-03-01")
        self._issue("2026-05-01")
        april = self._issue("2026-04-01")
        self.assertFalse(april.has_corrections)
        self._move(self._membership(self.novice_a, self.lodge_a), "fraternity.movement_type_resignation", day=date(2026, 3, 20))
        june = self._issue("2026-06-01")
        self.assertEqual(self._lines(june, self.lodge_a), {(6, "Members"): 3, (5, "Members"): -1, (4, "Members"): -1})

    def test_who_charges(self):
        for user in (self.user_treasurer_a, self.user_grand_secretary, self.user_grand_treasurer_supervision):
            with self.assertRaises(AccessError):
                self._run("2026-03-01", user=user)
        with self.assertRaises(ValidationError):
            self._run("2026-03-01", user=self.user_treasurer_a, body=self.lodge_a)
        run = self._run("2026-03-01")
        with self.assertRaises(AccessError):
            self._as(run, self.user_grand_treasurer_supervision, all_companies=True).action_issue()
        with self.assertRaises(AccessError):
            run.write({"state": "done"})

    def test_what_a_lodge_reads(self):
        run = self._run("2026-03-01")
        Statement = self._as(self.env["fraternity.capita.statement"], self.user_treasurer_a)
        self.assertFalse(Statement.search([]), "Nothing before it is issued")
        run.action_issue()
        self.assertEqual(Statement.search([]).body_id, self.lodge_a)
        self.assertEqual(Statement.search([]).line_ids.mapped("count"), [4])

    def test_what_the_lodge_charged_its_members(self):
        treasury = self.lodge_a._setup_treasury(chart_template="generic_coa")
        self.env["fraternity.dues.plan"].create(
            {"name": "Jurisdiction", "body_id": self.lodge_a.id, "amount": 7.0, "payee": "superior", "date_start": date(2026, 1, 1)}
        )
        dues = self._as(self.env["fraternity.dues.run"], self.user_treasurer_a).create(
            {"body_id": self.lodge_a.id, "date_from": date(2026, 3, 1), "date_to": date(2026, 3, 1), "invoice_date": date(2026, 3, 1)}
        )
        dues.action_prepare()
        dues.action_issue()
        statement = self._statement(self._issue("2026-03-01"), self.lodge_a)
        self.assertEqual((statement.collected, statement.difference), (28.0, -4.0))
        self.assertTrue(treasury)

    def test_undo(self):
        march, april = self._issue("2026-03-01"), self._issue("2026-04-01")
        with self.assertRaises(UserError):
            march.action_undo()
        april.action_undo()
        self.assertEqual(set(april.sudo().statement_ids.move_id.mapped("state")), {"cancel"})
        again = self._issue("2026-04-01")
        self.assertEqual(again.amount_total, april.amount_total)

    def test_debt_and_what_it_stops(self):
        with freeze_time("2026-03-01"):
            self._issue("2026-03-01")
        lodge = self._as(self.lodge_a, self.user_treasurer_a)
        with freeze_time("2026-03-15"):
            self.assertTrue(lodge.capita_up_to_date, "It is not past due yet")
        self.env.invalidate_all()
        with freeze_time("2026-05-01"):
            self.assertEqual((lodge.capita_debt, lodge.capita_overdue_since), (32.0, date(2026, 3, 31)))
            self.assertEqual(self.lodge_a._is_stopped_by_debt(), (False, False))
        with freeze_time("2026-11-01"):
            self.assertEqual(self.lodge_a._is_stopped_by_debt()[0], "block")
            self.grand.debt_policy = "warn"
            self.assertEqual(self.lodge_a._is_stopped_by_debt()[0], "warn")
            self.assertIn("6", self.lodge_a._get_review_notes()[-1])
            self.grand.debt_policy = "none"
            self.assertFalse(self.lodge_a._is_stopped_by_debt()[0])
            self.env.invalidate_all()
            self.assertFalse(self._as(self.lodge_a, self.user_secretary_a).capita_up_to_date)

    def test_every_month_by_itself(self):
        self.grand.capita_auto = "prepare"
        with freeze_time("2026-03-02"):
            for _day in range(2):
                self._cron()
            run = self.env["fraternity.capita.run"].search([("body_id", "=", self.grand.id)])
            self.assertEqual((run.month, run.state), (date(2026, 3, 1), "draft"))
            self.assertTrue(self.grand.activity_ids.filtered(lambda a: a.user_id == self.user_grand_treasurer))
        self.grand.capita_auto = "issue"
        with freeze_time("2026-04-02"):
            self._cron()
            run = self.env["fraternity.capita.run"].search([("month", "=", "2026-04-01")])
            self.assertEqual(run.state, "done")

    def _cron(self):
        with self.env.cr.savepoint(), patch.object(self.env.registry["ir.cron"], "_commit_progress", return_value=100.0):
            self.env["fraternity.capita.run"]._cron_monthly()

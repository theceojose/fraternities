from datetime import date
from unittest.mock import patch

from dateutil.relativedelta import relativedelta
from freezegun import freeze_time

from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged

from .common import FraternityGrandCommon


@tagged("post_install", "-at_install")
class TestAmounts(FraternityGrandCommon):
    """What the capitation charged wrong."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.grand._setup_treasury(chart_template="generic_coa")
        Rate = cls.env["fraternity.capita.rate"]
        cls.honorary = Rate.create(
            {"name": "Honorary", "body_id": cls.grand.id, "amount": 0.0, "date_from": date(2026, 1, 1), "for_principal": False, "for_direct": False, "for_honorary": True}
        )
        cls.rate = Rate.create({"name": "Members", "body_id": cls.grand.id, "amount": 8.0, "date_from": date(2026, 1, 1)})

    def _issue(self, month):
        with freeze_time(month):
            run = self._as(self.env["fraternity.capita.run"], self.user_grand_treasurer).create({"body_id": self.grand.id, "month": month})
            run.action_prepare()
            run.action_issue()
        return run

    def _lines(self, run, body):
        lines = run.sudo().statement_ids.filtered(lambda s: s.body_id == body).line_ids
        return {(line.month.month, line.rate_id.name): line.quantity for line in lines}

    def test_a_rate_that_is_ended_late(self):
        """The new amount was from March, and it was written after March had been charged."""
        self._issue("2026-02-01")
        march = self._issue("2026-03-01")
        march.sudo().issued_on = "2099-01-01"  # nothing about the members has changed since
        self.rate.date_to = date(2026, 2, 28)
        self.rate.create({"name": "Members from March", "body_id": self.grand.id, "amount": 9.0, "date_from": date(2026, 3, 1)})
        self.env.flush_all()
        self.env.cr.execute("UPDATE fraternity_capita_rate SET write_date = '2099-01-02' WHERE body_id = %s", [self.grand.id])
        self.env.invalidate_all()
        april = self._issue("2026-04-01")
        for lodge, count in ((self.lodge_a, 4), (self.lodge_b, 2), (self.lodge_c, 2)):
            self.assertEqual(
                self._lines(april, lodge), {(4, "Members from March"): count, (3, "Members"): -count, (3, "Members from March"): count}, lodge.number
            )

    def test_the_kind_of_a_member_does_not_change_the_past(self):
        """Otherwise a lodge writes "honorary" in June, and takes back what it paid since January."""
        for month in ("2026-02-01", "2026-03-01"):
            self._issue(month)
        membership = self._membership(self.novice_a, self.lodge_a)
        self.env.cr.execute("UPDATE fraternity_membership SET create_date = '2026-01-01'")
        self.env.invalidate_all()
        with freeze_time("2026-03-10"):
            self._rpc(self.user_secretary_a, "fraternity.membership", "write", membership.ids, {"kind": "honorary"})
        april = self._issue("2026-04-01")
        self.assertEqual(self._lines(april, self.lodge_a), {(4, "Members"): 3, (4, "Honorary"): 1})
        with freeze_time("2026-04-10"):
            self._rpc(self.user_secretary_a, "fraternity.membership", "write", membership.ids, {"kind": "principal"})
        may = self._issue("2026-05-01")
        self.assertEqual(self._lines(may, self.lodge_a), {(5, "Members"): 4})
        self.assertEqual([membership._kind_on(date(2026, month, 1)) for month in (3, 4, 5)], ["principal", "honorary", "principal"])

    def test_a_mistake_of_the_same_day_leaves_no_trace(self):
        member = self._create_member("Oscar Norte Lago", self.lodge_a, "1010", (self.degree_1,), since=date(2026, 1, 10))
        membership = self._membership(member, self.lodge_a)
        membership.kind = "honorary"
        self.assertEqual(membership._kind_on(date(2026, 2, 1)), "honorary")

    def test_the_history_of_the_kind_is_not_written_by_hand(self):
        membership = self._membership(self.novice_a, self.lodge_a)
        for method, values in (("write", {"kind_history": [["2099-01-01", "honorary"]]}), ("read", ["kind_history"])):
            with self.assertRaises(AccessError):
                self._rpc(self.user_secretary_a, "fraternity.membership", method, membership.ids, values)


@tagged("post_install", "-at_install")
class TestGrandAttacks(FraternityGrandCommon):
    def test_a_debt_also_stops_what_comes_from_another_system(self):
        payload = {
            "uuid": "7b6c5f6e-6f0f-4f0e-9d8e-3f1f0a2b4c5d", "reference": "S/1", "kind": "other", "reason": "The hall",
            "deadline": str(self.today), "sent_date": "2026-01-02 10:00:00",
        }
        Request = self.env["fraternity.request"]
        with patch.object(self.env.registry["fraternity.body"], "_is_stopped_by_debt", lambda body: ("block", "It owes")), self.assertRaisesRegex(UserError, "It owes"):
            Request._from_payload(payload, self.lodge_a)
        request = Request._from_payload(payload, self.lodge_a)
        with patch.object(self.env.registry["fraternity.body"], "_is_stopped_by_debt", lambda body: ("block", "It owes")):
            self.assertEqual(Request._from_payload(payload, self.lodge_a), request, "one that had already arrived")

    def test_the_run_is_born_empty(self):
        """What the count writes is not chosen through a default."""
        self.env["fraternity.capita.rate"].create({"name": "Members", "body_id": self.grand.id, "amount": 8.0, "date_from": date(2026, 1, 1)})
        context = {"default_issued_on": "2099-01-01 00:00:00", "default_has_corrections": True, "default_state": "done"}
        new = self._rpc(self.user_grand_treasurer, "fraternity.capita.run", "create", {"body_id": self.grand.id, "month": "2026-03-01"}, context=context)
        run = self.env["fraternity.capita.run"].browse(new)
        self.assertEqual((run.state, run.issued_on, run.has_corrections), ("draft", False, False))

    def test_closing_a_lodge_does_not_expel_anybody(self):
        """The form offers resignations. An expulsion or a death would go with the person to any other lodge."""
        kinds = self.env["fraternity.movement.type"].search([("membership_state", "=", "ended"), ("kind", "not in", ("resignation", "other"))])
        self.assertTrue(kinds)
        for kind in kinds:
            wizard = self._as(self.env["fraternity.close.body.wizard"], self.user_grand_secretary).create(
                {"body_id": self.lodge_a.id, "reason": "It closes", "way_out": "end", "type_id": kind.id}
            )
            with self.assertRaises(UserError):
                wizard.action_close()
        self.assertEqual(self._membership(self.novice_a, self.lodge_a).state, "active")

    def test_the_opinion_of_the_province_is_not_skipped(self):
        """A request that nobody could answer in time would go on without it."""
        request = self._as(self.env["fraternity.request"], self.user_secretary_c).create(
            {"body_id": self.lodge_c.id, "kind": "other", "reason": "The hall", "deadline": self.today - relativedelta(days=1)}
        )
        with self.assertRaises(UserError):
            request.action_send()
        request.deadline = self.today
        request.action_send()
        self.assertFalse(request.sudo()._is_ready_to_answer())

    def test_the_copy_of_a_lodge_names_no_other_company(self):
        """An account may be shared by several companies."""
        for body in (self.lodge_a, self.lodge_b):
            body._setup_treasury(chart_template="generic_coa")
        account = self.env["account.account"].search([("company_ids", "in", self.lodge_a.company_id.ids)], limit=1)
        account.with_company(self.lodge_b.company_id).write({"code": "899988", "company_ids": [(4, self.lodge_b.company_id.id)]})
        export = self.env["fraternity.body.export"].create({"body_id": self.lodge_a.id, "reason": "It leaves", "requested_by_id": self.user_secretary_a.id})
        officer = self.env(user=self.user_secretary_a.id, su=False)
        accounts = dict(export._get_records(officer, self.lodge_a.company_id))["account.account"]
        self.assertIn(account, accounts)
        text = export._to_csv(accounts).decode("utf-8-sig")
        self.assertIn(account.name, text)
        self.assertNotIn(self.lodge_b.company_id.name, text)
        self.assertNotIn("899988", text)
        self.assertIn(account.with_company(self.lodge_a.company_id).code, text)
        for value in ("=1+1", "\t=1+1", "\r=1+1", "@x"):
            self.assertTrue(export._to_cell(account, "name", value).startswith("'"), repr(value))

    def test_the_lodge_prints_no_diploma(self):
        """Neither with the address of the report."""
        self.env["fraternity.diploma.template"].create({"name": "Diploma", "body_id": self.grand.id, "degree_ids": [(4, self.degree_1.id)]})
        diploma = self.env["fraternity.diploma"]._issue(self.novice_a.award_ids)
        self.assertTrue(self._as(diploma, self.user_secretary_a).number)
        for user in (self.user_secretary_a, self.user_presiding_a):
            with self.assertRaises(AccessError):
                self._as(self.env["ir.actions.report"], user)._render_qweb_html("fraternity_grand.report_diploma", diploma.ids)

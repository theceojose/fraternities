import ast
from datetime import date

from odoo.exceptions import UserError
from odoo.tests import tagged

from .common import FraternityGrandOcaCommon


@tagged("post_install", "-at_install")
class TestCapitaBill(FraternityGrandOcaCommon):
    def test_it_arrives_as_a_draft(self):
        """And the treasurer of the lodge posts it."""
        invoice = self._capita().sudo().statement_ids.filtered(lambda s: s.body_id == self.lodge_a).move_id
        bill = self._bills(self.lodge_a)
        self.assertEqual((bill.state, bill.move_type, bill.amount_total), ("draft", "in_invoice", 32.0))
        self.assertEqual((bill.partner_id, bill.ref), (self.grand.company_id.partner_id, invoice.name))
        self.assertEqual((bill.invoice_line_ids.quantity, bill.invoice_line_ids.name), (4, invoice.invoice_line_ids.name))
        self.assertFalse(bill.invoice_line_ids.product_id)
        self.assertFalse(bill.invoice_line_ids.tax_ids)
        self.assertFalse(self.env["ir.attachment"].search([("res_model", "=", "account.move"), ("res_id", "=", bill.id)]))
        self.assertTrue(self.lodge_a.activity_ids.filtered(lambda a: a.user_id == self.user_treasurer_a))
        mine = self._as(bill, self.user_treasurer_a)
        self.assertEqual(mine.partner_id.name, self.grand.company_id.name)
        with self.assertRaises(UserError):
            mine.invoice_line_ids.price_unit = 1.0
            mine.write({"narration": "x"})
        mine.action_post()
        self.assertEqual(bill.state, "posted")
        self.assertEqual(len(self._bills(self.lodge_a)), 1)
        # Nothing comes back to the superior body, and it does not follow the bill.
        self.assertFalse(self._bills(self.grand))
        self.assertNotIn(self.user_grand_treasurer.partner_id, bill.message_partner_ids)
        self.assertFalse(self._as(bill, self.user_grand_treasurer).has_access("read"))

    def test_the_menu_of_the_treasurer(self):
        """Where the task sends him. It shows the capitation, and no other bill."""
        self._capita()
        action = self.env["ir.actions.act_window"]._for_xml_id("fraternity_grand_oca.capita_bill_action")
        mine = self._as(self.env["account.move"], self.user_treasurer_a).search(ast.literal_eval(action["domain"]))
        self.assertEqual(mine, self._bills(self.lodge_a))
        self.assertIn("Capitation Bills", " ".join(self.lodge_a.activity_ids.mapped("summary")))
        self.assertIn(self.env.ref("fraternity_grand_oca.menu_capita_bill").id, self.env["ir.ui.menu"].with_user(self.user_treasurer_a)._visible_menu_ids())

    def test_the_account_of_the_lodge(self):
        """The one where it keeps what it collects for the superior body."""
        treasury = self.lodge_a.treasury_ids
        account = treasury._new_account("Owed to the jurisdiction", "liability_current")
        self.env["fraternity.dues.plan"].create({"name": "Jurisdiction", "body_id": self.lodge_a.id, "amount": 8.0, "payee": "superior", "account_id": account.id})
        self._capita()
        self.assertEqual(self._bills(self.lodge_a).invoice_line_ids.account_id, account)
        self.assertEqual(self._bills(self.lodge_c).invoice_line_ids.account_id.account_type, "expense")

    def test_a_lodge_without_accounts_does_not_stop_the_rest(self):
        run = self._capita()
        self.assertIn(self.lodge_b, run.sudo().statement_ids.body_id)
        self.assertFalse(self._bills(self.lodge_b))

    def test_only_the_capitation_and_only_downwards(self):
        for source, target in ((self.grand, self.lodge_a), (self.lodge_a, self.grand), (self.lodge_a, self.lodge_c)):
            for move_type in ("out_invoice", "in_invoice"):
                move = self.env["account.move"].with_company(source.company_id).create(
                    {
                        "move_type": move_type,
                        "partner_id": target.company_id.partner_id.id,
                        "invoice_date": date(2026, 3, 1),
                        "invoice_line_ids": [(0, 0, {"name": "Chairs", "price_unit": 10.0, "tax_ids": [(5,)]})],
                    }
                )
                move.action_post()
                self.assertFalse(self.env["account.move"].search([("auto_invoice_id", "=", move.id)]))

    def test_two_companies_that_are_not_bodies(self):
        """The module of OCA works there as always."""
        companies = self.env["res.company"].create([{"name": "Printer"}, {"name": "Caterer"}])
        move = self.env["account.move"].new({"company_id": companies[0].id, "partner_id": companies[1].partner_id.id})
        self.assertEqual(move._find_company_from_invoice_partner(), companies[1])

    def test_undo(self):
        run = self._capita()
        bill = self._bills(self.lodge_a)
        run.action_undo()
        self.assertEqual(bill.state, "cancel")
        self._capita()
        posted = self._bills(self.lodge_a).filtered(lambda move: move.state == "draft")
        self._as(posted, self.user_treasurer_a).action_post()
        again = self.env["fraternity.capita.run"].search([("state", "=", "done")])
        with self.assertRaises(UserError):
            self._as(again, self.user_grand_treasurer).action_undo()

    def test_a_credit_note(self):
        self._capita()
        self._move(self._membership(self.novice_a, self.lodge_a), "fraternity.movement_type_resignation", day=date(2026, 2, 1))
        for member in (self.master_a, self.scribe_a, self.purser_a):
            self._move(self._membership(member, self.lodge_a), "fraternity.movement_type_resignation", day=date(2026, 2, 1))
        self._capita("2026-04-01")
        refund = self._bills(self.lodge_a).filtered(lambda move: move.move_type == "in_refund")
        self.assertEqual((refund.state, refund.amount_total), ("draft", 32.0))

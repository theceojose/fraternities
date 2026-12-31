from datetime import date

from odoo.tests import tagged

from .common import FraternityAccountCommon


@tagged("post_install", "-at_install")
class TestBlock(FraternityAccountCommon):
    def test_block_and_destroy(self):
        """The entries of who left stay, and the person is no longer in them."""
        member, partner = self.novice_a, self.novice_a.partner_id
        membership, name = self._membership(member, self.lodge_a), member.name
        self._issue(self.user_treasurer_a, date(2026, 1, 1), date(2026, 3, 31))
        move = self._charges(membership).move_id
        payment = self._pay(move, 75.0, self.user_treasurer_a)
        self.env["res.partner.bank"].create({"acc_number": "ES000009", "partner_id": partner.id})
        bank = self.env["account.journal"].search([("company_id", "=", self.lodge_a.company_id.id), ("type", "=", "bank")], limit=1)
        line = self.env["account.bank.statement.line"].create(
            {"journal_id": bank.id, "date": date(2026, 4, 1), "amount": 3.0, "payment_ref": f"Transfer {name}", "partner_name": name, "partner_id": partner.id}
        )
        self.env["ir.attachment"].create({"name": f"{name}.pdf", "raw": b"x", "res_model": "account.move", "res_id": move.id})
        self.env["fraternity.dues.exemption"].create({"membership_id": membership.id, "date_start": date(2027, 1, 1)})
        balance = self._as(self.treasury_a, self.user_treasurer_a).charity_balance
        self._move(membership, "fraternity.movement_type_exclusion", reason="Absence")
        member._block(date(2020, 1, 1))
        self.env.flush_all()
        self.env.invalidate_all()
        # Blocked: the treasurer reads the entry and not whose it is.
        seen = self._as(move, self.user_treasurer_a)
        self.assertEqual(seen.amount_total, 75.0)
        self.assertNotIn(name, seen.invoice_partner_display_name)
        self.assertNotIn(name, str(seen.web_read({"partner_id": {"fields": {"display_name": {}}}})))
        self.assertFalse(self._as(self.env["fraternity.dues.charge"], self.user_treasurer_a).search([("move_id", "=", move.id)]))
        # Destroyed.
        self.env["fraternity.member"]._gc_blocked()
        self.env.flush_all()
        self.env.invalidate_all()
        self.assertFalse(member.exists())
        self.assertFalse(membership.exists())
        self.assertEqual((move.state, move.amount_total, move.payment_state), ("posted", 75.0, "paid"))
        self.assertEqual(payment.move_id.state, "posted")
        self.assertEqual(self.treasury_a.charity_balance, balance)
        self.assertEqual(line.amount, 3.0)
        for table in ("res_partner", "account_move", "account_move_line", "account_bank_statement_line", "account_payment", "ir_attachment", "mail_message", "res_partner_bank"):
            self.env.cr.execute(f"SELECT count(*) FROM {table} t WHERE t::text ILIKE %s", [f"%{name}%"])  # noqa: S608
            self.assertEqual(self.env.cr.fetchone()[0], 0, table)
        self.assertFalse(self.env["res.partner.bank"].with_context(active_test=False).search([("acc_number", "=", "ES000009")]))

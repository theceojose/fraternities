from odoo import _, api, models


class ResPartner(models.Model):
    _inherit = "res.partner"

    @api.depends("fraternity_member_ids.blocked")
    def _compute_display_name(self):
        """The entries of a blocked member stay, and do not say whose they are."""
        result = super()._compute_display_name()
        for partner in self:
            # sudo: whoever reads the entry cannot read the member.
            if partner.sudo().with_context(active_test=False).fraternity_member_ids.filtered("blocked"):
                partner.display_name = _("Blocked contact")
        return result

    def _fraternity_forget_accounting(self):
        """Take the person out of the entries, which the law makes us keep."""
        partners = self.sudo().with_context(active_test=False)
        if not partners:
            return
        self.env.flush_all()
        name = _("Erased")
        # In SQL because the entries of a closed year cannot be written, and
        # only texts change: no amount, date, account or number.
        self.env.cr.execute(
            """
            UPDATE account_bank_statement_line
               SET partner_name = NULL, account_number = NULL, transaction_details = NULL, payment_ref = %s
             WHERE partner_id = ANY(%s)
         RETURNING move_id
            """,
            [name, partners.ids],
        )
        statement_move_ids = [row[0] for row in self.env.cr.fetchall()]
        if statement_move_ids:
            self.env.cr.execute("UPDATE account_move_line SET name = %s WHERE move_id = ANY(%s)", [name, statement_move_ids])
            self.env.cr.execute("UPDATE account_move SET ref = %s WHERE id = ANY(%s)", [name, statement_move_ids])
        self.env.invalidate_all()
        moves = self.env["account.move"].sudo().search([("partner_id", "in", partners.ids)])
        payments = self.env["account.payment"].sudo().search([("partner_id", "in", partners.ids)])
        # The documents printed with the name, and the conversation about them.
        for records in (moves, payments):
            self.env["ir.attachment"].sudo().search(
                [("res_model", "=", records._name), ("res_id", "in", records.ids), "|", ("res_field", "=", False), ("res_field", "!=", False)]
            ).unlink()
            # Where the law forces the audit trail, the messages stay with it.
            records.filtered(lambda record: not record.company_id.restrictive_audit_trail).message_ids.unlink()
        self.env["payment.transaction"].sudo().search([("partner_id", "in", partners.ids)]).write(
            {
                "partner_name": name,
                "partner_email": False,
                "partner_address": False,
                "partner_zip": False,
                "partner_city": False,
                "partner_phone": False,
            }
        )
        self.env["payment.token"].sudo().with_context(active_test=False).search([("partner_id", "in", partners.ids)]).write(
            {"payment_details": False, "active": False}
        )
        # Odoo archives a bank account instead of deleting it.
        self.env.flush_all()
        self.env.cr.execute(
            """
            UPDATE res_partner_bank
               SET acc_number = 'X' || id, sanitized_acc_number = 'X' || id, acc_holder_name = NULL, active = FALSE
             WHERE partner_id = ANY(%s)
            """,
            [partners.ids],
        )
        self.env.invalidate_all()

from odoo import _, api, fields, models

from odoo.addons.fraternity.models.base_guard import REFERENCE_MODELS

# Their names say who pays a body, how much and for what.
REFERENCE_MODELS.update(
    {
        "account.bank.statement",
        "account.bank.statement.line",
        "account.journal",
        "account.move",
        "account.move.line",
        "account.payment",
        "payment.token",
        "payment.transaction",
        "res.partner.bank",
    }
)


class ResPartner(models.Model):
    _inherit = "res.partner"

    def _increase_rank(self, field, n=1):
        """Odoo counts the invoices of a contact in every company together.

        On a member the number told each body that another one charges him.
        """
        return super(ResPartner, self - self._fraternity_is_member())._increase_rank(field, n)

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


class ResPartnerBank(models.Model):
    """The account of a member is of the body that wrote it down.

    Odoo has one for each contact, and shows with it who recorded it: the
    treasurer of another body.
    """

    _inherit = "res.partner.bank"

    fraternity_company_id = fields.Many2one(
        "res.company",
        string="Created For",
        default=lambda self: self.env.company,
        copy=False,
        index=True,
        ondelete="set null",
        groups="base.group_system",
    )

    _unique_number = models.Constraint(
        "unique(sanitized_acc_number, partner_id, fraternity_company_id)",
        "The combination Account Number/Partner must be unique.",
    )

    def _find_or_create_bank_account(self, account_number, partner, company, **kwargs):
        if not partner._fraternity_is_member():
            return super()._find_or_create_bank_account(account_number, partner, company, **kwargs)
        # sudo: limited to what this body wrote down.
        account = self.sudo().with_context(active_test=False).search(
            [("acc_number", "=", account_number), ("partner_id", "=", partner.id), ("fraternity_company_id", "=", company.id)], limit=1
        )
        if not account:
            account = self.with_company(company).create(
                {**(kwargs.get("extra_create_vals") or {}), "acc_number": account_number, "partner_id": partner.id, "allow_out_payment": False}
            )
        return account.with_env(self.env).filtered("active")

    @api.depends("acc_number")
    def _compute_duplicate_bank_partner_ids(self):
        """Typing an account number told whether somebody else uses it."""
        super()._compute_duplicate_bank_partner_ids()
        if not self.env.su:
            for account in self:
                # That of the same contact is the note of another body.
                others = account.duplicate_bank_partner_ids - account.partner_id
                account.duplicate_bank_partner_ids = others._fraternity_readable()

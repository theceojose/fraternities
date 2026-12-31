from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError


class AccountMove(models.Model):
    _inherit = "account.move"

    fraternity_membership_id = fields.Many2one(
        "fraternity.membership",
        string="Membership",
        compute="_compute_fraternity_membership_id",
        store=True,
        readonly=False,
        index="btree_not_null",
        ondelete="set null",
        check_company=True,
        groups="account.group_account_invoice,account.group_account_readonly",
        help="The invoice counts in the balance of this membership.",
    )
    fraternity_charge_ids = fields.One2many(
        "fraternity.dues.charge", "move_id", string="Dues", groups="account.group_account_invoice,account.group_account_readonly"
    )

    @api.depends("partner_id", "company_id", "move_type")
    def _compute_fraternity_membership_id(self):
        for move in self:
            if not move.is_sale_document(include_receipts=True) or not move.partner_id:
                move.fraternity_membership_id = False
                continue
            # sudo: explicit domain on the company of the invoice.
            memberships = self.env["fraternity.membership"].sudo().with_context(active_test=False).search(
                [("member_id.partner_id", "=", move.partner_id.id), ("company_id", "=", move.company_id.id)]
            )
            if move.fraternity_membership_id not in memberships or not move.fraternity_membership_id:
                move.fraternity_membership_id = (memberships.filtered(lambda m: m.state != "ended") or memberships)[:1]

    @api.constrains("partner_id", "fraternity_membership_id")
    def _check_dues_member(self):
        """The debt would go to one member and the months stay in another."""
        for move in self:
            memberships = move.sudo().fraternity_charge_ids.membership_id
            if memberships and (move.fraternity_membership_id != memberships or move.partner_id != memberships.member_id.partner_id):
                raise ValidationError(_("An invoice of dues does not change member: cancel it and issue the dues again."))

    def button_draft(self):
        # sudo: only to know whether the charity fund wrote these entries.
        if self.env["fraternity.charity.entry"].sudo().search_count([("move_id", "in", self.ids), ("state", "=", "posted")], limit=1):
            raise UserError(_("This entry is of the charity fund: cancel it there."))
        return super().button_draft()

    @api.ondelete(at_uninstall=False)
    def _unlink_except_dues(self):
        if self.sudo().fraternity_charge_ids:
            raise UserError(_("An invoice of dues is not deleted: cancel it."))

    def _get_mail_template(self):
        """The subject of Odoo starts with the name of the company: the body."""
        if self and all(move.is_sale_document(include_receipts=True) for move in self):
            return self.env.ref("fraternity_account.mail_template_document")
        return super()._get_mail_template()

    def _get_invoice_proforma_pdf_report_filename(self):
        """See ``ir.actions.report``: for the dues it is the invoice."""
        self.ensure_one()
        if self.sudo().fraternity_membership_id:
            return self._get_invoice_report_filename()
        return super()._get_invoice_proforma_pdf_report_filename()

    def _get_invoice_computed_reference(self):
        """This text reaches the bank: it cannot name the body or the order."""
        reference = super()._get_invoice_computed_reference()
        if reference and self.env["ir.mail_server"]._fraternity_neutralise(reference) != reference:
            return self.name
        return reference

    @api.constrains("payment_reference", "state")
    def _check_payment_reference_neutral(self):
        neutralise = self.env["ir.mail_server"]._fraternity_neutralise
        for move in self.filtered(lambda m: m.payment_reference and m.is_sale_document(include_receipts=True)):
            if neutralise(move.payment_reference) != move.payment_reference:
                raise ValidationError(_("The payment reference reaches the bank: take out the name of the body or of the order."))

    def _get_dues_residuals(self):
        """What is pending of each month. A payment covers the oldest first."""
        self.ensure_one()
        result = {}
        if self.state != "posted":
            return result
        charges = self.sudo().fraternity_charge_ids.filtered(lambda c: c.state == "issued").sorted(lambda c: (c.month, c.id))
        pending = min(self.amount_residual, sum(charges.mapped("amount")))
        for charge in reversed(charges):
            result[charge] = self.currency_id.round(min(charge.amount, pending))
            pending -= result[charge]
        return result


class AccountMoveLine(models.Model):
    _inherit = "account.move.line"

    fraternity_charge_ids = fields.One2many(
        "fraternity.dues.charge",
        "invoice_line_id",
        string="Months of Dues",
        groups="account.group_account_invoice,account.group_account_readonly",
    )

    @api.constrains("price_unit", "quantity", "discount")
    def _check_dues_amount(self):
        """The months and the invoice would stop saying the same."""
        for line in self:
            charges = line.sudo().fraternity_charge_ids.filtered(lambda c: c.state == "issued")
            if charges and line.currency_id.compare_amounts(line.price_subtotal, sum(charges.mapped("amount"))):
                raise ValidationError(_("The amount of issued dues is not edited: cancel the invoice and issue them again."))

    @api.ondelete(at_uninstall=False)
    def _unlink_except_dues(self):
        if self.sudo().fraternity_charge_ids:
            raise UserError(_("An invoice of dues is not deleted: cancel it."))


class AccountMoveReversal(models.TransientModel):
    _inherit = "account.move.reversal"

    def reverse_moves(self, is_modify=False):
        """The new invoice would not have the months, and nobody would count them."""
        if is_modify and self.sudo().move_ids.fraternity_charge_ids:
            raise UserError(_("To correct an invoice of dues, cancel it and issue the dues again."))
        return super().reverse_moves(is_modify=is_modify)

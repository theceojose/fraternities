from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import format_date


class FraternityDuesCharge(models.Model):
    """What one member owes for one concept and one month.

    The invoice may gather many charges; the charge keeps the count of months.
    Nobody writes it by hand: the run creates it and its state follows that of
    the invoice.
    """

    _name = "fraternity.dues.charge"
    _description = "Charge of Dues"
    _order = "month desc, membership_id, plan_id"

    membership_id = fields.Many2one("fraternity.membership", string="Member", required=True, ondelete="restrict", index=True)
    body_id = fields.Many2one(related="membership_id.body_id", store=True, index=True)
    company_id = fields.Many2one(related="membership_id.company_id", store=True, index=True)
    blocked = fields.Boolean(related="membership_id.blocked", store=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    plan_id = fields.Many2one("fraternity.dues.plan", string="Concept", required=True, ondelete="restrict", index=True)
    payee = fields.Selection(related="plan_id.payee", store=True)
    month = fields.Date(required=True, help="First day of the month.")
    amount = fields.Monetary(required=True)
    run_id = fields.Many2one("fraternity.dues.run", string="Batch", ondelete="cascade", index=True)
    invoice_line_id = fields.Many2one("account.move.line", ondelete="restrict", index=True)
    move_id = fields.Many2one(related="invoice_line_id.move_id", string="Invoice", store=True, index=True)
    credit_move_id = fields.Many2one("account.move", string="Credit Note", ondelete="restrict", index=True)
    state = fields.Selection(
        [("draft", "Proposed"), ("issued", "Issued"), ("cancelled", "Cancelled")],
        compute="_compute_state",
        store=True,
        compute_sudo=True,
        index=True,
    )
    amount_residual = fields.Monetary(
        string="Pending", compute="_compute_amount_residual", compute_sudo=True, help="A payment covers the oldest months first."
    )

    _membership_plan_month_uniq = models.UniqueIndex(
        "(membership_id, plan_id, month) WHERE state != 'cancelled'",
        "The month is already charged to this member for the same concept.",
    )

    @api.depends("plan_id.name", "month")
    def _compute_display_name(self):
        for charge in self:
            month = format_date(self.env, charge.month, date_format="MMMM y") if charge.month else ""
            charge.display_name = f"{charge.plan_id.name} · {month}"

    @api.depends("invoice_line_id.parent_state", "credit_move_id.state")
    def _compute_state(self):
        for charge in self:
            if not charge.invoice_line_id:
                charge.state = "draft"
            elif charge.invoice_line_id.parent_state == "cancel" or charge.credit_move_id.state == "posted":
                charge.state = "cancelled"
            else:
                charge.state = "issued"

    @api.depends("state", "amount", "move_id.amount_residual", "move_id.state")
    def _compute_amount_residual(self):
        self.amount_residual = 0.0
        for move in self.move_id:
            residuals = move._get_dues_residuals()
            for charge in self.filtered(lambda c, move=move: c.move_id == move):
                charge.amount_residual = residuals.get(charge, 0.0)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_issued(self):
        if self.filtered("invoice_line_id") and not (self.env.su and self.env.context.get("fraternity_purge")):
            raise UserError(_("An issued charge is not deleted: cancel its invoice."))

    def action_open_invoice(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "res_model": "account.move",
            "res_id": self.move_id.id,
            "view_mode": "form",
        }

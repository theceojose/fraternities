from odoo import _, api, fields, models
from odoo.exceptions import AccessError


class FraternityTreasurySetup(models.TransientModel):
    """Create the treasury of a body by hand."""

    _name = "fraternity.treasury.setup"
    _description = "Set Up Treasury"

    body_id = fields.Many2one("fraternity.body", required=True)
    company_id = fields.Many2one(related="body_id.company_id")
    has_chart = fields.Boolean(compute="_compute_has_chart", compute_sudo=True)
    chart_template = fields.Selection(
        selection="_select_chart_template", string="Chart of Accounts", help="Empty: that of non-profit entities if the country has one."
    )
    acc_number = fields.Char(string="Bank Account (IBAN)", help="It appears in the invoices. It is also needed to import OFX files.")

    @api.model
    def _select_chart_template(self):
        body = self.env["fraternity.body"].browse(self.env.context.get("default_body_id"))
        return self.env["account.chart.template"].sudo()._select_chart_template(body.sudo().company_id.country_id)

    @api.depends("body_id")
    def _compute_has_chart(self):
        for wizard in self:
            wizard.has_chart = bool(wizard.company_id.chart_template)

    def action_setup(self):
        self.ensure_one()
        self.body_id.check_access("write")
        if not self.env.user.has_group("fraternity.group_manager"):
            raise AccessError(_("Only whoever configures the system can set up a treasury."))
        self.body_id._setup_treasury(chart_template=self.chart_template or None, acc_number=self.acc_number)
        return {"type": "ir.actions.act_window_close"}

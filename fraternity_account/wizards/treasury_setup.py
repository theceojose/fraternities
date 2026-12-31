from odoo import _, api, fields, models
from odoo.exceptions import AccessError

from ..models.fraternity_body import NON_PROFIT_CHARTS


class FraternityTreasurySetup(models.TransientModel):
    """Create the treasury of a body by hand."""

    _name = "fraternity.treasury.setup"
    _description = "Set Up Treasury"

    body_id = fields.Many2one("fraternity.body", required=True)
    company_id = fields.Many2one(related="body_id.company_id")
    has_chart = fields.Boolean(compute="_compute_has_chart", compute_sudo=True, help="With entries, the chart no longer changes.")
    chart_template = fields.Selection(
        selection="_select_chart_template", string="Chart of Accounts", help="Empty: the one that the company has, or that of the country."
    )
    acc_number = fields.Char(string="Bank Account (IBAN)", help="It appears in the invoices. It is also needed to import OFX files.")

    @api.model
    def default_get(self, fields_list):
        """Propose the chart of non-profit entities, if the country has one.

        Odoo gives that of small companies to a Spanish company as soon as it
        is saved, and it can change until the first entry.
        """
        result = super().default_get(fields_list)
        body = self.env["fraternity.body"].browse(result.get("body_id")).sudo()  # only its country and its chart
        company = body.company_id
        chart = NON_PROFIT_CHARTS.get(company.country_id.code)
        template = self.env["account.chart.template"].sudo()._get_chart_template_mapping().get(chart)
        if "chart_template" in fields_list and body._is_chart_installed(template) and not company._existing_accounting():
            result.setdefault("chart_template", chart)
        return result

    @api.model
    def _select_chart_template(self):
        body = self.env["fraternity.body"].browse(self.env.context.get("default_body_id"))
        return self.env["account.chart.template"].sudo()._select_chart_template(body.sudo().company_id.country_id)

    @api.depends("body_id")
    def _compute_has_chart(self):
        for wizard in self:
            company = wizard.company_id
            wizard.has_chart = bool(company.chart_template) and company._existing_accounting()

    def action_setup(self):
        self.ensure_one()
        self.body_id.check_access("write")
        if not self.env.user.has_group("fraternity.group_manager"):
            raise AccessError(_("Only whoever configures the system can set up a treasury."))
        self.body_id._setup_treasury(chart_template=self.chart_template or None, acc_number=self.acc_number)
        return {"type": "ir.actions.act_window_close"}

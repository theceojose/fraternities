from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError

MAX_BODIES = 20


class FraternityCompareWizard(models.TransientModel):
    """The accounts of several lodges side by side, one in each column.

    The supervision writes nothing, so the report is prepared for it here. The
    figures are read later with its own rights.
    """

    _name = "fraternity.compare.wizard"
    _description = "Compare Lodges"

    body_ids = fields.Many2many(
        "fraternity.body", string="Lodges", domain="[('company_id', 'in', allowed_company_ids), ('level', '=', 'local')]", default=lambda self: self._default_bodies()
    )
    date_from = fields.Date(string="From", required=True, default=lambda self: fields.Date.context_today(self).replace(month=1, day=1))
    date_to = fields.Date(string="To", required=True, default=fields.Date.context_today)

    @api.model
    def _default_bodies(self):
        bodies = self.env["fraternity.body"].search([("company_id", "in", self.env.companies.ids), ("level", "=", "local")])
        return bodies if len(bodies) <= MAX_BODIES else bodies.browse()

    def action_compare(self):
        self.ensure_one()
        user = self.env.user
        if not (user.has_group("fraternity.group_supervisor") or user.has_group("fraternity_grand.group_accounts_supervisor")):
            raise AccessError(_("Only the supervision compares the accounts of several lodges."))
        companies = self.body_ids.sudo().company_id
        if companies - self.env.companies:
            raise AccessError(_("Choose the lodges in the menu of companies first."))
        if not companies or len(companies) > MAX_BODIES:
            raise UserError(_("Choose between one and %s lodges.", MAX_BODIES))
        names = {body.company_id: body.display_name for body in self.body_ids.sudo().sorted("id", reverse=True)}
        # sudo: it only creates the frame of the report, for this user.
        instance = self.env["mis.report.instance"].sudo().create(
            {
                "name": _("Accounts of the Lodges"),
                "report_id": self.env.ref("fraternity_grand_oca.mis_report_bodies").id,
                "temporary": True,
                "comparison_mode": True,
                "multi_company": True,
                "company_id": False,
                "company_ids": [(6, 0, companies.ids)],
                "currency_id": self.env.company.currency_id.id,
                "period_ids": [
                    (
                        0,
                        0,
                        {
                            "name": names[company],
                            "sequence": index,
                            "mode": "fix",
                            "source": "actuals",
                            "manual_date_from": self.date_from,
                            "manual_date_to": self.date_to,
                            "analytic_domain": repr([("company_id", "=", company.id)]),
                        },
                    )
                    for index, company in enumerate(companies.sorted("name"))
                ],
            }
        )
        return instance.with_env(self.env).preview()

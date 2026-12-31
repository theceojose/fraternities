from odoo import models
from odoo.fields import Domain

# Models with a company, or a parent with one, that their own module leaves
# open to every internal user. Those that are not installed do no harm here.
WITHOUT_WALL = {
    "account.age.report.configuration.line": "account_age_report_config_id.company_id",
    "account.fiscal.position.account": "company_id",
    "account.lock_exception": "company_id",
    "digest.digest": "company_id",
    "mis.report.instance.period": "report_instance_id.company_id",
    # Name and address of whoever receives an invoice by post.
    "snailmail.letter": "company_id",
}
# Budgets and reports of OCA: any user read them, and even wrote budgets.
ACCOUNTING_MODELS = ("account.age.report.", "account.budget.", "crossovered.budget", "mis.")


class IrRule(models.Model):
    _inherit = "ir.rule"

    def _compute_domain(self, model_name, mode="read"):
        domain = super()._compute_domain(model_name, mode)
        if self.env.su:
            return domain
        path = WITHOUT_WALL.get(model_name)
        if path:
            domain &= Domain(path, "in", [*self.env.companies.ids, False])
        if model_name.startswith(ACCOUNTING_MODELS) and not self.env[model_name].is_transient():
            group = "account.group_account_readonly" if mode == "read" else "account.group_account_invoice"
            if not (self.env.user.has_group(group) or self.env.user.has_group("base.group_system")):
                domain = Domain.FALSE
        return domain

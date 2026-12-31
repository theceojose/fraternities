from odoo import _, fields, models
from odoo.exceptions import UserError
from odoo.fields import Domain

# Chart for non-profit entities of each country, and prefix of its account for
# the dues of the members. The rest use the chart that Odoo proposes.
NON_PROFIT_CHARTS = {"ES": "es_assec"}
DUES_ACCOUNT_PREFIXES = {"es_assec": "720", "es_canary_assoc": "720"}


class FraternityBody(models.Model):
    _inherit = "fraternity.body"

    treasury_ids = fields.One2many("fraternity.treasury", "body_id", string="Treasury")

    def _setup_treasury(self, chart_template=None, acc_number=None):
        """Leave the treasury of the body ready to charge.

        Loads the chart of accounts if the company has none, and creates what
        is missing: bank, cash and charity journals, the dues product and a
        first concept without an amount. Calling it again changes nothing.

        Call it in the same transaction that creates the company. A Spanish
        company saved without a chart gets that of small companies by itself.

        :param chart_template: code of the chart, for example ``es_assec``
        :param acc_number: IBAN of the body, for its bank journal
        :return: the ``fraternity.treasury``
        """
        self.ensure_one()
        treasury = self.env["fraternity.treasury"].sudo().search([("body_id", "=", self.id)], limit=1)
        if treasury:
            return treasury.with_env(self.env)
        # sudo: whoever creates bodies has no accounting rights. Everything
        # below carries the company of this body.
        company = self.sudo().company_id
        body = self.sudo().with_company(company)
        body._load_chart(company, chart_template)
        company = body.company_id
        env = body.env
        bank = body._get_or_create_journal("bank", _("Bank"))
        cash = body._get_or_create_journal("cash", _("Cash"))
        sale = body._get_or_create_journal("sale", _("Invoices"))
        charity = env["account.journal"].create({"name": _("Charity fund"), "type": "cash", "company_id": company.id})
        # The money in cash is already in the box; that of the bank waits for
        # the statement.
        for journal in cash | charity:
            lines = journal.inbound_payment_method_line_ids | journal.outbound_payment_method_line_ids
            lines.payment_account_id = journal.default_account_id
        for payment_type in ("inbound", "outbound"):
            bank._assign_outsanding_account_to_payment_method_lines(payment_type, chart_template=company.chart_template)
        # The mailboxes that Odoo invents for the journals carry the name of the
        # company, and nobody uses them here.
        env["account.journal"].search([("company_id", "=", company.id), ("alias_id", "!=", False)]).alias_id.alias_name = False
        if acc_number and not bank.bank_account_id:
            bank.set_bank_account(acc_number)
        treasury = env["fraternity.treasury"].create(
            {"body_id": body.id, "dues_journal_id": sale.id, "product_id": body._create_dues_product().id, "charity_journal_id": charity.id}
        )
        treasury.charity_account_id = treasury._new_account(_("Charity fund"), "liability_current")
        env["fraternity.dues.plan"].create({"name": _("Dues"), "body_id": body.id, "amount": 0.0})
        return treasury.with_env(self.env)

    def _load_chart(self, company, chart_template):
        Chart = self.env["account.chart.template"]
        chart_template = chart_template or company.chart_template
        if not chart_template:
            charts = Chart._get_chart_template_mapping()
            chart_template = NON_PROFIT_CHARTS.get(company.country_id.code)
            if not chart_template or not self._is_chart_installed(charts.get(chart_template)):
                chart_template = Chart._guess_chart_template(company.country_id)
        if chart_template == company.chart_template:
            return
        if not self._is_chart_installed(Chart._get_chart_template_mapping().get(chart_template)):
            # Odoo would install it here, and save half of the work on the way.
            raise UserError(_("Install first the accounting module of the chart “%s”.", chart_template))
        if company._existing_accounting():
            raise UserError(_("The company already has entries: its chart of accounts cannot change."))
        Chart.try_loading(chart_template, company=company, install_demo=False)

    def _is_chart_installed(self, template):
        if not template:
            return False
        module = self.env["ir.module.module"].sudo().search([("name", "=", template["module"])], limit=1)
        return module.state in ("installed", "to upgrade", "to install")

    def _get_or_create_journal(self, journal_type, name):
        journal = self.env["account.journal"]
        return journal.search([("company_id", "=", self.company_id.id), ("type", "=", journal_type)], limit=1) or journal.create(
            {"name": name, "type": journal_type, "company_id": self.company_id.id}
        )

    def _create_dues_product(self):
        company = self.company_id
        product = self.env["product.product"].create(
            {
                "name": _("Dues"),
                "type": "service",
                "company_id": company.id,
                "taxes_id": [(5,)],
                "supplier_taxes_id": [(5,)],
            }
        )
        prefix = DUES_ACCOUNT_PREFIXES.get(company.chart_template)
        if prefix:
            account = self.env["account.account"].search(
                Domain("company_ids", "in", company.ids) & Domain("code", "=like", f"{prefix}%") & Domain("account_type", "=", "income"),
                limit=1,
            )
            product.property_account_income_id = account
        return product

    def action_setup_treasury(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Set Up Treasury"),
            "res_model": "fraternity.treasury.setup",
            "view_mode": "form",
            "target": "new",
            "context": {"default_body_id": self.id},
        }

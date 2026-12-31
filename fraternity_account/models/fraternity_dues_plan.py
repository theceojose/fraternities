from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

from .fraternity_treasury import MONTHS


class FraternityDuesPlan(models.Model):
    """A concept that a body charges: how much, to whom and on whose behalf.

    Whatever the period of the amount, the charge is counted month by month:
    whoever joins in November, or is on leave, pays the months that apply.
    """

    _name = "fraternity.dues.plan"
    _description = "Dues"
    _order = "body_id, sequence, id"

    name = fields.Char(
        string="Concept", required=True, help="It appears in the invoice. Do not write the name of the body or of the order."
    )
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    body_id = fields.Many2one(
        "fraternity.body",
        required=True,
        ondelete="cascade",
        index=True,
        default=lambda self: self.env["fraternity.treasury"].search([("company_id", "=", self.env.company.id)], limit=1).body_id,
        domain="[('company_id', 'in', allowed_company_ids)]",
    )
    treasury_id = fields.Many2one("fraternity.treasury", compute="_compute_treasury_id", store=True, precompute=True)
    company_id = fields.Many2one(related="body_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    amount = fields.Monetary(required=True)
    period = fields.Selection(
        [("monthly", "per month"), ("quarterly", "per quarter"), ("yearly", "per year")],
        required=True,
        default="monthly",
        help="What the amount covers. It is shared out among its months.",
    )
    payee = fields.Selection(
        [("body", "The body itself"), ("intermediate", "The intermediate body"), ("superior", "The superior body")],
        string="Goes To",
        required=True,
        default="body",
        help="The capitation is collected here on behalf of another body: use an account that shows it is owed.",
    )
    date_start = fields.Date(
        string="Charged From",
        required=True,
        default=lambda self: fields.Date.context_today(self).replace(day=1),
        help="No month before this one is charged.",
    )
    for_principal = fields.Boolean(string="Principal Members", default=True)
    for_secondary = fields.Boolean(string="Secondary Members", default=True)
    for_honorary = fields.Boolean(string="Honorary Members", default=False)
    for_direct = fields.Boolean(string="Direct Members", default=True)
    exempt_years = fields.Integer(string="Exempt After (years as a member)", help="In this body. 0: never.")
    exempt_age = fields.Integer(string="Exempt From (age)", help="0: never.")
    product_id = fields.Many2one(
        "product.product",
        compute="_compute_treasury_id",
        store=True,
        precompute=True,
        readonly=False,
        ondelete="restrict",
        check_company=True,
    )
    account_id = fields.Many2one(
        "account.account",
        string="Account",
        ondelete="restrict",
        check_company=True,
        domain="[('account_type', 'not in', ('asset_receivable', 'liability_payable', 'off_balance'))]",
        help="Empty: that of the product or of the journal.",
    )

    _name_uniq = models.Constraint("UNIQUE(body_id, name)", "The body already has dues with this name.")
    _amount_check = models.Constraint("CHECK(amount >= 0)", "The amount cannot be negative.")
    _exempt_check = models.Constraint("CHECK(exempt_years >= 0 AND exempt_age >= 0)", "The years cannot be negative.")

    @api.depends("body_id")
    def _compute_treasury_id(self):
        for plan in self:
            plan.treasury_id = self.env["fraternity.treasury"].search([("body_id", "=", plan.body_id.id)], limit=1)
            if plan.product_id.company_id != plan.company_id or not plan.product_id:
                plan.product_id = plan.treasury_id.product_id

    @api.constrains("body_id")
    def _check_treasury(self):
        for plan in self:
            if not plan.treasury_id:
                raise ValidationError(_("Set up first the treasury of the body."))

    def _get_month_amount(self, month):
        """Part of the amount for this month. The months of a period add up to it."""
        self.ensure_one()
        months = MONTHS[self.period]
        position = (month.month - 1) % months + 1
        rounded = self.currency_id.round
        return rounded(rounded(self.amount * position / months) - rounded(self.amount * (position - 1) / months))

    def _applies_to(self, membership, month):
        """Whether the member is charged for the month that starts on ``month``.

        A month is charged to whoever is a member on its first day.
        """
        self.ensure_one()
        if month < self.date_start.replace(day=1) or not self[f"for_{membership.kind}"]:
            return False
        if membership.dues_opening_date and month <= membership.dues_opening_date:
            return False
        if not membership._bears_dues_on(month):
            return False
        if self.exempt_years:
            start = membership._fold(month)["start"]
            if start and start + relativedelta(years=self.exempt_years) <= month:
                return False
        birth_date = membership.sudo().member_id.birth_date
        if self.exempt_age and birth_date and birth_date + relativedelta(years=self.exempt_age) <= month:
            return False
        return not membership._is_dues_exempt(self, month)

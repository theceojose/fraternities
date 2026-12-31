from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class FraternityDuesTemplate(models.Model):
    """Concepts that a superior body leaves in the treasury of each new body."""

    _name = "fraternity.dues.template"
    _description = "Dues of a New Body"
    _order = "body_id, sequence, id"

    name = fields.Char(
        string="Concept",
        required=True,
        help="It appears in the invoices of the members. Do not write the name of the body or of the order.",
    )
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    body_id = fields.Many2one(
        "fraternity.body",
        string="Superior Body",
        required=True,
        ondelete="cascade",
        index=True,
        default=lambda self: self.env["fraternity.charter"]._default_grantor(),
    )
    company_id = fields.Many2one(related="body_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    amount = fields.Monetary(required=True)
    period = fields.Selection(
        [("monthly", "per month"), ("quarterly", "per quarter"), ("yearly", "per year")], required=True, default="monthly"
    )
    payee = fields.Selection(
        [("body", "The body itself"), ("intermediate", "The intermediate body"), ("superior", "The superior body")],
        string="Goes To",
        required=True,
        default="body",
    )
    for_principal = fields.Boolean(string="Principal Members", default=True)
    for_secondary = fields.Boolean(string="Secondary Members", default=True)
    for_honorary = fields.Boolean(string="Honorary Members", default=False)
    for_direct = fields.Boolean(string="Direct Members", default=True)
    exempt_years = fields.Integer(string="Exempt After (years as a member)")
    exempt_age = fields.Integer(string="Exempt From (age)")

    _name_uniq = models.Constraint("UNIQUE(body_id, name)", "There is already a concept with this name.")
    _amount_check = models.Constraint(
        "CHECK(amount >= 0 AND exempt_years >= 0 AND exempt_age >= 0)", "The amounts and the years cannot be negative."
    )

    @api.constrains("body_id")
    def _check_body(self):
        for template in self:
            if template.body_id.level == "local":
                raise ValidationError(_("Only a superior body prepares the dues of the bodies below it."))

    _copied_fields = (
        "name",
        "sequence",
        "amount",
        "period",
        "payee",
        "for_principal",
        "for_secondary",
        "for_honorary",
        "for_direct",
        "exempt_years",
        "exempt_age",
    )

    def _copy_to(self, body, date_start):
        """Replace the empty concept of a new treasury with these ones."""
        if not self:
            return
        plans = self.env["fraternity.dues.plan"].with_company(body.company_id)
        plans.search([("body_id", "=", body.id), ("amount", "=", 0)]).unlink()
        plans.create(
            [{"body_id": body.id, "date_start": date_start, **{name: template[name] for name in self._copied_fields}} for template in self]
        )

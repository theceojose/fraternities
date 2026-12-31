from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class FraternityDuesExemption(models.Model):
    """The body forgives the dues of one member for some time."""

    _name = "fraternity.dues.exemption"
    _description = "Exemption from Dues"
    _order = "date_start desc, id desc"
    _rec_name = "membership_id"

    membership_id = fields.Many2one("fraternity.membership", string="Member", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="membership_id.company_id", store=True, index=True)
    body_id = fields.Many2one(related="membership_id.body_id")
    blocked = fields.Boolean(related="membership_id.blocked", store=True)
    plan_id = fields.Many2one(
        "fraternity.dues.plan", string="Concept", ondelete="cascade", domain="[('body_id', '=', body_id)]", help="Empty: every concept."
    )
    date_start = fields.Date(string="From", required=True, default=lambda self: fields.Date.context_today(self).replace(day=1))
    date_end = fields.Date(string="Until", help="Empty: without an end.")
    decision = fields.Char(string="Decided On", help="Date or reference of the agreement. Do not write private reasons.")

    _dates_check = models.Constraint("CHECK(date_end IS NULL OR date_end >= date_start)", "The end is before the start.")

    @api.constrains("membership_id", "plan_id")
    def _check_plan(self):
        for exemption in self:
            if exemption.plan_id and exemption.plan_id.body_id != exemption.membership_id.body_id:
                raise ValidationError(_("The concept belongs to another body."))

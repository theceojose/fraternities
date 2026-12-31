from odoo import fields, models


class FraternityBody(models.Model):
    _inherit = "fraternity.body"

    absence_months = fields.Integer(
        string="Absence Warning (months)",
        default=6,
        help="Months without attending after which the secretary gets a task. 0: no warning. The highest body sets it.",
    )

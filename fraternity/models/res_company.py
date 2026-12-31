from odoo import fields, models


class ResCompany(models.Model):
    _inherit = "res.company"

    fraternity_body_ids = fields.One2many("fraternity.body", "company_id", string="Bodies")

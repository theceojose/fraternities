from odoo import fields, models


class ResCompany(models.Model):
    _name = "res.company"
    # Their names are those of the bodies, and no email carries them.
    _inherit = ["res.company", "fraternity.reserved.name.mixin"]

    fraternity_body_ids = fields.One2many("fraternity.body", "company_id", string="Bodies")

from odoo import fields, models


class ResCompany(models.Model):
    _inherit = "res.company"

    fraternity_body_ids = fields.One2many("fraternity.body", "company_id", string="Bodies")

    def write(self, vals):
        result = super().write(vals)
        if {"name", "email", "phone", "website"} & vals.keys():
            self.env.registry.clear_cache()  # words that must not leave by email
        return result

from odoo import api, fields, models


class ResCompany(models.Model):
    _name = "res.company"
    # Their names are those of the bodies, and no email carries them.
    _inherit = ["res.company", "fraternity.reserved.name.mixin"]

    fraternity_body_ids = fields.One2many("fraternity.body", "company_id", string="Bodies")

    @api.model_create_multi
    def create(self, vals_list):
        """The contact of a company is only seen from that company. Odoo writes
        in it before the company exists, when nobody can see it yet."""
        if self.env.su:
            return super().create(vals_list)
        self.check_access("create")
        self.browse()._fraternity_check_vals(vals_list)
        # sudo: the right to create and the references are checked above.
        return super(ResCompany, self.sudo()).create(vals_list).with_env(self.env)

    def write(self, vals):
        result = super().write(vals)
        if {"name", "email", "phone", "website"} & vals.keys():
            self.env.registry.clear_cache()  # words that must not leave by email
        return result

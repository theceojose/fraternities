from odoo import api, models

# An order module names its offices with these codes, and so its superior body
# gets the accesses without depending on this module.
ROLE_BY_CODE = {
    "grand_master": "grand_master",
    "grand_secretary": "grand_secretary",
    "grand_treasurer": "grand_treasurer",
    "provincial_grand_master": "presiding",
    "provincial_grand_secretary": "provincial_secretary",
    "provincial_grand_treasurer": "treasurer",
}


class FraternityOffice(models.Model):
    _inherit = "fraternity.office"

    @api.model_create_multi
    def create(self, vals_list):
        offices = super().create(vals_list)
        offices._set_superior_roles()
        return offices

    def _set_superior_roles(self):
        """Give the offices of a superior body their access, if they have none."""
        for office in self.filtered(lambda o: not o.access_role and o.code in ROLE_BY_CODE):
            office.access_role = ROLE_BY_CODE[office.code]

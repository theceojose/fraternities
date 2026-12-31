from odoo import api, models

from .fraternity_movement_type import AUTHORITIES

# An order module names its offices with these codes, and so its superior body
# gets the accesses without depending on this module.
ROLE_BY_CODE = {
    "grand_master": "grand_master",
    "grand_secretary": "grand_secretary",
    "grand_treasurer": "grand_treasurer",
    "provincial_grand_master": "presiding",
    "provincial_grand_secretary": "provincial_secretary",
    "provincial_grand_treasurer": "grand_treasurer",
}


class FraternityOffice(models.Model):
    _inherit = "fraternity.office"

    @api.model_create_multi
    def create(self, vals_list):
        offices = super().create(vals_list)
        offices._set_superior_roles()
        offices._connect_authorities()
        return offices

    def write(self, vals):
        result = super().write(vals)
        if {"name", "access_role"} & vals.keys():
            self._connect_authorities()
        return result

    def _connect_authorities(self):
        """The rules that name one of these offices are answered by its access.

        An order loads its rules before its offices.
        """
        for office in self.filtered(lambda o: o.access_role in AUTHORITIES):
            rules = self.env["fraternity.degree.rule"].sudo().search(
                [("degree_id.order_id", "=", office.order_id.id), ("dispensation_authority", "=ilike", office.name)]
            )
            rules.dispensation_role = office.access_role
            types = self.env["fraternity.movement.type"].sudo().with_context(active_test=False).search(
                [("order_id", "in", (office.order_id.id, False)), ("authority", "=ilike", office.name)]
            )
            types.authority_role = office.access_role

    def _set_superior_roles(self):
        """Give the offices of a superior body their access, if they have none."""
        for office in self.filtered(lambda o: not o.access_role and o.code in ROLE_BY_CODE):
            office.access_role = ROLE_BY_CODE[office.code]

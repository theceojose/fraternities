from odoo import models


class FraternityMemberLoader(models.AbstractModel):
    _inherit = "fraternity.member.loader"

    def _import_opening_balance(self, membership, amount, date):
        """What the member owed before the installation, as a posted entry."""
        # sudo: the secretary who loads the list has no accounting rights.
        if not self.env["fraternity.treasury"].sudo().search_count([("body_id", "=", membership.body_id.id)], limit=1):
            return super()._import_opening_balance(membership, amount, date)
        membership._create_opening_balance(amount, date)
        return True

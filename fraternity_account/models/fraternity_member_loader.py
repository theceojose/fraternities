from odoo import models


class FraternityMemberLoader(models.AbstractModel):
    _inherit = "fraternity.member.loader"

    def _has_treasury(self, body):
        # sudo: the secretary who loads the list has no accounting rights.
        return bool(self.env["fraternity.treasury"].sudo().search_count([("body_id", "=", body.id)], limit=1))

    def _enter(self, body, row, movement_type, balance_date, member=None, authorization=None):
        """Whoever was already a member and owed nothing on that date is charged from then on, as those who owed."""
        membership, recorded = super()._enter(body, row, movement_type, balance_date, member=member, authorization=authorization)
        if balance_date and movement_type.kind == "initial" and not membership.dues_opening_date and self._has_treasury(body):
            membership.dues_opening_date = balance_date
        return membership, recorded

    def _import_opening_balance(self, membership, amount, date):
        """What the member owed before the installation, as a posted entry."""
        if not self._has_treasury(membership.body_id):
            return super()._import_opening_balance(membership, amount, date)
        membership._create_opening_balance(amount, date)
        return True

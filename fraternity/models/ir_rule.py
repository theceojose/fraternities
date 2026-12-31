from odoo import _, models
from odoo.exceptions import AccessError


class IrRule(models.Model):
    _inherit = "ir.rule"

    def _make_access_error(self, operation, records):
        """In debug mode Odoo names the forbidden records, and anybody can turn
        that mode on in the address bar: the name of a member would be read."""
        error = super()._make_access_error(operation, records)
        if self.env.user.has_group("base.group_system") or not self.env.user.has_group("base.group_no_one"):
            return error
        neutral = AccessError(_("You are not allowed to access this record."))
        if hasattr(error, "context"):
            neutral.context = error.context
        return neutral

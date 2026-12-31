from odoo import _, fields, models
from odoo.exceptions import ValidationError


class FraternityTransfer(models.Model):
    _inherit = "fraternity.transfer"

    def action_request(self):
        """Say it here, where the debt is known, and not in the destination."""
        self.check_access("write")
        today = fields.Date.context_today(self)
        types = self.env["fraternity.movement.type"]
        for transfer in self.filtered(lambda t: t.is_origin):
            departure = types._find("transfer_out", transfer.order_id)
            if departure.blocked_by_debt and transfer.membership_id._get_debt_on(today):
                raise ValidationError(_("The member owes dues to the body: they must be settled first."))
        return super().action_request()

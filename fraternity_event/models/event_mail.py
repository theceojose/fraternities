from odoo import _, api, models
from odoo.exceptions import ValidationError


class EventMail(models.Model):
    _inherit = "event.mail"

    @api.constrains("event_id")
    def _check_not_a_meeting(self):
        """These emails carry the name and the ticket of the event."""
        if self.event_id.filtered("body_id"):
            raise ValidationError(_("The meetings of a body send their own notice, and no other email."))

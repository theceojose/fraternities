from odoo import models


class MailMail(models.Model):
    _inherit = "mail.mail"

    def _fraternity_is_reserved(self):
        """A meeting is an event: its emails say nothing either."""
        if super()._fraternity_is_reserved():
            return True
        if self.model not in ("event.event", "event.registration"):
            return False
        record = self.env[self.model].sudo().browse(self.res_id).exists()
        event = record.event_id if self.model == "event.registration" else record
        return not event or bool(event.body_id)

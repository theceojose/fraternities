from odoo import api, models


class ResUsers(models.Model):
    _inherit = "res.users"

    @api.model
    def _get_fraternity_forbidden_for_supervisor(self):
        """The lowest group of the event application already writes."""
        return super()._get_fraternity_forbidden_for_supervisor() | self.env.ref("event.group_event_registration_desk")

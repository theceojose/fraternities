import re

from odoo import _, api, models
from odoo.exceptions import ValidationError


class FraternityMeetingType(models.Model):
    _inherit = "fraternity.meeting.type"

    @api.constrains("name", "order_id")
    def _check_name_without_degree(self):
        """The type is part of the name of the meeting, which every member reads."""
        for meeting_type in self:
            for lang, _label in self.env["res.lang"].get_installed():
                name = meeting_type.with_context(lang=lang).name or ""
                degrees = self.env["fraternity.degree"].with_context(lang=lang, active_test=False)
                for degree in degrees.search([("order_id", "=", meeting_type.order_id.id)]):
                    if degree.name and re.search(rf"(?<!\w){re.escape(degree.name)}(?!\w)", name, re.IGNORECASE):
                        raise ValidationError(
                            _("Every member reads the type of a meeting: it cannot name a degree. Reserve the item of the agenda instead.")
                        )

from dateutil.relativedelta import relativedelta

from odoo import models


class FraternityDegreeAward(models.Model):
    _inherit = "fraternity.degree.award"

    def _get_attendance_rate(self, date_from):
        """From the day after the previous degree to the day before this one."""
        self.ensure_one()
        day = relativedelta(days=1)
        attendance = self.membership_id._get_attendance(date_from + day, self.date - day)
        if not attendance["meetings"]:
            return super()._get_attendance_rate(date_from)
        return attendance["rate"]

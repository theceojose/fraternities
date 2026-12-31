from odoo import models


class FraternityMinutes(models.Model):
    _name = "fraternity.minutes"
    _inherit = ["fraternity.minutes", "fraternity.supervised.mixin"]

    _supervised_subject = "minutes"


class FraternityMinutesSignature(models.Model):
    _name = "fraternity.minutes.signature"
    _inherit = ["fraternity.minutes.signature", "fraternity.supervised.mixin"]

    _supervised_subject = "minutes"

    def _get_supervised_records(self):
        return self.minutes_id

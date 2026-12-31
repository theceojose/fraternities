from odoo import models


class FraternityBody(models.Model):
    _inherit = "fraternity.body"

    def _setup_treasury(self, chart_template=None, acc_number=None):
        treasury = super()._setup_treasury(chart_template=chart_template, acc_number=acc_number)
        treasury._set_sheet_mapping()
        return treasury

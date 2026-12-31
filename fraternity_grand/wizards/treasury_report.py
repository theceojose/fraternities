from odoo import api, models


class FraternityTreasuryReport(models.TransientModel):
    _inherit = "fraternity.treasury.report"

    @api.model
    def _get_reader_groups(self):
        return [*super()._get_reader_groups(), "fraternity_grand.group_accounts_supervisor"]

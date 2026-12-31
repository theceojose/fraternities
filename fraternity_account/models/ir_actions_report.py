from odoo import models


class IrActionsReport(models.Model):
    _inherit = "ir.actions.report"

    def _get_rendering_context(self, report, docids, data):
        """The portal calls "proforma" an invoice that the treasurer has not
        printed or sent, and dues are issued without either."""
        data = super()._get_rendering_context(report, docids, data)
        if data.get("proforma") and report.model == "account.move":
            # sudo: only to know whether they are of a member; nothing of it is shown.
            moves = self.env["account.move"].sudo().browse(docids)
            if all(move.fraternity_membership_id for move in moves):
                data["proforma"] = False
        return data

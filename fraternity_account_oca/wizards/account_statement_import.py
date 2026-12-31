from odoo import models


class AccountStatementImport(models.TransientModel):
    _inherit = "account.statement.import"

    def _parse_file(self, data_file):
        """The bank has a format for Excel by default, and OFX does not use it."""
        self.ensure_one()
        if self.sheet_mapping_id and (self.statement_filename or "").lower().endswith((".ofx", ".qfx")):
            self.sheet_mapping_id = False
        return super()._parse_file(data_file)

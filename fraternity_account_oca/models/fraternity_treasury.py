from odoo import _, api, models
from odoo.exceptions import UserError


class FraternityTreasury(models.Model):
    _inherit = "fraternity.treasury"

    def _get_bank_journals(self):
        return self.env["account.journal"].search([("company_id", "in", self.company_id.ids), ("type", "=", "bank")])

    def _set_sheet_mapping(self):
        """Excel files of the bank: a simple format, unless there is another."""
        mapping = self.env.ref("fraternity_account_oca.sheet_mapping_simple", raise_if_not_found=False)
        # sudo: a default of the journal, set when the treasury is created.
        journals = self.sudo()._get_bank_journals().filtered(lambda journal: not journal.default_sheet_mapping_id)
        journals.default_sheet_mapping_id = mapping

    @api.model
    def _action_import_statement(self):
        """Open the import on the bank of the body, without the dashboard."""
        journals = self.env["account.journal"].search([("company_id", "=", self.env.company.id), ("type", "=", "bank")])
        if not journals:
            raise UserError(_("The body has no bank journal."))
        if len(journals) > 1:
            return self.env["ir.actions.actions"]._for_xml_id("account.open_account_journal_dashboard_kanban")
        return journals.import_account_statement()

from odoo import models


class FraternityMember(models.Model):
    _inherit = "fraternity.member"

    def _block(self, purge_date):
        """The entries stay, because the law asks for them, without the name."""
        result = super()._block(purge_date)
        partners = self.sudo().partner_id
        self.env["account.move"].sudo().search([("partner_id", "in", partners.ids)])._compute_invoice_partner_display_info()
        return result

    def _purge(self):
        memberships = self.sudo().with_context(active_test=False).membership_ids
        charges = self.env["fraternity.dues.charge"].sudo().search([("membership_id", "in", memberships.ids)])
        charges.with_context(fraternity_purge=True).unlink()
        self.env["account.move"].sudo().search([("fraternity_membership_id", "in", memberships.ids)]).fraternity_membership_id = False
        self.sudo().partner_id._fraternity_forget_accounting()
        return super()._purge()

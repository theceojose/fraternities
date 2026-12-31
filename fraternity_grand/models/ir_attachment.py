from odoo import models
from odoo.fields import Domain


class IrAttachment(models.Model):
    _inherit = "ir.attachment"

    def _fraternity_shared_documents(self):
        """All the lodges read the contact of their superior body: not its files."""
        shared = super()._fraternity_shared_documents()
        foreign = Domain("fraternity_ref_company_ids", "!=", False) & Domain(
            "fraternity_ref_company_ids", "not in", self.env.companies.ids
        )
        shared["res.partner"] = Domain(shared["res.partner"]) | foreign
        return shared

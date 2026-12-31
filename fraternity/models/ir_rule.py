from odoo import _, models
from odoo.exceptions import AccessError


class IrRule(models.Model):
    _inherit = "ir.rule"

    def _make_access_error(self, operation, records):
        """In developer mode Odoo writes the name of the hidden record.

        With it, trying numbers in the address is enough to read the members
        of another body or the titles reserved to a degree.
        """
        original = super()._make_access_error(operation, records)
        description = self.env["ir.model"]._get(records._name).name or records._name
        error = AccessError(
            _("You may not do this with “%(description)s” (%(model)s).", description=description, model=records._name)
        )
        if getattr(original, "context", None):
            error.context = original.context
        return error

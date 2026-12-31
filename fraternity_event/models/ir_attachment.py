from odoo import models


class IrAttachment(models.Model):
    _inherit = "ir.attachment"

    def _inaccessible_comodel_records(self, model_and_ids, operation):
        """The scanned copy and the images of approved minutes are part of them."""
        yield from super()._inaccessible_comodel_records(model_and_ids, operation)
        ids = [id_ for id_ in model_and_ids.get("fraternity.minutes", ()) if id_]
        if ids and operation != "read" and not self.env.su:
            # sudo: only to know which ones are closed.
            minutes = self.env["fraternity.minutes"].sudo().browse(ids).exists()
            yield from (("fraternity.minutes", record.id) for record in minutes if record.state not in ("draft", "read"))

from odoo import models


class IrBinary(models.AbstractModel):
    _inherit = "ir.binary"

    def _find_record(self, *args, **kwargs):
        """A file opened by its address leaves the same trace as its record."""
        record = super()._find_record(*args, **kwargs)
        target = record
        if record._name == "ir.attachment":
            owner = record.sudo()
            if owner.res_model in self.env and owner.res_id:
                target = self.env[owner.res_model].browse(owner.res_id)
        if hasattr(target, "_log_supervision"):
            target.with_env(self.env)._log_supervision("read")
        return record

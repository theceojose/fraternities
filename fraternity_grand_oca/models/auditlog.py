from odoo import _, api, models

from odoo.addons.auditlog.models.auditlog_rule import FIELDS_BLACKLIST

# What these records say must be erased with them, so the log only keeps who,
# when and which number.
RESERVED = ("fraternity.", "res.partner", "event.registration")


def is_reserved(model):
    return (model or "").startswith(RESERVED)


class AuditlogRule(models.Model):
    """The log of OCA copies every value that somebody reads.

    That copy would survive the erasure of a member and would show the minutes
    of a degree to whoever administers the log.
    """

    _inherit = "auditlog.rule"

    def _create_log_line_on_read(self, log_vals, fields_list, read_values, fields_to_exclude):
        model = self.env["ir.model"].sudo().browse(log_vals["model_id"]).model
        if is_reserved(model):
            # Without lines nothing would be written down, so there is one, empty.
            names = [name for name in fields_list if name not in FIELDS_BLACKLIST]
            return super()._create_log_line_on_read(log_vals, names[:1], read_values, [])
        return super()._create_log_line_on_read(log_vals, fields_list, read_values, fields_to_exclude)

    def _is_reserved_log(self, log_vals):
        return is_reserved(self.env["ir.model"].sudo().browse(log_vals["model_id"]).model)

    @staticmethod
    def _without_values(vals):
        return {**vals, "old_value": False, "new_value": False, "old_value_text": False, "new_value_text": False}

    def _prepare_log_line_vals_on_read(self, log_vals, field, read_values):
        vals = super()._prepare_log_line_vals_on_read(log_vals, field, read_values)
        return self._without_values(vals) if self._is_reserved_log(log_vals) else vals

    def _prepare_log_line_vals_on_write(self, log_vals, field, old_values, new_values):
        vals = super()._prepare_log_line_vals_on_write(log_vals, field, old_values, new_values)
        return self._without_values(vals) if self._is_reserved_log(log_vals) else vals

    def _prepare_log_line_vals_on_create(self, log_vals, field, new_values):
        vals = super()._prepare_log_line_vals_on_create(log_vals, field, new_values)
        return self._without_values(vals) if self._is_reserved_log(log_vals) else vals


class AuditlogLog(models.Model):
    _inherit = "auditlog.log"

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            model = self.env["ir.model"].sudo().browse(vals.get("model_id")).model
            if is_reserved(model):
                vals["name"] = _("no. %s", vals["res_id"]) if vals.get("res_id") else False
        return super().create(vals_list)

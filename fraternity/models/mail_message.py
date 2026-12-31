from odoo import api, fields, models


class MailMessage(models.Model):
    _inherit = "mail.message"

    # Odoo lets the author and the recipients read a message even if they
    # cannot read its record any more; a global rule on this field does not.
    fraternity_blocked = fields.Boolean(index="btree_not_null", readonly=True, copy=False, groups="base.group_system")


class MailPresence(models.Model):
    _inherit = "mail.presence"

    @api.model
    def _try_update_presence(self, user_or_guest, inactivity_period=0):
        """Odoo tells whoever reads a contact when he connects."""
        if user_or_guest._name == "res.users" and user_or_guest.sudo().share and user_or_guest.sudo().partner_id.fraternity_member_ids:
            return None
        return super()._try_update_presence(user_or_guest, inactivity_period)

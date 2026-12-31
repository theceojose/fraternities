from odoo import fields, models


class MailMessage(models.Model):
    _inherit = "mail.message"

    # Odoo lets the author and the recipients read a message even if they
    # cannot read its record any more; a global rule on this field does not.
    fraternity_blocked = fields.Boolean(index="btree_not_null", readonly=True, copy=False, groups="base.group_system")

from odoo import _, models
from odoo.exceptions import AccessError


class FraternityDocument(models.Model):
    _inherit = "fraternity.document"

    def _check_can_publish(self):
        """What a superior body publishes reaches every lodge: its secretary approves it."""
        super()._check_can_publish()
        if self.env.su:
            return
        superior = self.filtered(lambda document: document.sudo().body_id.level == "superior")
        if superior and not self.env.user.has_group("fraternity_grand.group_grand_secretary"):
            raise AccessError(_("Only the Grand Secretary publishes the documents of the superior body."))

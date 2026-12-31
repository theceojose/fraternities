from odoo import _, api, fields, models
from odoo.exceptions import AccessError


class FraternityDocument(models.Model):
    _inherit = "fraternity.document"

    can_publish = fields.Boolean(compute="_compute_can_publish", help="For the buttons. What decides is the check of the method.")

    @api.depends("body_id")
    @api.depends_context("uid", "allowed_company_ids")
    def _compute_can_publish(self):
        for document in self:
            try:
                document._check_can_publish()
                document.can_publish = True
            except AccessError:
                document.can_publish = False

    def _check_can_publish(self):
        """What a superior body publishes reaches every lodge: its secretary approves it."""
        super()._check_can_publish()
        if self.env.su:
            return
        superior = self.filtered(lambda document: document.sudo().body_id.level == "superior")
        if superior and not self.env.user.has_group("fraternity_grand.group_grand_secretary"):
            raise AccessError(_("Only the Grand Secretary publishes the documents of the superior body."))

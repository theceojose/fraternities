from odoo import _, fields, models
from odoo.exceptions import UserError


class FraternityPeerConnect(models.TransientModel):
    """The code that the superior body gave, after reading what will leave."""

    _name = "fraternity.peer.connect"
    _description = "Connect with the Superior Body"

    peer_id = fields.Many2one("fraternity.peer", required=True, ondelete="cascade")
    url = fields.Char(string="Address", related="peer_id.url")
    sent_fields = fields.Html(related="peer_id.sent_fields")
    has_read = fields.Boolean(string="I have read which data will leave this system")
    code = fields.Char(help="It works once.")

    def action_connect(self):
        self.ensure_one()
        if not self.has_read:
            raise UserError(_("Read first which data will leave this system."))
        if not self.code:
            raise UserError(_("Write the code."))
        self.peer_id.check_access("write")
        self.peer_id._connect(self.code)
        self.code = False
        return {"type": "ir.actions.act_window_close"}

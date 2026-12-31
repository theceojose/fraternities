from odoo import _, fields, models
from odoo.exceptions import UserError
from odoo.tools import email_normalize


class FraternityProposeEmailWizard(models.TransientModel):
    """New email of a member, written by the secretary."""

    _name = "fraternity.propose.email.wizard"
    _description = "Change the Email of a Member"

    membership_id = fields.Many2one("fraternity.membership", required=True, ondelete="cascade")
    email = fields.Char(string="New Email", required=True)

    def action_propose(self):
        self.ensure_one()
        email = email_normalize(self.email)
        if not email:
            raise UserError(_("Write a valid email address."))
        self.membership_id._portal_propose_email(email)
        return {"type": "ir.actions.act_window_close"}

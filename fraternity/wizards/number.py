from odoo import fields, models


class FraternityNumberWizard(models.TransientModel):
    _name = "fraternity.number.wizard"
    _description = "Member Number Received"

    candidate_id = fields.Many2one("fraternity.candidate")
    membership_id = fields.Many2one("fraternity.membership")
    number = fields.Char(string="Member Number", required=True)
    reference = fields.Char(string="Registration Letter")

    def action_save(self):
        self.ensure_one()
        if self.membership_id:
            self.membership_id._set_received_number(self.number)
        else:
            self.candidate_id._set_received_number(self.number, self.reference)
        return {"type": "ir.actions.act_window_close"}

from odoo import _, api, fields, models
from odoo.exceptions import UserError


class FraternityRequestAnswerWizard(models.TransientModel):
    """Answer of the superior body, or opinion of the one in the middle."""

    _name = "fraternity.request.answer.wizard"
    _description = "Answer a Request"

    request_id = fields.Many2one("fraternity.request", required=True, ondelete="cascade")
    decision = fields.Selection(
        [("grant", "Grant"), ("refuse", "Refuse"), ("favourable", "Favourable Opinion"), ("unfavourable", "Unfavourable Opinion")],
        required=True,
        default="grant",
    )
    kind = fields.Selection(related="request_id.kind")
    needs_number = fields.Boolean(related="request_id.needs_number")
    reference = fields.Char(help="Number of the letter. Empty: the reference of the request.")
    number = fields.Char(string="Member Number")
    note = fields.Text(string="Text of the Answer", help="The body that asked reads it.")

    def action_answer(self):
        self.ensure_one()
        request = self.request_id
        request.check_access("read")
        if self.decision in ("grant", "refuse"):
            request._check_can_answer()
        else:
            request._check_can_inform()
        if self.decision == "grant":
            request._grant(self.reference, {"number": self.number, "note": self.note})
        elif self.decision == "refuse":
            request._refuse(self.note)
        else:
            request._inform(self.decision == "favourable", self.note)
        return {"type": "ir.actions.act_window_close"}


class FraternityReturnAnswerWizard(models.TransientModel):
    """Give a return back, with what is wrong in each line."""

    _name = "fraternity.return.answer.wizard"
    _description = "Give a Return Back"

    return_id = fields.Many2one("fraternity.return", required=True, ondelete="cascade")
    note = fields.Text(string="General Reason")
    line_ids = fields.One2many(
        "fraternity.return.answer.wizard.line", "wizard_id", compute="_compute_line_ids", store=True, readonly=False
    )

    @api.depends("return_id")
    def _compute_line_ids(self):
        for wizard in self:
            wizard.line_ids = [(5,)] + [(0, 0, {"line_id": line.id, "error": line.error}) for line in wizard.return_id.line_ids]

    def action_return(self):
        self.ensure_one()
        self.return_id.check_access("read")
        self.return_id._check_can_answer()
        lines = self.line_ids.filtered("error")
        if lines.line_id.return_id - self.return_id:
            raise UserError(_("A line belongs to another return."))
        self.return_id._return(self.note, {line.line_id.id: line.error for line in lines})
        return {"type": "ir.actions.act_window_close"}


class FraternityReturnAnswerWizardLine(models.TransientModel):
    _name = "fraternity.return.answer.wizard.line"
    _description = "Line of an Answer to a Return"

    wizard_id = fields.Many2one("fraternity.return.answer.wizard", required=True, ondelete="cascade")
    line_id = fields.Many2one("fraternity.return.line", required=True, ondelete="cascade")
    sequence = fields.Integer(related="line_id.sequence")
    description = fields.Char(related="line_id.description")
    member_name = fields.Char(related="line_id.member_name")
    member_number = fields.Char(related="line_id.member_number")
    date = fields.Date(related="line_id.date")
    error = fields.Char(string="What Is Wrong")

from odoo import _, api, fields, models
from odoo.exceptions import UserError


class FraternityMemberAddWizard(models.TransientModel):
    _inherit = "fraternity.member.add.wizard"

    recognized_body_id = fields.Many2one("fraternity.recognized.body", string="Jurisdiction of Origin")
    origin_name = fields.Char(string="Origin Not in the List", help="The superior body verifies it before it answers.")
    is_answered_here = fields.Boolean(compute="_compute_is_answered_here", compute_sudo=True)

    @api.depends("body_id")
    def _compute_is_answered_here(self):
        for wizard in self:
            wizard.is_answered_here = bool(wizard.body_id and wizard.body_id._get_managing_body())

    def action_add(self):
        self.ensure_one()
        if not self.from_outside:
            return super().action_add()
        if self.is_answered_here and self.authorization == "authorization" and (self.authorization_ref or self.authorization_date):
            raise UserError(_("The authorization arrives with the answer of the superior body: it is not written by hand."))
        origin = {"recognized_body_id": self.recognized_body_id.id, "origin_name": (self.origin_name or "").strip() or False}
        return super(FraternityMemberAddWizard, self.with_context(fraternity_origin=origin)).action_add()


class FraternityRequestAnswerWizard(models.TransientModel):
    _inherit = "fraternity.request.answer.wizard"

    recognized_body_id = fields.Many2one(
        "fraternity.recognized.body", string="Jurisdiction of Origin", compute="_compute_recognized_body_id", store=True, readonly=False
    )
    asks_origin = fields.Boolean(compute="_compute_recognized_body_id", store=True)

    @api.depends("request_id")
    def _compute_recognized_body_id(self):
        for wizard in self:
            entry = wizard.request_id.sudo().entry_request_id
            wizard.asks_origin = entry.type_id.from_outside
            wizard.recognized_body_id = entry.recognized_body_id

    def action_answer(self):
        self.ensure_one()
        entry = self.request_id.sudo().entry_request_id
        if self.decision == "grant" and self.recognized_body_id != entry.recognized_body_id:
            self.request_id.check_access("read")
            self.request_id._check_can_answer()
            self.recognized_body_id.check_access("read")
            entry.recognized_body_id = self.recognized_body_id
        return super().action_answer()

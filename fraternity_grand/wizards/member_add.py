from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError


class FraternityMemberAddWizard(models.TransientModel):
    _inherit = "fraternity.member.add.wizard"

    recognized_body_id = fields.Many2one("fraternity.recognized.body", string="Jurisdiction of Origin")
    origin_name = fields.Char(string="Origin Not in the List", help="The superior body verifies it before it answers.")
    is_answered_here = fields.Boolean(compute="_compute_is_answered_here", compute_sudo=True)
    is_first_officer = fields.Boolean(compute="_compute_is_first_officer")

    @api.depends("body_id")
    @api.depends_context("allowed_company_ids")
    def _compute_is_first_officer(self):
        """Another body, just created: its own officers cannot sign in yet."""
        for wizard in self:
            wizard.is_first_officer = bool(wizard.body_id) and wizard.body_id.sudo().company_id not in self.env.companies

    @api.depends("body_id")
    def _compute_is_answered_here(self):
        for wizard in self:
            wizard.is_answered_here = bool(wizard.body_id and wizard.body_id._get_managing_body())

    def _check_first_officer(self):
        """Whoever created a body puts in each office with access its first holder, and nobody else.

        From then on the body registers its own members and installs its officers.
        """
        body = self.body_id.sudo()
        charter = body.charter_ids.filtered(lambda c: c.state == "done")[:1]
        if not charter:
            raise AccessError(_("Choose your own body."))
        charter.with_env(self.env)._check_can_create()
        if self.from_outside or self.state != "active":
            raise ValidationError(_("A first officer is an active member of this jurisdiction."))
        if not self.office_id.access_role:
            raise ValidationError(_("Choose an office with access: presiding officer, secretary or treasurer. The rest are added by the secretary."))
        if self.env["fraternity.office.term"].sudo().search_count([("body_id", "=", body.id), ("office_id", "=", self.office_id.id)], limit=1):
            raise UserError(_("Somebody already holds or has held this office: now its secretary installs the officers."))

    def action_add(self):
        self.ensure_one()
        if self.is_first_officer:
            self._check_first_officer()
            # sudo: checked above. Whoever creates the body does not work in it.
            result = super(FraternityMemberAddWizard, self.sudo()).action_add()
            waiting = result.get("res_model") == "fraternity.entry.request"
            message = _("This person already belongs to another body: answer the request now, in Requests.") if waiting else _("Recorded. If the office has a mailbox, its invitation has been sent.")
            return {
                "type": "ir.actions.client",
                "tag": "display_notification",
                "params": {"type": "success", "message": message, "sticky": waiting, "next": {"type": "ir.actions.act_window_close"}},
            }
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

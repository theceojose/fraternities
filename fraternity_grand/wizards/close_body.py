from odoo import SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

CURRENT = ("active", "leave", "suspended")


class FraternityCloseBodyWizard(models.TransientModel):
    """Close a body. Its members leave first, and nothing is deleted."""

    _name = "fraternity.close.body.wizard"
    _description = "Close a Body"

    body_id = fields.Many2one("fraternity.body", required=True, domain="[('state', '!=', 'closed'), ('level', '!=', 'superior')]")
    order_id = fields.Many2one(related="body_id.order_id")
    date = fields.Date(string="Closed On", required=True, default=fields.Date.context_today)
    reason = fields.Text(required=True)
    member_count = fields.Integer(string="Members Who Have Not Left", compute="_compute_situation", compute_sudo=True)
    pending = fields.Text(string="Before Closing", compute="_compute_situation", compute_sudo=True)
    way_out = fields.Selection(
        [("none", "They have already left"), ("end", "End their memberships"), ("transfer", "Ask another body to receive them")],
        string="Members",
        required=True,
        default="none",
    )
    type_id = fields.Many2one(
        "fraternity.movement.type",
        string="With the Movement",
        domain="[('membership_state', '=', 'ended'), ('order_id', 'in', (order_id, False)), ('kind', 'in', ('resignation', 'other'))]",
    )
    destination_id = fields.Many2one(
        "fraternity.body", string="Body That Receives Them", domain="[('level', '=', 'local'), ('state', '=', 'active'), ('id', '!=', body_id)]"
    )

    def _get_current_memberships(self):
        # sudo: the superior body does not read the members with this access.
        return self.env["fraternity.membership"].sudo().with_context(active_test=False).search(
            [("body_id", "=", self.body_id.id), ("state", "in", CURRENT)]
        )

    @api.depends("body_id")
    def _compute_situation(self):
        for wizard in self:
            wizard.member_count = len(wizard._get_current_memberships()) if wizard.body_id else 0
            wizard.pending = "\n".join(wizard._get_pending()) if wizard.body_id else False

    def _get_pending(self):
        """What somebody should look at. It does not stop the closing."""
        body = self.body_id.sudo()
        notes = []
        debt = body._get_capita_debt()[0]
        if debt:
            notes.append(_("It owes capitation: %s.", body.company_id.currency_id.format(debt)))
        if body._count_pending():
            notes.append(_("It has requests without an answer."))
        candidates = self.env["fraternity.candidate"].sudo().search_count(
            [("body_id", "=", body.id), ("state", "in", ("petition", "investigation", "ballot", "accepted"))]
        )
        if candidates:
            notes.append(_("It has open files of candidates: %s.", candidates))
        return notes

    def _check_can_close(self):
        user = self.env.user
        if not (self.env.su or user.has_group("fraternity.group_manager") or user.has_group("fraternity_grand.group_grand_secretary")):
            raise AccessError(_("Only the superior body closes another one."))
        root = self.body_id._get_root()
        if self.body_id.sudo() == root or (not self.env.su and root.company_id not in self.env.companies):
            raise AccessError(_("Only the superior body closes another one."))

    def action_close(self):
        self.ensure_one()
        self._check_can_close()
        # As the superuser: the superior body writes in the lodge only here,
        # after the check above, and the lodge keeps the record of the reason.
        wizard = self.with_user(SUPERUSER_ID)
        body = wizard.body_id
        if body.state == "closed":
            raise UserError(_("The body is already closed."))
        if self.date > fields.Date.context_today(self):
            raise ValidationError(_("The date of the closing is in the future."))
        if body.child_ids.filtered(lambda child: child.state != "closed"):
            raise UserError(_("Other bodies depend on this one: close them or change where they depend first."))
        memberships = wizard._get_current_memberships()
        if self.way_out == "end":
            wizard._end_memberships(memberships)
        elif self.way_out == "transfer" and memberships:
            wizard._request_transfers(memberships)
            return {
                "type": "ir.actions.client",
                "tag": "display_notification",
                "params": {
                    "type": "info",
                    "sticky": True,
                    "message": _("The other body has been asked to receive them. Close this one when it has accepted."),
                    "next": {"type": "ir.actions.act_window_close"},
                },
            }
        if wizard._get_current_memberships():
            raise UserError(_("There are still members in the body: transfer them or end their memberships first."))
        wizard._close()
        return {"type": "ir.actions.act_window_close"}

    def _end_memberships(self, memberships):
        # An expulsion or a death would follow the person to his other bodies.
        movement_type = self.type_id
        if movement_type.membership_state != "ended" or movement_type.kind not in ("resignation", "other"):
            raise UserError(_("Choose the movement that ends the memberships."))
        for membership in memberships:
            movement = self.env["fraternity.movement"].create(
                {
                    "membership_id": membership.id,
                    "type_id": self.type_id.id,
                    "date_effective": self.date,
                    "reason": _("Closing of the body: %s", self.reason),
                }
            )
            movement._check_and_record()

    def _request_transfers(self, memberships):
        if not self.destination_id.number:
            raise UserError(_("Choose a body with a number to receive the members."))
        Transfer = self.env["fraternity.transfer"]
        asked = Transfer.search([("membership_id", "in", memberships.ids), ("state", "=", "requested")]).membership_id
        transfers = Transfer.create(
            [
                {"membership_id": membership.id, "destination_number": self.destination_id.number, "reason": self.reason}
                for membership in memberships - asked
            ]
        )
        transfers.with_context(allowed_company_ids=self.body_id.company_id.ids).action_request()

    def _close(self):
        """The accesses first: Odoo does not archive a company with open users."""
        body = self.body_id
        body.access_ids.filtered(lambda access: access.state != "closed")._close("closed")
        body.write({"state": "closed", "date_closed": self.date})
        body.message_post(body=_("Closed on %(date)s: %(reason)s", date=self.date, reason=self.reason))
        company = body.company_id
        if self.env["fraternity.body"].with_context(active_test=False).search_count([("company_id", "=", company.id), ("state", "!=", "closed")], limit=1):
            return  # another body uses the same treasury
        # Whoever has it as his main company, for example the administrator.
        for user in self.env["res.users"].search([("company_id", "=", company.id)]):
            others = (user.company_ids - company).filtered("active")
            if not others:
                raise UserError(_("The user “%s” only works in this company: archive it or change its company first.", user.name))
            user.write({"company_id": others[0].id, "company_ids": [(3, company.id)]})
        company.active = False
        self.env["fraternity.body"]._update_supervision()

from odoo import SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError


class FraternityTransfer(models.Model):
    """Move to another body in two steps: the member stays until accepted."""

    _name = "fraternity.transfer"
    _description = "Transfer"
    _inherit = ["fraternity.uuid.mixin"]
    _order = "id desc"

    membership_id = fields.Many2one("fraternity.membership", required=True, ondelete="cascade", index=True)
    member_id = fields.Many2one(related="membership_id.member_id", store=True, index=True)
    company_id = fields.Many2one(related="membership_id.company_id", store=True, index=True)
    body_id = fields.Many2one(related="membership_id.body_id", string="From", store=True)
    blocked = fields.Boolean(related="membership_id.blocked", store=True)
    order_id = fields.Many2one(related="membership_id.order_id", store=True)
    destination_number = fields.Char(string="Number of the Destination", required=True)
    destination_id = fields.Many2one("fraternity.body", string="To", readonly=True, copy=False, ondelete="restrict")
    destination_company_id = fields.Many2one(
        related="destination_id.company_id", string="Company of the Destination", store=True, index=True
    )
    # What the destination needs to decide. It cannot open the member yet.
    member_name = fields.Char(related="member_id.name")
    member_number = fields.Char(related="membership_id.number")
    degree_history = fields.Char(related="member_id.degree_history")
    date_effective = fields.Date(readonly=True, copy=False)
    reason = fields.Text(string="Message for the Destination")
    answer = fields.Text()
    state = fields.Selection(
        [
            ("draft", "Draft"),
            ("requested", "Requested"),
            ("accepted", "Accepted"),
            ("refused", "Refused"),
            ("cancelled", "Cancelled"),
        ],
        default="draft",
        required=True,
        readonly=True,
        copy=False,
    )
    _protected_fields = {"state", "destination_id", "date_effective"}

    is_destination = fields.Boolean(compute="_compute_side")
    is_origin = fields.Boolean(compute="_compute_side")

    @api.depends_context("allowed_company_ids")
    @api.depends("company_id", "destination_company_id")
    def _compute_side(self):
        for transfer in self:
            transfer.is_origin = not transfer.company_id or transfer.company_id in self.env.companies
            transfer.is_destination = transfer.destination_company_id in self.env.companies

    @api.depends("member_name", "destination_id")
    def _compute_display_name(self):
        for transfer in self:
            transfer.display_name = _("Transfer of %s", transfer.member_name or "")

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su and any(self._protected_fields & vals.keys() for vals in vals_list):
            raise AccessError(_("A transfer advances with its buttons."))
        return super().create(self._with_protected_defaults(vals_list, self._protected_fields))

    def write(self, vals):
        if not self.env.su:
            if self._protected_fields & vals.keys():
                raise AccessError(_("A transfer advances with its buttons."))
            for transfer in self:
                # Once requested nobody changes who is transferred, nor where to.
                editable = set(vals) if transfer.state == "draft" else {"reason"} if transfer.is_origin else {"answer"}
                if vals.keys() - editable or transfer.state not in ("draft", "requested"):
                    raise UserError(_("The transfer can no longer be edited."))
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_requested(self):
        if not self.env.su and self.filtered(lambda t: t.state != "draft"):
            raise UserError(_("Only a draft transfer can be deleted."))

    def action_request(self):
        self.check_access("write")
        for transfer in self:
            if transfer.state != "draft" or not transfer.is_origin:
                raise UserError(_("Only the body of origin can request a draft transfer."))
            membership = transfer.membership_id.sudo()
            if membership.state not in ("active", "leave") or not membership.standing_id.can_attend:
                raise ValidationError(_("Only an active member can be transferred."))
            root = transfer.body_id._get_root()
            bodies = self.env["fraternity.body"].sudo().search(
                [("id", "child_of", root.id), ("number", "=", transfer.destination_number.strip()), ("state", "=", "active"), ("level", "=", "local")]
            )
            if len(bodies) != 1 or bodies == transfer.body_id.sudo():
                raise ValidationError(_("There is no other active body with that number."))
            transfer.sudo().write({"destination_id": bodies.id, "state": "requested"})
            transfer._notify_destination()

    def _notify_destination(self):
        # As the superuser, so that the task does not name who created it.
        for transfer in self.with_user(SUPERUSER_ID):
            for user in transfer.destination_id._get_officer_users("secretary"):
                transfer.destination_id.activity_schedule(
                    "mail.mail_activity_data_todo", summary=_("A transfer waits for an answer."), user_id=user.id
                )

    def _check_destination(self):
        self.check_access("write")
        if self.filtered(lambda t: t.state != "requested" or not t.is_destination):
            raise UserError(_("Only the body of destination answers a requested transfer."))

    def action_accept(self):
        self._check_destination()
        types = self.env["fraternity.movement.type"]
        # Without following them, the secretary would receive the messages that
        # the other body writes later on its movement.
        for transfer in self.sudo().with_context(mail_create_nosubscribe=True):
            today = fields.Date.context_today(transfer)
            origin = transfer.membership_id
            departure = transfer.env["fraternity.movement"].create(
                {
                    "membership_id": origin.id,
                    "type_id": types._find("transfer_out", transfer.order_id).id,
                    "date_effective": today,
                    "reason": _("Transfer accepted by the destination."),
                }
            )
            if departure._get_problems():
                # The reasons, a debt for example, are of the body of origin.
                raise ValidationError(_("The body of origin has a pending step: ask its secretary."))
            departure._record()
            membership = origin.with_context(active_test=False).search([("member_id", "=", origin.member_id.id), ("body_id", "=", transfer.destination_id.id)])
            if not membership:
                membership = origin.create(
                    {"member_id": origin.member_id.id, "body_id": transfer.destination_id.id, "kind": origin.kind}
                )
            else:
                membership.write({"kind": origin.kind, "active": True})
            arrival = transfer.env["fraternity.movement"].create(
                {
                    "membership_id": membership.id,
                    "type_id": types._find("transfer_in", transfer.order_id).id,
                    "date_effective": today,
                    "reason": transfer.reason,
                }
            )
            arrival._check_and_record()
            transfer.write({"state": "accepted", "date_effective": today})

    def action_refuse(self):
        """The destination stops seeing the person, so it goes back to the list."""
        self._check_destination()
        self.sudo().state = "refused"
        return self.env["ir.actions.act_window"]._for_xml_id("fraternity.fraternity_transfer_action")

    def action_cancel(self):
        self.check_access("write")
        if self.filtered(lambda t: t.state not in ("draft", "requested") or not t.is_origin):
            raise UserError(_("Only the body of origin can cancel a transfer that has no answer."))
        self.sudo().state = "cancelled"

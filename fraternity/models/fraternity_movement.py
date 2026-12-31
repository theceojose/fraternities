from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

# States of the membership from which each kind of movement may start.
ALIVE = {"active", "leave", "suspended"}
ALLOWED_FROM = {
    "admission": {"pending"},
    "affiliation": {"pending", "ended"},
    "transfer_in": {"pending", "ended"},
    "initial": {"pending"},
    "transfer_out": ALIVE,
    "resignation": ALIVE,
    "leave": {"active", "leave"},
    "return": {"leave", "suspended"},
    "suspension": {"active", "leave"},
    "exclusion": ALIVE,
    "expulsion": ALIVE | {"ended"},
    "reinstatement": {"ended", "suspended"},
    "death": ALIVE | {"pending", "ended"},
}


class FraternityMovement(models.Model):
    """Registered fact that changes a membership. Never edited, never deleted."""

    _name = "fraternity.movement"
    _description = "Movement"
    _inherit = ["mail.thread", "mail.activity.mixin", "fraternity.uuid.mixin"]
    _order = "date_effective desc, id desc"

    membership_id = fields.Many2one("fraternity.membership", required=True, ondelete="restrict", index=True)
    member_id = fields.Many2one(related="membership_id.member_id", store=True, index=True)
    body_id = fields.Many2one(related="membership_id.body_id", store=True, index=True)
    order_id = fields.Many2one(related="membership_id.order_id", store=True)
    company_id = fields.Many2one(related="membership_id.company_id", store=True, index=True)
    blocked = fields.Boolean(related="membership_id.blocked", store=True)
    type_id = fields.Many2one(
        "fraternity.movement.type",
        required=True,
        ondelete="restrict",
        tracking=True,
        domain="[('id', 'in', available_type_ids)]",
    )
    available_type_ids = fields.Many2many("fraternity.movement.type", compute="_compute_available_type_ids")
    kind = fields.Selection(related="type_id.kind", store=True)
    date_effective = fields.Date(required=True, default=fields.Date.context_today, tracking=True)
    date_recorded = fields.Datetime(string="Recorded On", readonly=True, copy=False)
    date_end = fields.Date(string="Until", help="Last day of a leave or of a temporary suspension.")
    reason = fields.Text()
    state = fields.Selection(
        [
            ("draft", "Draft"),
            ("waiting", "Waiting for authorization"),
            ("done", "Recorded"),
            ("refused", "Refused"),
            ("cancelled", "Cancelled"),
        ],
        required=True,
        default="draft",
        readonly=True,
        copy=False,
        tracking=True,
        index=True,
    )
    initial_load = fields.Boolean(readonly=True, copy=False, help="Loaded from an earlier register, without checks.")
    applied = fields.Boolean(readonly=True, copy=False, help="False while the effective date is in the future.")
    authorization = fields.Selection(related="type_id.authorization")
    authority = fields.Char(related="type_id.authority")
    authorization_ref = fields.Char(string="Authorization Received", help="Number or reference of the letter.", copy=False)
    authorization_date = fields.Date(copy=False)
    authorization_file = fields.Binary(attachment=True, copy=False)
    authorization_filename = fields.Char(copy=False)
    reverses_id = fields.Many2one("fraternity.movement", string="Cancels", readonly=True, copy=False, ondelete="restrict")
    reversed_by_id = fields.Many2one("fraternity.movement", string="Cancelled By", readonly=True, copy=False)

    _reverses_uniq = models.Constraint("UNIQUE(reverses_id)", "This movement is already cancelled.")

    @api.depends("order_id")
    def _compute_available_type_ids(self):
        for order, movements in self.grouped("order_id").items():
            types = self.env["fraternity.movement.type"]._available_for(order)
            movements.available_type_ids = types.filtered(lambda t: t.kind not in ("cancellation", "initial"))

    @api.depends("type_id.name", "membership_id.display_name")
    def _compute_display_name(self):
        for movement in self:
            movement.display_name = " · ".join(
                part for part in (movement.type_id.name, movement.membership_id.display_name) if part
            )

    _protected_fields = {"state", "applied", "initial_load", "date_recorded", "reverses_id", "reversed_by_id"}
    _frozen_fields = {"membership_id", "type_id", "date_effective", "date_end", "reason"}
    # Typed in while the movement waits, and part of the record afterwards.
    _authorization_fields = {"authorization_ref", "authorization_date", "authorization_file", "authorization_filename"}

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su and any(self._protected_fields & vals.keys() for vals in vals_list):
            raise AccessError(_("A movement is recorded with its button."))
        return super().create(self._with_protected_defaults(vals_list, self._protected_fields))

    def write(self, vals):
        if not self.env.su:
            if self._protected_fields & vals.keys():
                raise AccessError(_("A movement is recorded with its button."))
            if self._frozen_fields & vals.keys() and self.filtered(lambda m: m.state != "draft"):
                raise UserError(_("A recorded movement is not edited: cancel it and record the right one."))
            if self._authorization_fields & vals.keys() and self.filtered(lambda m: m.state not in ("draft", "waiting")):
                raise UserError(_("A recorded movement is not edited: cancel it and record the right one."))
        return super().write(vals)

    @api.constrains("type_id", "membership_id")
    def _check_type_order(self):
        for movement in self:
            if movement.type_id.order_id and movement.type_id.order_id != movement.order_id:
                raise ValidationError(_("The type of the movement belongs to another order."))

    @api.ondelete(at_uninstall=False)
    def _unlink_except_recorded(self):
        if not self.env.context.get("fraternity_purge") or not self.env.su:
            if self.filtered(lambda m: m.state not in ("draft", "refused")):
                raise UserError(_("A recorded movement is not deleted: cancel it with another movement."))

    def _purge(self):
        self.reversed_by_id.with_context(fraternity_purge=True).sudo().unlink()
        self.exists().sudo().with_context(fraternity_purge=True).unlink()

    # Recording -------------------------------------------------------------

    def _get_problems(self):
        """Reasons why the movement cannot be recorded, in plain words."""
        self.ensure_one()
        problems = []
        kind = self.type_id.kind
        if self.type_id not in self.type_id.sudo()._available_for(self.order_id):
            problems.append(_("The order uses other movement types in place of “%s”.", self.type_id.name))
        allowed = ALLOWED_FROM.get(kind)
        state = self.membership_id._fold(self.date_effective)["state"]
        if allowed and state not in allowed:
            labels = dict(self.membership_id._fields["state"]._description_selection(self.env))
            problems.append(
                _("“%(type)s” is not possible: on that date the membership is “%(state)s”.", type=self.type_id.name, state=labels[state])
            )
        elif not self._is_allowed_by_order():
            # Neither why nor since when: another body may have recorded it.
            problems.append(_("The standing of the member in the order does not allow it: ask the superior body."))
        if self.type_id.reason_required and not self.reason:
            problems.append(_("Write the reason."))
        months = self.type_id.max_months
        if months:
            limit = self.date_effective + relativedelta(months=months)
            if not self.date_end:
                problems.append(_("Write until when it lasts: %s at the latest.", fields.Date.to_string(limit)))
            elif self.date_end > limit:
                problems.append(_("It may last until %s at the latest.", fields.Date.to_string(limit)))
        if self.date_end and self.date_end < self.date_effective:
            problems.append(_("The last day is before the first one."))
        if kind == "leave" and state == "leave" and self._count_renewals() >= self.type_id.max_renewals:
            problems.append(_("No more extensions are allowed."))
        if self.type_id.authorization == "registration" and not self.membership_id._has_number():
            problems.append(_("The member number is missing: it must be received before the ceremony."))
        return problems

    def _is_allowed_by_order(self):
        """Whoever is suspended or expelled in the order does not join a body.

        Only the body that recorded it ends that situation, or a reinstatement
        that the superior body has authorized.
        """
        self.ensure_one()
        joins = self.type_id.kind in ("admission", "affiliation", "transfer_in", "reinstatement")
        standing = self.membership_id.sudo().standing_id
        if not joins or not standing:
            return True
        if standing._fold(self.date_effective)["state"] == "deceased":
            return False
        if self._reinstates_in_order():
            return True
        others = standing._fold(self.date_effective, ignoring=self.membership_id)
        return others["state"] in ("active", "leave")

    def _reinstates_in_order(self):
        """An authorized reinstatement ends what any body had recorded."""
        self.ensure_one()
        kind = self.type_id
        return kind.kind == "reinstatement" and kind.standing_state == "active" and kind.authorization == "authorization"

    def _get_public_standing(self):
        """What the other bodies see of the member."""
        standing = self.membership_id.sudo().standing_id
        return (standing.public_state, standing.can_attend)

    def _count_renewals(self):
        """Extensions already given to the leave in force."""
        previous = self.membership_id.sudo().movement_ids.filtered(
            lambda m: m.state == "done" and m.date_effective <= self.date_effective and m.type_id.membership_state
        )
        count = 0
        for movement in previous.sorted(lambda m: (m.date_effective, m.id), reverse=True):
            if movement.kind != "leave":
                break
            count += 1
        return max(count - 1, 0)

    def _is_authorized(self):
        """Hook: with a Grand Lodge in the system, its answer counts."""
        self.ensure_one()
        if self.type_id.authorization != "authorization":
            return True
        return bool(self.authorization_ref and self.authorization_date)

    def action_confirm(self):
        for movement in self:
            movement.check_access("write")
            if movement.state not in ("draft", "waiting"):
                raise UserError(_("Only a draft or waiting movement can be recorded."))
            if movement.kind == "initial" and not self.env.su:
                raise UserError(_("Somebody who was already a member is added with its own form."))
            problems = movement._get_problems()
            if problems:
                raise ValidationError("\n".join(problems))
            if not movement._is_authorized():
                movement.sudo().state = "waiting"
                movement._after_waiting()
                continue
            movement._record()

    def _check_and_record(self):
        """Record a movement that the system makes, with the same checks."""
        for movement in self:
            problems = movement._get_problems()
            if problems:
                raise ValidationError("\n".join(problems))
        self._record()

    def _after_waiting(self):
        """Hook: ask the Grand Lodge."""

    def _record(self):
        for movement in self.sudo():
            movement.write({"state": "done", "date_recorded": fields.Datetime.now()})
            movement.membership_id._raise_if_later_ones_break()
            if movement.date_effective <= fields.Date.context_today(movement):
                movement._apply()

    def _apply(self):
        for movement in self.sudo():
            movement.applied = True
            before = movement._get_public_standing()
            movement.membership_id._refresh()
            if movement._get_public_standing() != before:
                movement._warn_other_bodies()

    def _warn_other_bodies(self):
        """The other bodies learn that something changed, not what or why."""
        memberships = self.member_id.sudo().membership_ids.filtered(
            lambda m: m != self.membership_id and m.order_id == self.order_id and m.state in ALIVE
        )
        memberships._after_refresh()
        memberships._notify_officers("secretary", _("The standing of this member in the order has changed: review the membership."))

    def action_refuse(self):
        self.check_access("write")
        if self.filtered(lambda m: m.state != "waiting"):
            raise UserError(_("Only a movement that waits for an answer can be refused."))
        self.sudo().state = "refused"

    def action_back_to_draft(self):
        self.check_access("write")
        if self.filtered(lambda m: m.state != "waiting"):
            raise UserError(_("Only a movement that waits for an answer goes back to draft."))
        self.sudo().state = "draft"

    def action_cancel(self):
        """Cancel a recorded movement with another one that points to it."""
        self.check_access("write")
        cancel_type = self.env.ref("fraternity.movement_type_cancellation")
        for movement in self:
            if movement.state != "done" or movement.type_id == cancel_type:
                raise UserError(_("Only a recorded movement can be cancelled."))
            reversal = self.sudo().create(
                {
                    "membership_id": movement.membership_id.id,
                    "type_id": cancel_type.id,
                    "date_effective": fields.Date.context_today(self),
                    "date_recorded": fields.Datetime.now(),
                    "reason": _("Cancels: %s", movement.type_id.name),
                    "state": "done",
                    "applied": True,
                    "reverses_id": movement.id,
                }
            )
            before = movement._get_public_standing()
            movement.sudo().write({"state": "cancelled", "reversed_by_id": reversal.id})
            movement.membership_id._raise_if_later_ones_break()
            movement.membership_id._refresh()
            if movement._get_public_standing() != before:
                movement._warn_other_bodies()
        return True

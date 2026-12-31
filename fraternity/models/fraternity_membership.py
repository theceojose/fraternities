import logging

from odoo import SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

from .fraternity_movement import ALLOWED_FROM

_logger = logging.getLogger(__name__)


class FraternityMembership(models.Model):
    """A member in a body. Central record of the database.

    Its state is the result of replaying the recorded movements, so a mistake
    is corrected by cancelling a movement and never by typing another state.
    """

    _name = "fraternity.membership"
    _description = "Membership"
    _inherit = ["mail.thread", "mail.activity.mixin", "fraternity.uuid.mixin", "fraternity.block.mixin"]
    _order = "body_id, member_name, id"
    _rec_names_search = ["member_name", "number"]

    member_id = fields.Many2one("fraternity.member", required=True, ondelete="restrict", index=True)
    member_name = fields.Char(related="member_id.name", store=True, string="Member Name")
    body_id = fields.Many2one("fraternity.body", required=True, ondelete="restrict", index=True, tracking=True)
    order_id = fields.Many2one(related="body_id.order_id", store=True, precompute=True, index=True)
    company_id = fields.Many2one(related="body_id.company_id", store=True, index=True)
    active = fields.Boolean(default=True)
    kind = fields.Selection(
        [("principal", "Principal"), ("secondary", "Secondary"), ("honorary", "Honorary"), ("direct", "Direct")],
        required=True,
        default="principal",
        tracking=True,
        help="Direct: member of the superior body without a local one.",
    )
    number = fields.Char(
        string="Member Number",
        compute="_compute_number",
        store=True,
        compute_sudo=True,
        help="Of the jurisdiction or of the body, as the type of body says.",
    )
    body_number = fields.Char(string="Number in the Body", copy=False, readonly=True)
    state = fields.Selection(
        [
            ("pending", "Pending"),
            ("active", "Active"),
            ("leave", "On leave"),
            ("suspended", "Suspended"),
            ("ended", "Ended"),
        ],
        required=True,
        default="pending",
        readonly=True,
        copy=False,
        tracking=True,
        index=True,
    )
    state_since = fields.Date(readonly=True, copy=False)
    state_until = fields.Date(readonly=True, copy=False, help="Last day of a leave or of a temporary suspension.")
    date_start = fields.Date(string="Member Since", readonly=True, copy=False)
    date_end = fields.Date(string="Left On", readonly=True, copy=False)
    bears_dues = fields.Boolean(readonly=True, copy=False)
    keeps_portal = fields.Boolean(readonly=True, copy=False)
    can_attend = fields.Boolean(compute="_compute_can_attend", store=True, compute_sudo=True)
    standing_id = fields.Many2one("fraternity.standing", compute="_compute_standing_id", store=True, compute_sudo=True)
    # Of whoever has left, the body keeps what he was then, not what he is now.
    public_state = fields.Selection(
        [("active", "In good standing"), ("restricted", "May not attend"), ("deceased", "Deceased")],
        string="Standing in the Order",
        compute="_compute_public_state",
        compute_sudo=True,
    )
    degree_id = fields.Many2one(
        "fraternity.degree", string="Degree", compute="_compute_degree_id", store=True, compute_sudo=True
    )
    degree_history = fields.Char(string="Degrees Received", compute="_compute_degree_history", compute_sudo=True)
    movement_ids = fields.One2many("fraternity.movement", "membership_id", string="Movements")
    email = fields.Char(related="member_id.email")
    phone = fields.Char(related="member_id.phone")
    image_128 = fields.Image(related="member_id.image_128")
    import_ref = fields.Char(string="Identifier in the List", copy=False, readonly=True, index=True)
    note = fields.Html(string="Notes of the Body", groups="fraternity.group_officer,fraternity.group_supervisor")
    properties = fields.Properties(definition="order_id.membership_properties_definition", copy=False)

    _member_body_uniq = models.Constraint(
        "UNIQUE(member_id, body_id)", "This member already has a membership in the body: record a movement in it."
    )

    @api.depends("member_name", "body_id.display_name")
    def _compute_display_name(self):
        for membership in self:
            membership.display_name = " · ".join(
                part for part in (membership.member_name, membership.body_id.sudo().display_name) if part
            )

    @api.depends("member_id.standing_ids", "order_id")
    def _compute_standing_id(self):
        for membership in self:
            membership.standing_id = membership.member_id.standing_ids.filtered(
                lambda s, order=membership.order_id: s.order_id == order
            )[:1]

    @api.depends("standing_id.number", "body_number", "body_id.type_id.number_policy")
    def _compute_number(self):
        for membership in self:
            by_body = membership.body_id.type_id.number_policy == "body"
            membership.number = membership.body_number if by_body else membership.standing_id.number

    @api.depends("state", "standing_id.can_attend")
    def _compute_can_attend(self):
        for membership in self:
            membership.can_attend = membership.state == "active" and membership.standing_id.can_attend

    def _has_left_for_another(self):
        """He left this body and lives in another one, which is not told here."""
        self.ensure_one()
        return self.state == "ended" and any(
            membership.state != "ended" for membership in self.with_context(active_test=False).member_id.membership_ids
        )

    @api.depends("state", "standing_id.public_state", "member_id.membership_ids.state")
    def _compute_public_state(self):
        for membership in self:
            membership.public_state = False if membership._has_left_for_another() else membership.standing_id.public_state

    @api.depends("standing_id.degree_id", "state", "date_end", "member_id.membership_ids.state", "member_id.award_ids.date")
    def _compute_degree_id(self):
        for membership in self:
            degree = membership.standing_id.degree_id
            if membership._has_left_for_another():
                degree = membership._get_awards_until_end().degree_id.filtered("track_id.is_main").sorted("sequence")[-1:]
            membership.degree_id = degree

    @api.depends("member_id.degree_history", "state", "date_end", "member_id.membership_ids.state")
    def _compute_degree_history(self):
        for membership in self:
            if membership._has_left_for_another():
                membership.degree_history = membership.member_id._format_awards(membership._get_awards_until_end())
            else:
                membership.degree_history = membership.member_id.degree_history

    def _get_awards_until_end(self):
        """Degrees that the body knew when the member left."""
        self.ensure_one()
        return self.member_id.award_ids.filtered(
            lambda a: a.state == "done" and a.order_id == self.order_id and a.date <= self.date_end
        )

    @api.constrains("kind", "state", "member_id", "order_id")
    def _check_single_principal(self):
        for membership in self.filtered(lambda m: m.kind == "principal" and m.state in ("active", "leave", "suspended")):
            others = self.sudo().with_context(active_test=False).search_count(
                [
                    ("member_id", "=", membership.member_id.id),
                    ("order_id", "=", membership.order_id.id),
                    ("kind", "=", "principal"),
                    ("state", "in", ("active", "leave", "suspended")),
                    ("id", "!=", membership.id),
                ],
                limit=1,
            )
            if others:
                raise ValidationError(_("This member already has a principal membership in the order."))

    _state_fields = {
        "state",
        "state_since",
        "state_until",
        "date_start",
        "date_end",
        "bears_dues",
        "keeps_portal",
        "body_number",
    }

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            self._check_protected_fields(vals, self._state_fields)
        memberships = super().create(self._with_protected_defaults(vals_list, self._state_fields))
        for membership in memberships:
            membership.member_id._get_standing(membership.order_id, create=True)
        return memberships

    def write(self, vals):
        self._check_protected_fields(vals, self._state_fields | {"member_id", "body_id"})
        return super().write(vals)

    def _raise_if_later_ones_break(self):
        """What is recorded in the past must leave sense in what came after.

        For example, with a resignation before a leave, or without the
        admission, the later movement would bring the member back to life.
        """
        for membership in self.sudo():
            state = "pending"
            movements = membership.movement_ids.filtered(lambda m: m.state == "done" and m.type_id.membership_state)
            for movement in movements.sorted(lambda m: (m.date_effective, m.id)):
                allowed = ALLOWED_FROM.get(movement.type_id.kind)
                if allowed and state not in allowed:
                    raise ValidationError(
                        _(
                            "The movement “%(type)s” of %(date)s would no longer be possible: cancel it first.",
                            type=movement.type_id.name,
                            date=fields.Date.to_string(movement.date_effective),
                        )
                    )
                state = movement.type_id.membership_state

    @api.ondelete(at_uninstall=False)
    def _unlink_except_with_history(self):
        if self.filtered(lambda m: m.state != "pending" and not m.blocked):
            raise UserError(_("A membership with history is not deleted: record its end, and block its data if it applies."))

    def _fold(self, date=None):
        """State that the movements of the body give on ``date``.

        :return: dict with state, since, until, start, end, bears_dues and
            keeps_portal. The dues use it to look at past months.
        """
        self.ensure_one()
        date = date or fields.Date.context_today(self)
        result = {
            "state": "pending",
            "since": False,
            "until": False,
            "start": False,
            "end": False,
            "bears_dues": False,
            "keeps_portal": False,
        }
        movements = self.sudo().movement_ids.filtered(lambda m: m.state == "done" and m.date_effective <= date)
        for movement in movements.sorted(lambda m: (m.date_effective, m.id)):
            state = movement.type_id.membership_state
            if not state:
                continue
            if result["state"] in ("pending", "ended") and state != "ended":
                result["start"] = result["start"] or movement.date_effective
            result.update(
                state=state,
                since=movement.date_effective,
                until=movement.date_end,
                end=movement.date_effective if state == "ended" else False,
                bears_dues=state != "ended" and movement.type_id.bears_dues,
                keeps_portal=state != "ended" and movement.type_id.keeps_portal,
            )
        return result

    def _bears_dues_on(self, date):
        """Whether the member is charged on ``date``, here and in the order."""
        self.ensure_one()
        fold = self._fold(date)
        return bool(fold["bears_dues"] and self.sudo().standing_id._fold(date)["bears_dues"])

    def _refresh(self):
        """Store the state that the movements give today."""
        for membership in self.sudo():
            fold = membership._fold()
            membership.write(
                {
                    "state": fold["state"],
                    "state_since": fold["since"],
                    "state_until": fold["until"],
                    "date_start": fold["start"],
                    "date_end": fold["end"],
                    "bears_dues": fold["bears_dues"],
                    "keeps_portal": fold["keeps_portal"],
                }
            )
        for membership in self.sudo().filtered(lambda m: m.state == "ended"):
            # Nobody holds an office in a body to which he does not belong.
            membership._end_offices()
        for member in self.sudo().member_id:
            for order in self.sudo().filtered(lambda m, member=member: m.member_id == member).order_id:
                member._get_standing(order, create=True)._refresh()
        self._after_refresh()

    def _end_offices(self):
        terms = self.env["fraternity.office.term"].sudo().search([("membership_id", "in", self.ids), ("state", "=", "active")])
        for term in terms:
            term._end(term.membership_id.date_end)
        terms._sync_accesses()

    def _after_refresh(self):
        """Hook: the portal closes the access of whoever has left."""

    def _set_number(self, number):
        """Give the member number that the type of body asks for."""
        self.ensure_one()
        membership = self.sudo()
        if membership.body_id.type_id.number_policy == "body":
            siblings = [("body_id", "=", membership.body_id.id), ("body_number", "=", number), ("id", "!=", membership.id)]
            if self.sudo().with_context(active_test=False).search_count(siblings, limit=1):
                raise ValidationError(_("The member number %s is already in use.", number))
            membership.body_number = number
        else:
            standing = membership.member_id._get_standing(membership.order_id, create=True)
            if standing.number and standing.number != number:
                raise ValidationError(_("The member already has another number in the order."))
            standing._check_number_free(number, membership.body_id._get_root())
            standing.number = number

    def _has_number(self):
        self.ensure_one()
        return bool(self.sudo().number)

    def _set_received_number(self, number):
        """Number of somebody who was loaded without it."""
        self.ensure_one()
        self.check_access("write")
        if self._has_number():
            raise UserError(_("The member already has a number."))
        self._set_number(number.strip())

    def action_open_number_wizard(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Member Number Received"),
            "res_model": "fraternity.number.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {"default_membership_id": self.id},
        }

    def action_new_movement(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("New Movement"),
            "res_model": "fraternity.movement",
            "view_mode": "form",
            "target": "new",
            "context": {"default_membership_id": self.id},
        }

    def action_award_degree(self):
        return {
            "type": "ir.actions.act_window",
            "name": _("Record Degree"),
            "res_model": "fraternity.award.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {"default_membership_ids": self.ids},
        }

    def _notify_officers(self, role, summary, note=False, deadline=None):
        """Leave a task to whoever holds a role in the body, once."""
        # As the superuser: the activity says who created it, and that would be
        # the secretary of the body that recorded the movement.
        for membership in self.with_user(SUPERUSER_ID):
            for user in membership.body_id._get_officer_users(role):
                pending = membership.activity_ids.filtered(
                    lambda a, user=user: a.user_id == user and a.summary == summary
                )
                if not pending:
                    membership.with_context(mail_activity_quick_update=True).activity_schedule(
                        "mail.mail_activity_data_todo", deadline, summary=summary, note=note, user_id=user.id
                    )

    @api.model
    def _cron_daily(self):
        """Movements dated today, and leaves and terms that are over."""
        today = fields.Date.context_today(self)
        memberships = self.sudo()
        due = self.env["fraternity.movement"].sudo().search(
            [("state", "=", "done"), ("applied", "=", False), ("date_effective", "<=", today)]
        )
        for movement in due:
            try:
                with self.env.cr.savepoint():
                    movement._apply()
            except Exception:  # noqa: BLE001 - what fails in one body must not stop the others
                _logger.exception("The movement %s could not be applied on its date", movement.id)
        overdue = memberships.search([("state", "in", ("leave", "suspended")), ("state_until", "<", today)])
        overdue._notify_officers("secretary", _("The leave or suspension is over: record the return or its extension."))
        self.env["fraternity.office.term"].sudo()._warn_overdue()
        self.env["fraternity.candidate"].sudo()._purge_rejected()

    def _raise_if_not_mine(self):
        if self.filtered(lambda m: m.company_id not in self.env.companies):
            raise AccessError(_("The membership belongs to another body."))

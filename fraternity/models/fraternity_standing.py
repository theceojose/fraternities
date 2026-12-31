from odoo import SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessError, ValidationError


# From the lightest to the most serious.
SEVERITY = ["leave", "dormant", "suspended", "expelled", "deceased"]


class FraternityStanding(models.Model):
    """Situation of a member in the whole order, above that of each body.

    The other bodies of the member learn that he may not attend, never why:
    the exact state is only for the Grand Lodge and for the body that recorded
    the movement, which reads it in the movement itself.
    """

    _name = "fraternity.standing"
    _description = "Standing in the Order"
    _order = "member_id, order_id"

    member_id = fields.Many2one("fraternity.member", required=True, ondelete="cascade", index=True)
    order_id = fields.Many2one("fraternity.order", required=True, ondelete="restrict", index=True)
    company_ids = fields.Many2many(related="member_id.company_ids", groups="base.group_system")
    blocked = fields.Boolean(related="member_id.blocked", store=True)
    number = fields.Char(string="Member Number", index=True, readonly=True)
    state = fields.Selection(
        [
            ("active", "Active"),
            ("leave", "On leave"),
            ("suspended", "Suspended"),
            ("unattached", "Without a body"),
            ("dormant", "Dormant"),
            ("expelled", "Expelled"),
            ("deceased", "Deceased"),
        ],
        required=True,
        default="unattached",
        readonly=True,
        groups="fraternity.group_supervisor,base.group_system",
    )
    state_until = fields.Date(readonly=True, groups="fraternity.group_supervisor,base.group_system")
    public_state = fields.Selection(
        [("active", "In good standing"), ("restricted", "May not attend"), ("deceased", "Deceased")],
        string="Standing",
        compute="_compute_public_state",
        store=True,
        compute_sudo=True,
    )
    can_attend = fields.Boolean(compute="_compute_public_state", store=True, compute_sudo=True)
    degree_id = fields.Many2one("fraternity.degree", string="Degree", compute="_compute_degree_id", store=True, compute_sudo=True)

    _member_order_uniq = models.Constraint("UNIQUE(member_id, order_id)", "There is one standing per member and order.")

    @api.depends("state")
    def _compute_public_state(self):
        for standing in self:
            standing.can_attend = standing.state in ("active", "unattached")
            standing.public_state = (
                "deceased" if standing.state == "deceased" else "active" if standing.can_attend else "restricted"
            )

    @api.depends("member_id.award_ids.state", "member_id.award_ids.degree_id")
    def _compute_degree_id(self):
        for standing in self:
            degrees = standing.member_id.award_ids.filtered(
                lambda a, order=standing.order_id: a.state == "done" and a.order_id == order
            ).degree_id
            standing.degree_id = degrees.filtered(lambda d: d.track_id.is_main).sorted("sequence")[-1:]

    @api.depends("order_id", "number")
    def _compute_display_name(self):
        for standing in self:
            standing.display_name = " · ".join(part for part in (standing.order_id.name, standing.number) if part)

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su:
            raise AccessError(_("The standing of a member only changes through a recorded movement."))
        return super().create(vals_list)

    def write(self, vals):
        if not self.env.su:
            raise AccessError(_("The standing of a member only changes through a recorded movement."))
        return super().write(vals)

    def _check_number_free(self, number, root):
        """A number is unique in its jurisdiction, blocked members included."""
        self.ensure_one()
        others = self.sudo().search([("order_id", "=", self.order_id.id), ("number", "=", number), ("id", "!=", self.id)])
        memberships = others.member_id.with_context(active_test=False).membership_ids.filtered(
            lambda m: m.order_id == self.order_id
        )
        if any(body._get_root() == root for body in memberships.body_id):
            raise ValidationError(_("The member number %s is already in use.", number))

    def _fold(self, date=None, ignoring=None):
        """State that the movements of the whole order give on ``date``.

        Each body ends only the situation that it recorded itself, and the
        most serious one wins: a lodge does not lift the suspension of another
        by suspending and forgiving the member. An authorized reinstatement
        ends all of them.

        :param ignoring: membership whose movements do not count.
        """
        self.ensure_one()
        date = date or fields.Date.context_today(self)
        movements = (
            self.env["fraternity.movement"]
            .sudo()
            .search(
                [
                    ("member_id", "=", self.member_id.id),
                    ("order_id", "=", self.order_id.id),
                    ("state", "=", "done"),
                    ("type_id.standing_state", "!=", False),
                    ("date_effective", "<=", date),
                ],
                order="date_effective, id",
            )
        )
        in_force = {}
        for movement in movements:
            if ignoring and movement.membership_id == ignoring:
                continue
            movement_type = movement.type_id
            if movement._reinstates_in_order():
                in_force = {}
            in_force.pop(movement.membership_id.id, None)
            if movement_type.standing_state != "active":
                in_force[movement.membership_id.id] = movement
            if movement_type.standing_state == "deceased":
                break  # only cancelling it brings him back
        in_force = sorted(in_force.values(), key=lambda m: SEVERITY.index(m.type_id.standing_state))
        worst = in_force[-1] if in_force else self.env["fraternity.movement"]
        return {
            "state": worst.type_id.standing_state or "active",
            "until": worst.date_end,
            "bears_dues": all(m.type_id.bears_dues for m in in_force),
            "keeps_portal": all(m.type_id.keeps_portal for m in in_force),
        }

    def _refresh(self):
        for standing in self.sudo():
            fold = standing._fold()
            state = fold["state"]
            memberships = standing.member_id.with_context(active_test=False).membership_ids.filtered(
                lambda m, order=standing.order_id: m.order_id == order
            )
            if state == "active" and not memberships.filtered(lambda m: m.state not in ("pending", "ended")):
                state = "unattached"
            if standing.state != state or standing.state_until != fold["until"]:
                standing.write({"state": state, "state_until": fold["until"]})
                # An office waits while its holder may not attend. As the
                # superuser, so that its body does not read who suspended him.
                standing.with_user(SUPERUSER_ID).member_id.term_ids.filtered(
                    lambda t, order=standing.order_id: t.state == "active" and t.order_id == order
                )._sync_accesses()

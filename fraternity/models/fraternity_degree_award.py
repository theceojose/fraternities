from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError


class FraternityDegreeAward(models.Model):
    """A degree received, or proposed. The presiding officer approves it."""

    _name = "fraternity.degree.award"
    _description = "Degree Received"
    _inherit = ["fraternity.uuid.mixin"]
    _order = "date desc, id desc"

    membership_id = fields.Many2one(
        "fraternity.membership", required=True, ondelete="restrict", index=True, help="Body that confers the degree."
    )
    member_id = fields.Many2one(related="membership_id.member_id", store=True, index=True)
    body_id = fields.Many2one(related="membership_id.body_id", store=True, index=True)
    company_id = fields.Many2one(related="membership_id.company_id", store=True, index=True)
    blocked = fields.Boolean(related="membership_id.blocked", store=True)
    degree_id = fields.Many2one("fraternity.degree", required=True, ondelete="restrict", index=True)
    order_id = fields.Many2one(related="degree_id.order_id", store=True)
    date = fields.Date(required=True, default=fields.Date.context_today)
    minutes_ref = fields.Char(string="Minutes", help="Number of the minutes that record it.")
    state = fields.Selection(
        [("draft", "Proposed"), ("approved", "Approved"), ("done", "Received"), ("cancelled", "Cancelled")],
        required=True,
        default="draft",
        readonly=True,
        copy=False,
        index=True,
    )
    approved_by_id = fields.Many2one("res.users", readonly=True, copy=False)
    initial_load = fields.Boolean(readonly=True, help="Loaded from an earlier register: the requirements were not checked.")
    dispensation = fields.Boolean(help="Some requirement is not met and the authority has dispensed with it.")
    dispensation_reason = fields.Text()
    dispensation_ref = fields.Char(string="Dispensation Received", help="Reference of the letter that grants it.")
    unmet_requirements = fields.Text(compute="_compute_unmet_requirements")

    _protected_fields = {"state", "approved_by_id", "initial_load"}
    _frozen_fields = {"membership_id", "degree_id", "date", "dispensation", "dispensation_reason", "dispensation_ref"}

    @api.depends("degree_id.name", "membership_id.member_name")
    def _compute_display_name(self):
        for award in self:
            award.display_name = " · ".join(part for part in (award.membership_id.member_name, award.degree_id.name) if part)

    @api.depends("membership_id", "degree_id", "date")
    def _compute_unmet_requirements(self):
        for award in self:
            unmet = award.state in ("draft", "approved") and award.degree_id and award.membership_id
            award.unmet_requirements = "\n".join(award._get_unmet_requirements()) if unmet else False

    @api.constrains("degree_id", "membership_id")
    def _check_order(self):
        for award in self:
            if award.degree_id.order_id != award.membership_id.order_id:
                raise ValidationError(_("The degree and the body must belong to the same order."))

    @api.constrains("degree_id", "member_id", "state")
    def _check_once(self):
        for award in self.filtered(lambda a: a.state == "done"):
            domain = [
                ("member_id", "=", award.member_id.id),
                ("degree_id", "=", award.degree_id.id),
                ("state", "=", "done"),
                ("id", "!=", award.id),
            ]
            if self.sudo().search_count(domain, limit=1):
                raise ValidationError(_("The member already has the degree “%s”.", award.degree_id.name))

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su and any(self._protected_fields & vals.keys() for vals in vals_list):
            raise AccessError(_("A degree is approved and recorded with its buttons."))
        return super().create(self._with_protected_defaults(vals_list, self._protected_fields))

    def write(self, vals):
        if not self.env.su:
            if self._protected_fields & vals.keys():
                raise AccessError(_("A degree is approved and recorded with its buttons."))
            if self._frozen_fields & vals.keys() and self.filtered(lambda a: a.state != "draft"):
                raise UserError(_("An approved degree is not edited: cancel it and propose it again."))
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_done(self):
        if not self.env.su and self.filtered(lambda a: a.state not in ("draft", "cancelled")):
            raise UserError(_("A degree that has been approved or received is not deleted: cancel it."))

    # Requirements ----------------------------------------------------------

    def _get_attendance_rate(self, date_from):
        """Hook: percentage of meetings attended, or None if it is unknown."""
        return None

    def _get_unmet_requirements(self):
        """Requirements that can be dispensed with, in plain words."""
        self.ensure_one()
        award, degree = self.sudo(), self.degree_id.sudo()
        unmet = []
        received = award.member_id.award_ids.filtered(lambda a: a.state == "done" and a.date <= award.date and a != award)
        held = received.degree_id._with_lower()
        missing = degree.prerequisite_degree_ids - held
        if missing:
            unmet.append(_("Degree required first: %s.", ", ".join(missing.mapped("name"))))
        rule = degree._get_rule(award.body_id)
        since = self._get_waiting_start(received)
        if rule.min_months and since:
            earliest = since + relativedelta(months=rule.min_months)
            if award.date < earliest:
                unmet.append(
                    _("%(months)s months are required since the previous degree: from %(date)s.", months=rule.min_months, date=fields.Date.to_string(earliest))
                )
        if rule.min_attendance and since:
            rate = award._get_attendance_rate(since)
            if rate is not None and rate < rule.min_attendance:
                unmet.append(_("Attendance is %(rate)d %% and %(min)d %% is required.", rate=rate, min=rule.min_attendance))
        if rule.min_age and award.member_id.birth_date:
            if relativedelta(award.date, award.member_id.birth_date).years < rule.min_age:
                unmet.append(_("The minimum age is %s.", rule.min_age))
        return unmet

    def _get_waiting_start(self, received):
        """Date of the previous degree of the track, or of a required one."""
        degree = self.degree_id.sudo()
        previous = received.filtered(
            lambda a: (a.degree_id.track_id == degree.track_id and a.degree_id.sequence < degree.sequence)
            or a.degree_id in degree.prerequisite_degree_ids
        )
        return max(previous.mapped("date"), default=False)

    def _get_problems(self):
        """Reasons that nobody can dispense with."""
        self.ensure_one()
        problems = []
        membership = self.membership_id.sudo()
        state = membership._fold(self.date)["state"]
        if state != "active" or not membership.standing_id.can_attend:
            problems.append(_("The member is not active on that date."))
        if self.degree_id._get_rule(self.body_id).needs_registration and not membership._has_number():
            problems.append(_("The member number is missing: it must be received before the ceremony."))
        return problems

    def _is_dispensed(self):
        """Hook: with a Grand Lodge in the system, its answer counts."""
        self.ensure_one()
        return bool(self.dispensation and self.dispensation_reason and self.dispensation_ref)

    def _check_can_receive(self):
        for award in self:
            problems = award._get_problems()
            unmet = award._get_unmet_requirements()
            if unmet and not award._is_dispensed():
                authority = award.degree_id._get_rule(award.body_id).dispensation_authority
                problems += unmet
                problems.append(
                    _("To go on, the dispensation of %s is needed: ask for it, and write its reason and its reference if it does not arrive by itself.", authority)
                    if authority
                    else _("To go on, a dispensation is needed, with its reason and its reference.")
                )
            if problems:
                raise ValidationError("\n".join(problems))

    # Steps -----------------------------------------------------------------

    def action_approve(self):
        if not (self.env.su or self.env.user.has_group("fraternity.group_presiding")):
            raise AccessError(_("Only the presiding officer approves a degree."))
        self.check_access("read")
        if self.filtered(lambda a: a.state != "draft"):
            raise UserError(_("Only a proposed degree can be approved."))
        self.sudo().write({"state": "approved", "approved_by_id": self.env.uid})

    def action_done(self):
        self.check_access("write")
        for award in self.sorted(lambda a: (a.date, a.degree_id.sequence)):
            if award.state != "approved":
                raise UserError(_("The presiding officer must approve the degree first."))
            if award.date > fields.Date.context_today(award):
                raise UserError(_("The ceremony has not taken place yet."))
            award._check_can_receive()
            award.sudo().state = "done"
            award._after_done()

    def _after_done(self):
        """Hook: diplomas."""

    def action_cancel(self):
        self.check_access("write")
        for award in self:
            if award.state == "done":
                higher = award.member_id.sudo().award_ids.filtered(
                    lambda a, award=award: a.state == "done" and award.degree_id in a.degree_id.prerequisite_degree_ids
                )
                if higher:
                    raise UserError(_("Cancel first the degrees that require this one."))
        self.sudo().state = "cancelled"

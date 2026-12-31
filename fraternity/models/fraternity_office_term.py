from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError


class FraternityOfficeTerm(models.Model):
    """An office held in a body. It ends when the successor is installed."""

    _name = "fraternity.office.term"
    _description = "Office Held"
    _inherit = ["fraternity.uuid.mixin"]
    _order = "date_start desc, office_sequence, id desc"

    membership_id = fields.Many2one("fraternity.membership", required=True, ondelete="restrict", index=True)
    member_id = fields.Many2one(related="membership_id.member_id", store=True, index=True)
    member_name = fields.Char(related="membership_id.member_name")
    body_id = fields.Many2one(related="membership_id.body_id", store=True, index=True)
    company_id = fields.Many2one(related="membership_id.company_id", store=True, index=True)
    blocked = fields.Boolean(related="membership_id.blocked", store=True)
    order_id = fields.Many2one(related="membership_id.order_id", store=True)
    office_id = fields.Many2one(
        "fraternity.office", required=True, ondelete="restrict", index=True, domain="[('order_id', '=', order_id)]"
    )
    office_sequence = fields.Integer(related="office_id.sequence", store=True)
    date_start = fields.Date(string="Installed On", required=True, default=fields.Date.context_today)
    date_planned_end = fields.Date(string="Planned End")
    date_end = fields.Date(string="Ended On", readonly=True, copy=False)
    state = fields.Selection(
        [("draft", "Elected"), ("active", "In office"), ("ended", "Ended"), ("cancelled", "Cancelled")],
        required=True,
        default="draft",
        readonly=True,
        copy=False,
        index=True,
    )
    initial_load = fields.Boolean(readonly=True)
    overdue = fields.Boolean(compute="_compute_overdue", search="_search_overdue")

    _protected_fields = {"state", "date_end", "initial_load"}

    @api.depends("office_id.name", "membership_id.member_name")
    def _compute_display_name(self):
        for term in self:
            term.display_name = " · ".join(part for part in (term.office_id.name, term.membership_id.member_name) if part)

    @api.depends("state", "date_planned_end")
    def _compute_overdue(self):
        today = fields.Date.context_today(self)
        for term in self:
            term.overdue = term.state == "active" and bool(term.date_planned_end) and term.date_planned_end < today

    def _search_overdue(self, operator, value):
        if operator != "in":
            return NotImplemented
        return [("state", "=", "active"), ("date_planned_end", "<", fields.Date.context_today(self))]

    @api.constrains("office_id", "membership_id")
    def _check_office(self):
        for term in self:
            office = term.office_id
            if office.order_id != term.order_id:
                raise ValidationError(_("The office and the body must belong to the same order."))
            if office.body_type_ids and term.body_id.type_id not in office.body_type_ids:
                raise ValidationError(_("The office “%s” does not exist in this type of body.", office.name))

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su and any(self._protected_fields & vals.keys() for vals in vals_list):
            raise AccessError(_("An officer is installed with the button."))
        return super().create(self._with_protected_defaults(vals_list, self._protected_fields))

    def write(self, vals):
        if not self.env.su:
            if self._protected_fields & vals.keys():
                raise AccessError(_("An officer is installed with the button."))
            if {"membership_id", "office_id", "date_start"} & vals.keys() and self.filtered(lambda t: t.state != "draft"):
                raise UserError(_("An installed officer is not replaced here: install the successor."))
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_history(self):
        if not self.env.su and self.filtered(lambda t: t.state not in ("draft", "cancelled")):
            raise UserError(_("An office held is part of the history and is not deleted."))

    def _get_problems(self):
        self.ensure_one()
        term = self.sudo()
        office = term.office_id
        problems = []
        if not term.membership_id.can_attend:
            problems.append(_("The member is not active."))
        if office.min_degree_id and office.min_degree_id not in term.member_id._get_degrees(term.order_id):
            problems.append(_("The office requires the degree “%s”.", office.min_degree_id.name))
        forbidden = office.incompatible_office_ids | self.env["fraternity.office"].sudo().search(
            [("incompatible_office_ids", "in", office.ids)]
        )
        others = self.sudo().search(
            [("membership_id", "=", term.membership_id.id), ("state", "=", "active"), ("office_id", "in", forbidden.ids)]
        )
        # The office that the member leaves on the same day does not count.
        if others:
            problems.append(_("It is incompatible with the office “%s” that the member holds.", others[:1].office_id.name))
        return problems

    def action_install(self):
        self.check_access("write")
        # First the ones that end, so that a swap of offices is possible.
        for term in self:
            if term.state != "draft":
                raise UserError(_("Only an elected officer can be installed."))
            if term.date_start > fields.Date.context_today(term):
                raise UserError(_("The installation has not taken place yet."))
            if term.office_id.single_holder:
                term._get_predecessors()._end(term.date_start)
        for term in self:
            problems = term._get_problems()
            if problems:
                raise ValidationError("\n".join(problems))
            term.sudo().state = "active"
        self._sync_accesses()

    def _get_predecessors(self):
        self.ensure_one()
        return self.sudo().search(
            [("body_id", "=", self.body_id.id), ("office_id", "=", self.office_id.id), ("state", "=", "active"), ("id", "!=", self.id)]
        )

    def _end(self, date):
        for term in self.sudo():
            term.write({"state": "ended", "date_end": max(date, term.date_start)})

    def action_end(self):
        """End without a successor: the access of the office is closed too."""
        self.check_access("write")
        if self.filtered(lambda t: t.state != "active"):
            raise UserError(_("Only an office that is held can end."))
        self._end(fields.Date.context_today(self))
        self._sync_accesses()

    def action_cancel(self):
        self.check_access("write")
        if self.filtered(lambda t: t.state != "draft"):
            raise UserError(_("Only an elected officer who has not been installed can be cancelled."))
        self.sudo().state = "cancelled"

    def _sync_accesses(self):
        for term in self.sudo():
            accesses = self.env["fraternity.access"].sudo().search(
                [("body_id", "=", term.body_id.id), ("office_id", "=", term.office_id.id)]
            )
            accesses._sync()

    def _warn_overdue(self):
        for term in self.search([("overdue", "=", True)]):
            term.membership_id._notify_officers(
                "secretary", _("The term of an officer is over: install the successor or extend it.")
            )

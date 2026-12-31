from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class FraternityTrack(models.Model):
    _name = "fraternity.track"
    _description = "Degree Track"
    _inherit = "fraternity.reserved.name.mixin"
    _order = "order_id, sequence, name"

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    order_id = fields.Many2one("fraternity.order", required=True, ondelete="cascade", index=True)
    is_main = fields.Boolean(string="Main Track", default=True, help="Its highest degree is shown as the member's degree.")
    degree_ids = fields.One2many("fraternity.degree", "track_id", string="Degrees")


class FraternityDegree(models.Model):
    _name = "fraternity.degree"
    _description = "Degree"
    _inherit = "fraternity.reserved.name.mixin"
    _order = "track_id, sequence, id"

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10, help="A higher number is a higher degree of the same track.")
    active = fields.Boolean(default=True)
    track_id = fields.Many2one("fraternity.track", required=True, ondelete="cascade", index=True)
    order_id = fields.Many2one(related="track_id.order_id", store=True, index=True)
    kind = fields.Selection(
        [("initiatic", "Conferred"), ("study", "Study"), ("honorary", "Honorary")], required=True, default="initiatic"
    )
    prerequisite_degree_ids = fields.Many2many(
        "fraternity.degree", "fraternity_degree_prerequisite_rel", "degree_id", "required_id", string="Required Degrees"
    )
    rule_ids = fields.One2many("fraternity.degree.rule", "degree_id", string="Rules")
    award_ids = fields.One2many("fraternity.degree.award", "degree_id", string="Awards")
    # Written from res.users. Record rules on reserved content end in this
    # relation and not in a field of the user, because Odoo caches the latter.
    user_ids = fields.Many2many(
        "res.users",
        "fraternity_degree_user_rel",
        "degree_id",
        "user_id",
        string="Users Holding It",
        readonly=True,
        copy=False,
        groups="base.group_system",
    )

    @api.constrains("prerequisite_degree_ids")
    def _check_prerequisites(self):
        if self._has_cycle("prerequisite_degree_ids"):
            raise ValidationError(_("A degree cannot require itself."))

    @api.model_create_multi
    def create(self, vals_list):
        degrees = super().create(vals_list)
        degrees._refresh_users()
        return degrees

    def write(self, vals):
        result = super().write(vals)
        if {"track_id", "sequence", "active"} & vals.keys():
            self._refresh_users()
        return result

    def _refresh_users(self):
        """Who holds a degree also holds the lower ones of its track."""
        users = self.env["res.users"].sudo().with_context(active_test=False).search([("fraternity_is_reader", "=", True)])
        self.env.add_to_compute(users._fields["fraternity_degree_ids"], users)

    def _with_lower(self):
        """These degrees and the lower ones of the same tracks."""
        if not self:
            return self
        top = {}
        for degree in self:
            top[degree.track_id.id] = max(top.get(degree.track_id.id, degree.sequence), degree.sequence)
        candidates = self.sudo().with_context(active_test=False).search([("track_id", "in", list(top))])
        return self | candidates.filtered(lambda d: d.sequence <= top[d.track_id.id]).with_env(self.env)

    def _get_rule(self, body):
        """Rule of the nearest body above ``body``, or the general one."""
        self.ensure_one()
        rules = self.sudo().rule_ids
        level = body.sudo()
        while level:
            rule = rules.filtered(lambda r, level=level: r.jurisdiction_id == level)[:1]
            if rule:
                return rule
            level = level.parent_id
        return rules.filtered(lambda r: not r.jurisdiction_id)[:1]


class FraternityDegreeRule(models.Model):
    _name = "fraternity.degree.rule"
    _description = "Degree Rule"

    degree_id = fields.Many2one("fraternity.degree", required=True, ondelete="cascade", index=True)
    jurisdiction_id = fields.Many2one(
        "fraternity.body", ondelete="cascade", help="Empty: it applies to every body that has no rule of its own."
    )
    min_months = fields.Integer(
        string="Minimum Months", help="Months since the previous degree of the track, or since the required one."
    )
    min_attendance = fields.Integer(string="Minimum Attendance (%)")
    min_age = fields.Integer(string="Minimum Age")
    needs_registration = fields.Boolean(
        string="Needs Member Number", help="The degree cannot be recorded until the candidate has a member number."
    )
    dispensation_authority = fields.Char(translate=True, help="Who may dispense with the requirements.")

    _degree_uniq = models.Constraint(
        "UNIQUE NULLS NOT DISTINCT (degree_id, jurisdiction_id)", "There is already a rule for this degree and body."
    )

    @api.depends("degree_id", "jurisdiction_id")
    def _compute_display_name(self):
        for rule in self:
            rule.display_name = " · ".join(
                name for name in (rule.degree_id.name, rule.jurisdiction_id.sudo().display_name) if name
            )

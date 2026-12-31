from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError


class FraternityDistrict(models.Model):
    """Lodges that somebody visits together. It is not a body: it has no
    members and no accounts. A province is an intermediate body."""

    _name = "fraternity.district"
    _description = "District"
    _order = "name, id"

    name = fields.Char(required=True)
    active = fields.Boolean(default=True)
    body_id = fields.Many2one(
        "fraternity.body",
        string="Superior Body",
        required=True,
        ondelete="cascade",
        index=True,
        default=lambda self: self.env["fraternity.visit"]._default_author(),
    )
    company_id = fields.Many2one(related="body_id.company_id", store=True, index=True)
    member_body_ids = fields.Many2many(
        "fraternity.body", "fraternity_district_body_rel", "district_id", "body_id", string="Bodies", domain="[('id', 'child_of', body_id), ('level', '=', 'local')]"
    )
    visitor = fields.Char(string="In Charge", help="Office of whoever visits them.")
    visit_count = fields.Integer(string="Visits", compute="_compute_visit_count")

    _name_uniq = models.Constraint("UNIQUE(body_id, name)", "There is already a district with this name.")

    @api.depends("member_body_ids")
    def _compute_visit_count(self):
        counts = dict(
            self.env["fraternity.visit"]._read_group([("body_id", "in", self.member_body_ids.ids)], ["body_id"], ["__count"])
        )
        for district in self:
            district.visit_count = sum(counts.get(body, 0) for body in district.member_body_ids)

    @api.constrains("member_body_ids", "body_id")
    def _check_bodies(self):
        for district in self.sudo():
            for body in district.member_body_ids:
                if not body.parent_path.startswith(district.body_id.parent_path):
                    raise ValidationError(_("“%s” does not depend on this superior body.", body.display_name))
                others = self.sudo().search([("member_body_ids", "in", body.ids), ("body_id", "=", district.body_id.id), ("id", "!=", district.id)], limit=1)
                if others:
                    raise ValidationError(_("“%(body)s” is already in the district “%(district)s”.", body=body.display_name, district=others.name))


class FraternityVisit(models.Model):
    """Report of a visit. Whoever is above reads it; the visited body, if shared."""

    _name = "fraternity.visit"
    _description = "Visit Report"
    _order = "date desc, id desc"

    author_body_id = fields.Many2one(
        "fraternity.body",
        string="Visited By",
        required=True,
        ondelete="restrict",
        index=True,
        default=lambda self: self._default_author(),
        domain="[('company_id', 'in', allowed_company_ids), ('level', '!=', 'local')]",
    )
    company_id = fields.Many2one(related="author_body_id.company_id", store=True, index=True)
    body_id = fields.Many2one(
        "fraternity.body",
        string="Visited Body",
        required=True,
        ondelete="restrict",
        index=True,
        domain="[('id', 'child_of', author_body_id), ('id', '!=', author_body_id)]",
    )
    body_company_id = fields.Many2one(related="body_id.company_id", string="Visited Company", store=True, index=True)
    date = fields.Date(required=True, default=fields.Date.context_today)
    office_id = fields.Many2one("fraternity.office", string="Office of the Visitor", ondelete="restrict", domain="[('order_id', '=', order_id)]")
    order_id = fields.Many2one(related="author_body_id.order_id")
    visitor = fields.Char(help="Name of the visitor, if it is to be written.")
    report = fields.Html(required=True)
    shared = fields.Boolean(string="The Visited Body Reads It", help="Whoever presides over the visited body.")
    state = fields.Selection([("draft", "Draft"), ("done", "Delivered")], required=True, default="draft", readonly=True, copy=False)

    @api.model
    def _default_author(self):
        return self.env["fraternity.body"].search(
            [("company_id", "=", self.env.company.id), ("level", "!=", "local")], order="parent_path", limit=1
        )

    @api.depends("body_id", "date")
    def _compute_display_name(self):
        for visit in self:
            visit.display_name = " · ".join(filter(None, (visit.body_id.sudo().display_name, fields.Date.to_string(visit.date))))

    @api.constrains("author_body_id", "body_id")
    def _check_bodies(self):
        for visit in self.sudo():
            if visit.body_id == visit.author_body_id or not visit.body_id.parent_path.startswith(visit.author_body_id.parent_path):
                raise ValidationError(_("A superior body only visits those below it."))

    @api.constrains("date")
    def _check_date(self):
        for visit in self:
            if visit.date > fields.Date.context_today(visit):
                raise ValidationError(_("The visit has not taken place yet."))

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su and any("state" in vals for vals in vals_list):
            raise AccessError(_("The report is delivered with its button."))
        return super().create(self._with_protected_defaults(vals_list, {"state"}))

    def write(self, vals):
        if not self.env.su:
            if "state" in vals:
                raise AccessError(_("The report is delivered with its button."))
            if vals.keys() - {"shared"} and self.filtered(lambda visit: visit.state == "done"):
                raise UserError(_("A delivered report is not edited: take it back first."))
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_delivered(self):
        if self.filtered(lambda visit: visit.state == "done"):
            raise UserError(_("A delivered report is not deleted."))

    def action_deliver(self):
        self.check_access("write")
        self.sudo().state = "done"
        for visit in self.filtered("shared"):
            visit.body_id._warn_role("presiding", _("There is a visit report about the body"))

    def action_back_to_draft(self):
        self.check_access("write")
        self.sudo().state = "draft"

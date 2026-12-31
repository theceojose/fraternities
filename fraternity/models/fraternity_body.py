from odoo import _, api, fields, models
from odoo.exceptions import AccessError, ValidationError


class FraternityBody(models.Model):
    """A lodge, a provincial or grand lodge, or any other body, in a tree.

    ``company_id`` is the wall between bodies: every record of a body carries
    it and the record rules compare it with the companies of the user. A body
    without a treasury of its own shares the company of the one it hangs from.
    """

    _name = "fraternity.body"
    _description = "Body"
    _inherit = ["mail.thread", "mail.activity.mixin", "fraternity.uuid.mixin"]
    _parent_store = True
    _order = "order_id, parent_path, number, name"
    _rec_names_search = ["name", "number"]

    name = fields.Char(required=True)
    number = fields.Char(string="Number on the Roll")
    active = fields.Boolean(default=True)
    type_id = fields.Many2one("fraternity.body.type", string="Type", required=True, ondelete="restrict", index=True)
    order_id = fields.Many2one(related="type_id.order_id", store=True, index=True)
    level = fields.Selection(related="type_id.level", store=True)
    parent_id = fields.Many2one("fraternity.body", string="Depends On", ondelete="restrict", index=True)
    parent_path = fields.Char(index=True)
    child_ids = fields.One2many("fraternity.body", "parent_id", string="Dependent Bodies")
    company_id = fields.Many2one(
        "res.company", required=True, index=True, ondelete="restrict", default=lambda self: self.env.company
    )
    visible_company_ids = fields.Many2many(
        "res.company",
        "fraternity_body_visible_company_rel",
        "body_id",
        "company_id",
        string="Companies That See It",
        compute="_compute_visible_company_ids",
        store=True,
        recursive=True,
        compute_sudo=True,
        groups="base.group_system",
        help="Its own company and those of the bodies below it.",
    )
    superior_company_ids = fields.Many2many(
        "res.company",
        "fraternity_body_superior_company_rel",
        "body_id",
        "company_id",
        string="Companies Above It",
        compute="_compute_superior_company_ids",
        store=True,
        recursive=True,
        compute_sudo=True,
        groups="base.group_system",
        help="Those of the bodies it depends on: a superior body knows which ones it has.",
    )
    state = fields.Selection(
        [("active", "Active"), ("suspended", "Suspended"), ("closed", "Closed")],
        required=True,
        default="active",
        tracking=True,
    )
    date_founded = fields.Date(string="Founded On")
    date_closed = fields.Date(string="Closed On")
    meeting_place = fields.Char()
    membership_ids = fields.One2many("fraternity.membership", "body_id", string="Memberships")
    member_count = fields.Integer(string="Active Members", compute="_compute_member_count")
    term_ids = fields.One2many("fraternity.office.term", "body_id", string="Officers")
    access_ids = fields.One2many("fraternity.access", "body_id", string="Officer Accesses")

    can_configure = fields.Boolean(compute="_compute_can_configure")

    # Settings of a jurisdiction: read from the nearest body that sets them.
    member_number_mode = fields.Selection(
        [("manual", "Typed in when it is received"), ("auto", "Next number of the sequence")],
        string="Member Numbers",
        default="manual",
        required=True,
    )
    member_sequence_id = fields.Many2one("ir.sequence", string="Member Number Sequence", copy=False, groups="base.group_system")
    retention_months = fields.Integer(default=60, help="Months that blocked data is kept before it is destroyed.")
    rejected_months = fields.Integer(
        string="Wait After Rejection (months)", default=12, help="Months that the minimum data of a rejected candidate is kept."
    )

    _company_name_uniq = models.Constraint(
        "UNIQUE NULLS NOT DISTINCT (parent_id, number, name)", "There is already a body with this name and number."
    )

    @api.depends("name", "number")
    def _compute_display_name(self):
        for body in self:
            body.display_name = f"{body.name} n.º {body.number}" if body.number else body.name

    @api.depends("company_id", "child_ids.visible_company_ids")
    def _compute_visible_company_ids(self):
        for body in self:
            body.visible_company_ids = body.company_id | body.child_ids.visible_company_ids

    @api.depends("parent_id.company_id", "parent_id.superior_company_ids")
    def _compute_superior_company_ids(self):
        for body in self:
            body.superior_company_ids = body.parent_id.company_id | body.parent_id.superior_company_ids

    @api.depends("membership_ids.state")
    def _compute_member_count(self):
        if not self.env["fraternity.membership"].has_access("read"):
            self.member_count = 0  # whoever configures the system sees the bodies, not their members
            return
        counts = dict(
            self.env["fraternity.membership"]._read_group(
                [("body_id", "in", self.ids), ("state", "in", ("active", "leave", "suspended"))], ["body_id"], ["__count"]
            )
        )
        for body in self:
            body.member_count = counts.get(body, 0)

    @api.constrains("parent_id", "type_id")
    def _check_parent(self):
        if self._has_cycle():
            raise ValidationError(_("A body cannot depend on itself."))
        for body in self:
            allowed = body.type_id.parent_type_ids
            if body.parent_id and body.parent_id.order_id != body.order_id:
                raise ValidationError(_("A body and the one it depends on must belong to the same order."))
            if body.parent_id and allowed and body.parent_id.type_id not in allowed:
                raise ValidationError(
                    _("A %(type)s cannot depend on a %(parent)s.", type=body.type_id.name, parent=body.parent_id.type_id.name)
                )

    @api.constrains("company_id")
    def _check_company(self):
        for body in self:
            if body.company_id.parent_id:
                raise ValidationError(_("The company of a body must be independent, not a branch."))

    # Where the body is in the tree and how its jurisdiction works.
    _structural_fields = {
        "name",
        "number",
        "active",
        "type_id",
        "parent_id",
        "company_id",
        "state",
        "date_closed",
        "member_number_mode",
        "member_sequence_id",
        "retention_months",
        "rejected_months",
    }

    @api.depends_context("uid")
    def _compute_can_configure(self):
        self.can_configure = self.env.su or self.env.user.has_group("fraternity.group_manager")

    def write(self, vals):
        if self._structural_fields & vals.keys() and not (
            self.env.su or self.env.user.has_group("fraternity.group_manager")
        ):
            raise AccessError(_("Only whoever configures the system changes this data of a body."))
        if "company_id" in vals:
            for body in self:
                if body.company_id.id != vals["company_id"] and body.sudo().with_context(active_test=False).membership_ids:
                    raise ValidationError(_("The company of a body with memberships cannot change."))
        result = super().write(vals)
        if {"name", "number"} & vals.keys():
            self.env.registry.clear_cache()  # words that must not leave by email
        return result

    @api.model_create_multi
    def create(self, vals_list):
        bodies = super().create(vals_list)
        self.env.registry.clear_cache()
        return bodies

    def _mail_get_operation_for_mail_message_operation(self, message_operation):
        """Bodies see each other up and down the tree, but not their notes."""
        own = self if self.env.su else self.filtered(lambda body: body.sudo().company_id in self.env.companies)
        return super(FraternityBody, own)._mail_get_operation_for_mail_message_operation(message_operation)

    def _get_root(self):
        """Highest body of the jurisdiction, for example the grand lodge."""
        self.ensure_one()
        body = self.sudo()
        while body.parent_id:
            body = body.parent_id
        return body

    def _get_numbering_body(self):
        self.ensure_one()
        return self.sudo() if self.type_id.sudo().number_policy == "body" else self._get_root()

    def _next_member_number(self):
        """Next number of the jurisdiction or of the body, as its type says."""
        self.ensure_one()
        body = self._get_numbering_body()
        if not body.member_sequence_id:
            body.member_sequence_id = (
                self.env["ir.sequence"]
                .sudo()
                .create(
                    {
                        "name": _("Member numbers: %s", body.display_name),
                        "code": f"fraternity.member.{body.id}",
                        "padding": 5,
                        # Its name and its next number are of this body only.
                        "company_id": body.company_id.id,
                    }
                )
            )
        return body.member_sequence_id.next_by_id()

    def _get_officer_users(self, role):
        """Users that hold a role in this body now."""
        return self.sudo().access_ids.filtered(lambda access: access.role == role and access.state == "active").user_id

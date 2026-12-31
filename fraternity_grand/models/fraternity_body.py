from dateutil.relativedelta import relativedelta

from markupsafe import Markup

from odoo import SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessError

SUPERVISION_FIELDS = {"parent_id", "company_id", "active", "state"}


class FraternityBody(models.Model):
    _inherit = "fraternity.body"

    # Rules of a jurisdiction, on its highest body.
    answers_requests = fields.Boolean(
        string="Answers the Requests Here",
        help="The authorizations, numbers and dispensations that the bodies below need are answered in this system, "
        "and their secretaries can no longer write down a letter by hand.",
    )
    debt_policy = fields.Selection(
        [("none", "Nothing"), ("warn", "Warn"), ("block", "Stop its requests")],
        string="If a Body Owes Capitation",
        default="block",
        required=True,
    )
    debt_months = fields.Integer(string="Months of Debt Allowed", default=6)
    grant_days = fields.Integer(
        string="Days of an Opening", default=7, help="Time that the supervision reads the candidates or the minutes of a body after writing its reason."
    )

    grant_ids = fields.One2many("fraternity.access.grant", "body_id", string="Openings by the Superior Body")
    charter_ids = fields.One2many("fraternity.charter", "body_id", string="Charter")

    _jurisdiction_fields = {"answers_requests", "debt_policy", "debt_months", "grant_days", "capita_auto", "capita_product_id"}
    _grant_days_check = models.Constraint("CHECK(grant_days BETWEEN 1 AND 31 AND debt_months >= 0)", "The days and months are out of range.")

    @api.model_create_multi
    def create(self, vals_list):
        bodies = super().create(vals_list)
        bodies._update_supervision()
        return bodies

    def write(self, vals):
        if self._jurisdiction_fields & vals.keys() and not (
            self.env.su
            or self.env.user.has_group("fraternity.group_manager")
            or self.env.user.has_group("fraternity_grand.group_grand_secretary")
            or self.env.user.has_group("fraternity_grand.group_grand_treasurer")
        ):
            raise AccessError(_("Only the superior body changes the rules of the jurisdiction."))
        result = super().write(vals)
        if SUPERVISION_FIELDS & vals.keys():
            self._update_supervision()
        return result

    def _update_supervision(self):
        self.env["fraternity.access"].sudo().search([("kind", "=", "supervision"), ("user_id", "!=", False)])._update_supervision()

    def _get_supervised_companies(self):
        """Companies of this body and of all those below it, in use."""
        self.ensure_one()
        bodies = self.sudo().with_context(active_test=False).search([("id", "child_of", self.id)])
        return bodies.company_id.filtered("active")

    def _get_managing_body(self):
        """The body that answers here the requests of this one, or none."""
        self.ensure_one()
        superior = self._get_authority()[0]
        return superior.filtered("answers_requests")

    def _warn_role(self, role, summary, note=False):
        """Leave a task to an officer of the body, once."""
        note = Markup("<p>%s</p>") % note if note else False
        # As the superuser: the task would say who, of another body, wrote it.
        for body in self.with_user(SUPERUSER_ID):
            for user in body._get_officer_users(role):
                if not body.activity_ids.filtered(lambda a, user=user: a.user_id == user and a.summary == summary and (a.note or False) == note):
                    body.with_context(mail_activity_quick_update=True).activity_schedule(
                        "mail.mail_activity_data_todo", summary=summary, note=note, user_id=user.id
                    )

    @api.model
    def _load_grand_demo(self):
        """Called by the demo data. Here because Odoo runs no Python file from them."""
        from ..demo import jurisdiction  # noqa: PLC0415 - only where there are demo data

        jurisdiction.load(self.env)

    # What a supervisor looks at first ---------------------------------------

    vacant_office_count = fields.Integer(string="Vacant Offices", compute="_compute_overview")
    vacant_offices = fields.Char(compute="_compute_overview", string="Vacant")
    pending_count = fields.Integer(string="Waiting for an Answer", compute="_compute_overview")
    review_notes = fields.Text(string="To Review", compute="_compute_overview")

    def _compute_overview(self):
        """Numbers and warnings of each body for whoever may read its members."""
        readable = self.filtered(lambda body: body.id)
        if not (self.env.su or self.env["fraternity.membership"].has_access("read")):
            readable = self.browse()
        elif not self.env.su:
            readable = readable.filtered(lambda body: body.company_id in self.env.companies)
        (self - readable).update({"vacant_office_count": 0, "vacant_offices": False, "pending_count": 0, "review_notes": False})
        # sudo: the company of each body was compared above with those of the user.
        bodies = readable.sudo()
        held = {
            (body.id, office.id)
            for body, office in self.env["fraternity.office.term"]
            .sudo()
            ._read_group([("body_id", "in", bodies.ids), ("state", "=", "active")], ["body_id", "office_id"])
        }
        offices = self.env["fraternity.office"].sudo().search([("order_id", "in", bodies.order_id.ids)])
        for body, record in zip(bodies, readable, strict=True):
            vacant = offices.filtered(
                lambda o, body=body: o.order_id == body.order_id
                and (o.access_role or o.kind == "elective")
                and (body.type_id in o.body_type_ids or (not o.body_type_ids and body.level == "local"))
                and (body.id, o.id) not in held
            ) if body.state == "active" else offices.browse()
            record.vacant_office_count = len(vacant)
            record.vacant_offices = ", ".join(vacant.mapped("name")) or False
            record.pending_count = body._count_pending()
            record.review_notes = "\n".join(body._get_review_notes()) or False

    def _count_pending(self):
        """What waits for the superior body, once: the request, or what has none."""
        self.ensure_one()
        waiting = self.env["fraternity.request"].search_count([("body_id", "=", self.id), ("state", "in", ("sent", "informed"))])
        for model in ("fraternity.movement", "fraternity.entry.request"):
            records = self.env[model].search([("body_id", "=", self.id), ("state", "=", "waiting")])
            waiting += len(records.filtered(lambda r: not r.request_ids.filtered(lambda request: request.state in ("sent", "informed"))))
        return waiting

    def _get_review_notes(self):
        """Warnings, never blocks: what the rules ask and is not met."""
        self.ensure_one()
        notes = []
        if self.state != "active":
            return notes
        if self.type_id.min_members and self.level == "local" and self.member_count < self.type_id.min_members:
            notes.append(_("It has %(count)s members and its type asks for %(minimum)s.", count=self.member_count, minimum=self.type_id.min_members))
        overdue = self.env["fraternity.office.term"].search_count([("body_id", "=", self.id), ("overdue", "=", True)])
        if overdue:
            notes.append(_("Officers whose term is over: %s.", overdue))
        today = fields.Date.context_today(self)
        late = self.env["fraternity.membership"].search_count(
            [("body_id", "=", self.id), ("state", "in", ("leave", "suspended")), ("state_until", "<", today - relativedelta(days=1))]
        )
        if late:
            notes.append(_("Leaves or suspensions that are over: %s.", late))
        return notes

import logging

from odoo import SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools.misc import clean_context

from .fraternity_access import DUTIES

_logger = logging.getLogger(__name__)

# Two companies cannot be created at the same time: Odoo writes in the same
# user, and the charts of accounts in the same shared records.
CREATION_LOCK = 7401902
# Mailbox of the charter -> what its office does in the body, and the use of the access.
MAILBOXES = {
    "presiding_login": ("presiding", "working"),
    "secretary_login": ("secretary", "working"),
    "treasurer_login": ("treasurer", "working"),
    "supervision_login": ("secretary", "supervision"),
}


class FraternityCharter(models.Model):
    """The document that founds a body, and what the system creates from it."""

    _name = "fraternity.charter"
    _description = "Charter"
    _order = "date desc, id desc"
    _rec_name = "name"

    reference = fields.Char(string="Charter Number", required=True, copy=False)
    date = fields.Date(string="Granted On", required=True, default=fields.Date.context_today)
    document = fields.Binary(string="Signed Copy", attachment=True, copy=False)
    document_name = fields.Char(copy=False)
    name = fields.Char(string="Name of the Body", required=True)
    number = fields.Char(string="Number on the Roll", copy=False)
    grantor_id = fields.Many2one(
        "fraternity.body",
        string="Granted By",
        required=True,
        ondelete="restrict",
        index=True,
        default=lambda self: self._default_grantor(),
        domain="[('level', '=', 'superior')]",
    )
    company_id = fields.Many2one(related="grantor_id.company_id", store=True, index=True)
    order_id = fields.Many2one(related="grantor_id.order_id")
    type_id = fields.Many2one(
        "fraternity.body.type",
        string="Type",
        required=True,
        ondelete="restrict",
        domain="[('order_id', '=', order_id), ('level', '!=', 'superior')]",
    )
    type_level = fields.Selection(related="type_id.level")
    parent_id = fields.Many2one(
        "fraternity.body",
        string="Depends On",
        ondelete="restrict",
        domain="[('id', 'child_of', grantor_id), ('state', '=', 'active')]",
        help="Empty: directly on the body that grants the charter.",
    )
    meeting_place = fields.Char()
    country_id = fields.Many2one("res.country", compute="_compute_from_grantor", store=True, readonly=False, precompute=True)
    chart_template = fields.Selection(
        selection="_select_chart_template",
        string="Chart of Accounts",
        compute="_compute_from_grantor",
        store=True,
        readonly=False,
        precompute=True,
        help="It cannot be changed after the first entry.",
    )
    acc_number = fields.Char(string="Bank Account (IBAN)", copy=False)
    presiding_login = fields.Char(string="Mailbox of the Presiding Officer", copy=False)
    secretary_login = fields.Char(string="Mailbox of the Secretary", copy=False)
    treasurer_login = fields.Char(string="Mailbox of the Treasurer", copy=False)
    supervision_login = fields.Char(
        string="Second Mailbox of the Secretary",
        copy=False,
        help="For an intermediate body: another user, with another mailbox, that reads its lodges and writes nothing.",
    )
    state = fields.Selection(
        [("draft", "Draft"), ("queued", "In the queue"), ("done", "Created"), ("failed", "It could not be created")],
        required=True,
        default="draft",
        readonly=True,
        copy=False,
        index=True,
    )
    error = fields.Text(readonly=True, copy=False)
    body_id = fields.Many2one("fraternity.body", string="Body", readonly=True, copy=False, ondelete="set null", index=True)

    _reference_uniq = models.Constraint("UNIQUE(grantor_id, reference)", "There is already a charter with this number.")

    _protected_fields = {"state", "error", "body_id"}

    @api.model
    def _default_grantor(self):
        """The superior body whose company the user is working in."""
        bodies = self.env["fraternity.body"].search([("level", "=", "superior"), ("state", "=", "active")], order="id")
        return bodies.filtered(lambda body: body.company_id == self.env.company)[:1] or (bodies if len(bodies) == 1 else bodies.browse())

    @api.model
    def _select_chart_template(self):
        # sudo: a list of names of charts, the same for every company.
        return self.env["account.chart.template"].sudo()._select_chart_template()

    @api.depends("grantor_id")
    def _compute_from_grantor(self):
        for charter in self:
            company = charter.grantor_id.sudo().company_id
            charter.country_id = charter.country_id or company.country_id
            charter.chart_template = charter.chart_template or company.chart_template

    @api.constrains("grantor_id", "parent_id", "type_id")
    def _check_place(self):
        for charter in self:
            if charter.grantor_id.level != "superior":
                raise ValidationError(_("Only the superior body grants a charter."))
            if charter.parent_id and charter.parent_id._get_root() != charter.grantor_id.sudo():
                raise ValidationError(_("The new body must depend on the one that grants the charter."))
            if charter.type_id.order_id != charter.grantor_id.order_id or charter.type_id.level == "superior":
                raise ValidationError(_("Choose a type of body of the same order."))

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su and any(self._protected_fields & vals.keys() for vals in vals_list):
            raise AccessError(_("A body is created with its button."))
        return super().create(self._with_protected_defaults(vals_list, self._protected_fields))

    def write(self, vals):
        if not self.env.su:
            if self._protected_fields & vals.keys():
                raise AccessError(_("A body is created with its button."))
            if self.filtered(lambda c: c.state == "done") and vals.keys() - {"document", "document_name"}:
                raise UserError(_("The body already exists: change it in its own form."))
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_done(self):
        if self.filtered(lambda c: c.state == "done"):
            raise UserError(_("The charter of an existing body is not deleted."))

    # Creation ----------------------------------------------------------------

    def _check_can_create(self):
        """Everything below runs with sudo, so this is the only door."""
        self.check_access("write")
        if self.env.su:
            return
        user = self.env.user
        if not (user.has_group("fraternity.group_manager") or user.has_group("fraternity_grand.group_grand_secretary")):
            raise AccessError(_("Only the Grand Secretary, or whoever configures the system, creates a body."))
        if self.company_id - self.env.companies:
            raise AccessError(_("The charter belongs to another body."))

    def action_create_body(self):
        """Create it now: about ten seconds, most of them for the chart of accounts."""
        self._check_can_create()
        self.ensure_one()
        if self.state == "done":
            raise UserError(_("The body already exists."))
        body = self._create_body()
        self.sudo().write({"state": "done", "error": False, "body_id": body.id})
        return {
            "type": "ir.actions.act_window",
            "name": _("New Body"),
            "res_model": "fraternity.body",
            "view_mode": "form",
            "res_id": body.id,
        }

    def action_queue(self):
        """For several at once: they are created one after another, by themselves."""
        self._check_can_create()
        if self.filtered(lambda c: c.state not in ("draft", "failed")):
            raise UserError(_("Only a charter without a body can be queued."))
        self.sudo().write({"state": "queued", "error": False})
        self.env.ref("fraternity_grand.cron_create_bodies").sudo()._trigger()

    def action_unqueue(self):
        self._check_can_create()
        if self.filtered(lambda c: c.state != "queued"):
            raise UserError(_("The charter is not in the queue."))
        self.sudo().state = "draft"

    @api.model
    def _cron_create_bodies(self):
        cron = self.env["ir.cron"]
        charters = self.sudo().search([("state", "=", "queued")], order="id")
        cron._commit_progress(remaining=len(charters))
        for charter in charters:
            try:
                with self.env.cr.savepoint():
                    charter.write({"state": "done", "error": False, "body_id": charter._create_body().id})
            except (UserError, ValidationError) as error:
                charter.write({"state": "failed", "error": str(error)})
            except Exception:  # noqa: BLE001 - one body must not stop the rest
                _logger.exception("The body of the charter %s could not be created", charter.id)
                charter.write({"state": "failed", "error": _("Unexpected error: ask the administrator of the system.")})
            if not cron._commit_progress(1):
                break

    def _create_body(self):
        """The body, its company, its treasury and its accesses, ready to use.

        As the superuser from the first line: Odoo gives a new company to
        whoever creates it, and nobody of the superior body must write in a
        lodge. The caller has checked who asks for it.
        """
        self.ensure_one()
        self.env.cr.execute("SELECT pg_try_advisory_xact_lock(%s)", [CREATION_LOCK])
        if not self.env.cr.fetchone()[0]:
            raise UserError(_("Another body is being created: put this one in the queue."))
        # Without the defaults and the language of whoever pressed the button.
        charter = self.with_user(SUPERUSER_ID).with_context(clean_context(self.env.context), mail_create_nosubscribe=True, tracking_disable=True)
        company = charter._create_company()
        parent = charter.parent_id or charter.grantor_id
        body = charter.env["fraternity.body"].create(
            {
                "name": charter.name.strip(),
                "number": (charter.number or "").strip() or False,
                "type_id": charter.type_id.id,
                "parent_id": parent.id,
                "company_id": company.id,
                "date_founded": charter.date,
                "meeting_place": charter.meeting_place,
            }
        )
        body._setup_treasury(charter.chart_template or None, (charter.acc_number or "").strip() or None)
        templates = charter.env["fraternity.dues.template"].search([("body_id", "=", charter.grantor_id.id)])
        templates._copy_to(body, fields.Date.context_today(charter).replace(day=1))
        charter._create_accesses(body)
        # Odoo has just given the company to this user.
        charter.env.user.write({"company_ids": [(3, company.id)]})
        return body.with_env(self.env)

    def _create_company(self):
        name = f"{self.name.strip()} {self.number.strip()}" if self.number else self.name.strip()
        Company = self.env["res.company"].with_context(active_test=False)
        if Company.search_count([("name", "=", name)], limit=1):
            raise ValidationError(_("There is already a company called “%s”.", name))
        grantor = self.grantor_id.company_id
        # With this key Odoo does not install modules here: it would save half
        # of the work. The treasury says which one is missing.
        company = Company.with_context(chart_template_load=True).create(
            {"name": name, "country_id": self.country_id.id or grantor.country_id.id, "currency_id": grantor.currency_id.id}
        )
        return company.with_context(chart_template_load=False)

    def _create_accesses(self, body):
        """They open by themselves when the first officers are installed."""
        for field, (duty, kind) in MAILBOXES.items():
            login = (self[field] or "").strip()
            if not login or (kind == "supervision" and body.level != "intermediate"):
                continue
            office = self._find_office(body, duty)
            if not office:
                raise ValidationError(_("No office of this type of body has the access “%s”.", dict(self.env["fraternity.office"]._selection_access_role())[duty]))
            self.env["fraternity.access"].create(
                {"body_id": body.id, "office_id": office.id, "login": login, "kind": kind, "open_when_installed": True}
            )

    def _find_office(self, body, duty):
        """The office of this type of body that does that work, whatever its role is called."""
        roles = [duty, *(role for role, work in DUTIES.items() if work == duty)]
        offices = self.env["fraternity.office"].search([("order_id", "=", body.order_id.id), ("access_role", "in", roles)])
        own = offices.filtered(lambda o: body.type_id in o.body_type_ids)
        return (own or offices.filtered(lambda o: not o.body_type_ids and o.access_role == duty))[:1]

    # First officers ------------------------------------------------------------

    def action_add_officer(self):
        """Who signs in for the first time in the new body, and invites the rest."""
        self.ensure_one()
        self._check_can_create()
        if not self.body_id:
            raise UserError(_("Create the body first."))
        action = self.env["ir.actions.act_window"]._for_xml_id("fraternity.member_add_action")
        action.update(name=_("Add a First Officer"), context={"default_body_id": self.sudo().body_id.id})
        return action

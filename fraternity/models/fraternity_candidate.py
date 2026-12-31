from dateutil.relativedelta import relativedelta

from odoo import SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools.misc import clean_context


class FraternityCandidate(models.Model):
    """File of whoever asks to join. It becomes a member when admitted.

    It is not linked to a contact until then, so nobody outside the body can
    learn that the person asked. Of a ballot only the result is kept.
    """

    _name = "fraternity.candidate"
    _description = "Candidate"
    _inherit = ["mail.thread", "mail.activity.mixin", "fraternity.uuid.mixin", "fraternity.block.mixin"]
    _order = "date_petition desc, id desc"

    name = fields.Char(required=True, tracking=True)
    active = fields.Boolean(default=True)
    body_id = fields.Many2one(
        "fraternity.body",
        required=True,
        ondelete="restrict",
        index=True,
        default=lambda self: self.env["fraternity.body"].search([("company_id", "=", self.env.company.id)], limit=1),
    )
    order_id = fields.Many2one(related="body_id.order_id", store=True)
    company_id = fields.Many2one(related="body_id.company_id", store=True, index=True)
    email = fields.Char()
    phone = fields.Char()
    street = fields.Char()
    zip = fields.Char()
    city = fields.Char()
    country_id = fields.Many2one("res.country")
    birth_date = fields.Date()
    birth_place = fields.Char()
    nationality_id = fields.Many2one("res.country")
    occupation = fields.Char()
    date_petition = fields.Date(string="Petition Date", default=fields.Date.context_today, required=True)
    sponsor_ids = fields.Many2many(
        "fraternity.membership",
        "fraternity_candidate_sponsor_rel",
        "candidate_id",
        "membership_id",
        string="Sponsors",
        domain="[('body_id', '=', body_id), ('state', '=', 'active')]",
    )
    report_ids = fields.One2many("fraternity.candidate.report", "candidate_id", string="Investigation Reports")
    state = fields.Selection(
        [
            ("petition", "Petition"),
            ("investigation", "Investigation"),
            ("ballot", "Ballot"),
            ("accepted", "Accepted"),
            ("admitted", "Admitted"),
            ("rejected", "Rejected"),
            ("withdrawn", "Withdrawn"),
        ],
        required=True,
        default="petition",
        readonly=True,
        copy=False,
        tracking=True,
        index=True,
    )
    date_ballot = fields.Date(string="Ballot Date", readonly=True, copy=False)
    date_closed = fields.Date(readonly=True, copy=False)
    wait_until = fields.Date(
        readonly=True, copy=False, help="The minimum data is kept until this day, to respect the wait before a new petition."
    )
    number = fields.Char(
        string="Member Number", copy=False, readonly=True, help="Received or assigned before the admission ceremony."
    )
    number_mode = fields.Selection(
        [("manual", "Manual"), ("auto", "Automatic")], compute="_compute_number_mode", compute_sudo=True
    )
    registration_ref = fields.Char(string="Registration Letter", copy=False)
    admission_date = fields.Date(copy=False)
    admission_degree_id = fields.Many2one(
        "fraternity.degree", string="Degree at Admission", domain="[('order_id', '=', order_id)]", copy=False
    )
    membership_kind = fields.Selection([("principal", "Principal"), ("direct", "Direct")], default="principal", required=True)
    membership_id = fields.Many2one("fraternity.membership", readonly=True, copy=False, ondelete="set null")

    _protected = {"state", "date_ballot", "date_closed", "wait_until", "membership_id", "number"}

    @api.depends("body_id")
    def _compute_number_mode(self):
        for candidate in self:
            candidate.number_mode = (
                candidate.body_id._get_numbering_body().member_number_mode if candidate.body_id else "manual"
            )

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            self._check_protected_fields(vals, self._protected)
        candidates = super().create(self._with_protected_defaults(vals_list, self._protected))
        candidates._check_wait()
        return candidates

    def write(self, vals):
        self._check_protected_fields(vals, self._protected)
        if "body_id" in vals and not self.env.su:
            raise UserError(_("A candidate does not change body: withdraw the file and open another."))
        return super().write(vals)

    @api.constrains("sponsor_ids", "body_id")
    def _check_sponsors(self):
        for candidate in self:
            if candidate.sponsor_ids.body_id - candidate.body_id:
                raise ValidationError(_("The sponsors must belong to the body."))

    @api.ondelete(at_uninstall=False)
    def _unlink_except_admitted(self):
        if not self.env.su and self.filtered(lambda c: c.state not in ("petition", "withdrawn")):
            raise UserError(_("This file is closed with its buttons, not deleted."))

    def _check_wait(self):
        """Somebody rejected waits before asking again in the same body."""
        for candidate in self.filtered("email"):
            previous = self.sudo().with_context(active_test=False).search(
                [
                    ("body_id", "=", candidate.body_id.id),
                    ("state", "=", "rejected"),
                    ("email", "=ilike", candidate.email.strip()),
                    ("wait_until", ">", candidate.date_petition),
                    ("id", "!=", candidate.id),
                ],
                limit=1,
            )
            if previous:
                raise ValidationError(_("This person may not ask again until %s.", fields.Date.to_string(previous.wait_until)))

    def _step(self, sources, values):
        self.check_access("write")
        if self.filtered(lambda c: c.state not in sources):
            raise UserError(_("This step is not possible from the current stage."))
        self.sudo().write(values)

    def action_investigate(self):
        self._step(("petition",), {"state": "investigation"})

    def action_ballot(self):
        self._step(("investigation",), {"state": "ballot"})

    def action_accept(self):
        """Only the result of the ballot: never who voted, nor what."""
        self._step(("ballot",), {"state": "accepted", "date_ballot": fields.Date.context_today(self)})

    def action_reject(self):
        for candidate in self:
            today = fields.Date.context_today(candidate)
            wait = candidate.body_id._get_root().rejected_months
            candidate._step(
                ("petition", "investigation", "ballot"),
                {
                    "state": "rejected",
                    "date_ballot": today if candidate.state == "ballot" else False,
                    "date_closed": today,
                    "wait_until": today + relativedelta(months=wait),
                },
            )
            candidate._minimise()

    def action_withdraw(self):
        self._step(
            ("petition", "investigation", "ballot", "accepted"),
            {"state": "withdrawn", "date_closed": fields.Date.context_today(self)},
        )
        self._minimise()

    def _minimise(self):
        """Keep only the name, the email and the dates of a closed file."""
        for candidate in self.sudo():
            candidate.report_ids.unlink()
            candidate.activity_ids.unlink()
            candidate.message_ids.unlink()
            self.env["ir.attachment"].sudo().search(
                [("res_model", "=", self._name), ("res_id", "=", candidate.id)]
            ).unlink()
            candidate.with_context(tracking_disable=True).write(
                {
                    "phone": False,
                    "street": False,
                    "zip": False,
                    "city": False,
                    "country_id": False,
                    "birth_date": False,
                    "birth_place": False,
                    "nationality_id": False,
                    "occupation": False,
                    "sponsor_ids": [(5,)],
                }
            )

    @api.model
    def _purge_rejected(self):
        today = fields.Date.context_today(self)
        closed = self.sudo().with_context(active_test=False)
        closed.search([("state", "=", "rejected"), ("wait_until", "<=", today)]).unlink()
        closed.search([("state", "=", "withdrawn"), ("date_closed", "<=", today - relativedelta(months=1))]).unlink()

    # Admission -------------------------------------------------------------

    def _is_registered(self):
        """Hook: with a Grand Lodge in the system, its answer counts."""
        self.ensure_one()
        return True

    def action_assign_number(self):
        """Next number of the sequence, where the jurisdiction uses one."""
        self.check_access("write")
        for candidate in self:
            if candidate.state != "accepted":
                raise UserError(_("The candidate has not been accepted yet."))
            if candidate.number_mode != "auto":
                raise UserError(_("The jurisdiction gives the numbers: type in the one received."))
            if not candidate._is_registered():
                raise UserError(_("The registration has not been authorized yet."))
            if not candidate.number:
                candidate.sudo().number = candidate.body_id._next_member_number()

    def _set_received_number(self, number, reference):
        """Number that arrived in a letter of the superior body."""
        self.ensure_one()
        self.check_access("write")
        if self.state != "accepted" or self.number_mode != "manual":
            raise UserError(_("The number cannot be typed in at this stage."))
        self.sudo().write({"number": number.strip(), "registration_ref": reference})

    def action_open_number_wizard(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Member Number Received"),
            "res_model": "fraternity.number.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {"default_candidate_id": self.id},
        }

    def action_admit(self):
        """Create the member, his membership and the first degree."""
        self.ensure_one()
        self.check_access("write")
        if self.state != "accepted":
            raise UserError(_("Only an accepted candidate can be admitted."))
        if not self.admission_date:
            raise ValidationError(_("Write the date of the admission."))
        if self.admission_date > fields.Date.context_today(self):
            raise ValidationError(_("The ceremony has not taken place yet."))
        candidate = self.sudo()
        # As the superuser: the contact and the member are shared by all his
        # bodies, and the defaults of the user must not get into them.
        root = self.with_user(SUPERUSER_ID).with_context(clean_context(self.env.context)).env
        partner = root["res.partner"].create(
            {
                "name": candidate.name,
                "email": candidate.email,
                "phone": candidate.phone,
                "street": candidate.street,
                "zip": candidate.zip,
                "city": candidate.city,
                "country_id": candidate.country_id.id,
                "fraternity_owner_company_id": candidate.company_id.id,
            }
        )
        member = root["fraternity.member"].create(
            {
                "partner_id": partner.id,
                "birth_date": candidate.birth_date,
                "birth_place": candidate.birth_place,
                "nationality_id": candidate.nationality_id.id,
                "occupation": candidate.occupation,
            }
        )
        membership = self.env["fraternity.membership"].sudo().create(
            {"member_id": member.id, "body_id": candidate.body_id.id, "kind": candidate.membership_kind, "active": True}
        )
        if candidate.number:
            membership._set_number(candidate.number)
        movement_type = self.env["fraternity.movement.type"]._find("admission", candidate.order_id)
        if not movement_type:
            raise UserError(_("The order has no movement type for admissions."))
        movement = self.env["fraternity.movement"].sudo().create(
            {
                "membership_id": membership.id,
                "type_id": movement_type.id,
                "date_effective": candidate.admission_date,
                "authorization_ref": candidate.registration_ref,
                "authorization_date": candidate.admission_date if candidate.registration_ref else False,
            }
        )
        movement._check_and_record()
        if candidate.admission_degree_id:
            award = self.env["fraternity.degree.award"].sudo().create(
                {
                    "membership_id": membership.id,
                    "degree_id": candidate.admission_degree_id.id,
                    "date": candidate.admission_date,
                }
            )
            # The ballot and the presiding officer already accepted him.
            award.write({"state": "approved", "approved_by_id": self.env.uid})
            award.action_done()
        candidate.write(
            {"state": "admitted", "membership_id": membership.id, "date_closed": fields.Date.context_today(self)}
        )
        candidate.report_ids.unlink()
        return {
            "type": "ir.actions.act_window",
            "res_model": "fraternity.membership",
            "view_mode": "form",
            "res_id": membership.id,
        }


class FraternityCandidateReport(models.Model):
    _name = "fraternity.candidate.report"
    _description = "Investigation Report"
    _order = "date desc, id"

    candidate_id = fields.Many2one("fraternity.candidate", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="candidate_id.company_id", store=True, index=True)
    blocked = fields.Boolean(related="candidate_id.blocked", store=True)
    investigator_id = fields.Many2one("fraternity.membership", ondelete="set null", string="Investigator")
    date = fields.Date(default=fields.Date.context_today)
    favourable = fields.Selection([("yes", "Favourable"), ("no", "Unfavourable")], string="Opinion")
    content = fields.Html()

    @api.constrains("investigator_id", "candidate_id")
    def _check_investigator(self):
        for report in self:
            if report.investigator_id and report.investigator_id.body_id != report.candidate_id.body_id:
                raise ValidationError(_("The investigator must belong to the body."))

    def write(self, vals):
        if "candidate_id" in vals and not self.env.su:
            raise AccessError(_("A report does not change file."))
        return super().write(vals)

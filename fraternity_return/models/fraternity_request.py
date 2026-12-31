import logging

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

from .exchange_document import field

_logger = logging.getLogger(__name__)

CLOSED = ("granted", "refused", "cancelled")

# Field of the origin -> kind of request.
ORIGINS = {
    "candidate_id": "registration",
    "movement_id": "movement",
    "entry_request_id": "entry",
    "award_id": "dispensation",
}


class FraternityRequest(models.Model):
    """Something that a body asks its superior one to authorize.

    It carries what is needed to decide, so that the superior body does not
    have to open the file of the candidate or of the member. When it is
    granted, what was waiting for it goes on by itself.

    It has no chatter: both bodies would read the notes of the other.
    """

    _name = "fraternity.request"
    _description = "Request to the Superior Body"
    _inherit = ["fraternity.uuid.mixin", "fraternity.exchange.document"]
    _order = "id desc"
    _exchange_type = "request"

    name = fields.Char(string="Reference", readonly=True, copy=False)
    body_id = fields.Many2one(
        "fraternity.body",
        required=True,
        ondelete="restrict",
        index=True,
        default=lambda self: self.env["fraternity.body"].search([("company_id", "=", self.env.company.id)], order="id", limit=1),
    )
    company_id = fields.Many2one(related="body_id.company_id", store=True, index=True)
    order_id = fields.Many2one(related="body_id.order_id", store=True)
    kind = fields.Selection(
        [
            ("registration", "Registration of a candidate"),
            ("movement", "Authorization of a movement"),
            ("entry", "Entry of somebody from another body"),
            ("dispensation", "Dispensation for a degree"),
            ("date_place", "Change of date or place"),
            ("duplicate", "Duplicate of a document"),
            ("other", "Other"),
        ],
        required=True,
        default="other",
        index=True,
    )
    candidate_id = fields.Many2one("fraternity.candidate", ondelete="cascade", index=True, copy=False)
    movement_id = fields.Many2one("fraternity.movement", ondelete="cascade", index=True, copy=False)
    entry_request_id = fields.Many2one("fraternity.entry.request", ondelete="cascade", index=True, copy=False)
    award_id = fields.Many2one("fraternity.degree.award", string="Degree Proposed", ondelete="cascade", index=True, copy=False)
    blocked = fields.Boolean(compute="_compute_blocked", store=True, compute_sudo=True)

    # Enough to decide. Taken from the origin until the request is sent.
    subject_name = fields.Char(string="Person")
    subject_number = fields.Char(string="Member Number")
    subject_uuid = fields.Char(readonly=True, copy=False)
    birth_date = fields.Date()
    nationality_id = fields.Many2one("res.country")
    degree_id = fields.Many2one("fraternity.degree", ondelete="restrict", domain="[('order_id', '=', order_id)]")
    movement_type_id = fields.Many2one("fraternity.movement.type", ondelete="restrict", string="Type of Movement")
    date = fields.Date(string="Planned Date", help="Of the ceremony, or from which the movement is valid.")
    details = fields.Text(readonly=True, help="What the system knows, for example the requirements that are not met.")
    reason = fields.Text(help="Written for the superior body, which reads it.")
    deadline = fields.Date(
        string="Answer Needed By", required=True, default=lambda self: fields.Date.context_today(self) + relativedelta(days=30)
    )

    superior_body_id = fields.Many2one("fraternity.body", string="Asked To", readonly=True, copy=False, ondelete="restrict")
    superior_company_id = fields.Many2one(related="superior_body_id.company_id", string="Company Asked", store=True, index=True)
    intermediate_body_id = fields.Many2one(
        "fraternity.body", string="Passes Through", readonly=True, copy=False, ondelete="restrict"
    )
    intermediate_company_id = fields.Many2one(
        related="intermediate_body_id.company_id", string="Company It Passes Through", store=True, index=True
    )
    intermediate_state = fields.Selection(
        [("pending", "Pending"), ("favourable", "Favourable"), ("unfavourable", "Unfavourable")],
        string="Opinion",
        readonly=True,
        copy=False,
    )
    intermediate_note = fields.Text(string="Reason of the Opinion", readonly=True, copy=False)

    state = fields.Selection(
        [
            ("draft", "Draft"),
            ("sent", "Sent"),
            ("informed", "With an opinion"),
            ("granted", "Granted"),
            ("refused", "Refused"),
            ("cancelled", "Cancelled"),
        ],
        required=True,
        default="draft",
        readonly=True,
        copy=False,
        index=True,
    )
    sent_date = fields.Datetime(string="Sent On", readonly=True, copy=False)
    answer = fields.Text(readonly=True, copy=False)
    answer_ref = fields.Char(string="Reference of the Answer", readonly=True, copy=False)
    answer_date = fields.Date(string="Answered On", readonly=True, copy=False)
    answered_by_id = fields.Many2one("res.users", string="Answered By", readonly=True, copy=False)
    number_given = fields.Char(string="Member Number Given", readonly=True, copy=False)

    overdue = fields.Boolean(compute="_compute_overdue", search="_search_overdue")
    can_answer = fields.Boolean(compute="_compute_can_answer")
    can_inform = fields.Boolean(compute="_compute_can_answer")
    needs_number = fields.Boolean(compute="_compute_needs_number", compute_sudo=True)

    _protected_fields = {
        "name",
        "subject_uuid",
        "details",
        "superior_body_id",
        "intermediate_body_id",
        "intermediate_state",
        "intermediate_note",
        "state",
        "sent_date",
        "answer",
        "answer_ref",
        "answer_date",
        "answered_by_id",
        "number_given",
    }

    @api.depends("candidate_id.blocked", "movement_id.blocked", "entry_request_id.blocked", "award_id.blocked")
    def _compute_blocked(self):
        for request in self:
            request.blocked = any(request[origin].blocked for origin in ORIGINS)

    @api.depends("name", "kind")
    def _compute_display_name(self):
        labels = dict(self._fields["kind"]._description_selection(self.env))
        for request in self:
            request.display_name = " · ".join(part for part in (request.name, labels.get(request.kind)) if part)

    @api.depends("state", "deadline")
    def _compute_overdue(self):
        today = fields.Date.context_today(self)
        for request in self:
            request.overdue = request.state in ("sent", "informed") and bool(request.deadline) and request.deadline < today

    def _search_overdue(self, operator, value):
        if operator != "in":
            return NotImplemented
        return [("state", "in", ("sent", "informed")), ("deadline", "<", fields.Date.context_today(self))]

    @api.depends("state", "intermediate_state", "deadline")
    @api.depends_context("uid", "allowed_company_ids")
    def _compute_can_answer(self):
        """For the buttons. What decides are the checks of the methods."""
        for request in self:
            request.can_answer = request._is_ready_to_answer() and request._is_allowed("_check_can_answer")
            request.can_inform = request.state == "sent" and request._is_allowed("_check_can_inform")

    def _is_allowed(self, check):
        try:
            getattr(self, check)()
        except AccessError:
            return False
        return True

    @api.depends("kind", "body_id")
    def _compute_needs_number(self):
        for request in self:
            request.needs_number = bool(request.body_id) and request._must_type_number()

    # Writing ---------------------------------------------------------------

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su and any(self._protected_fields & vals.keys() for vals in vals_list):
            raise AccessError(_("A request advances with its buttons."))
        requests = super().create(self._with_protected_defaults(vals_list, self._protected_fields))
        for request in requests:
            # sudo: the reference and the summary are not typed.
            own = request.sudo()
            values = {} if own.name else {"name": own.body_id._next_reference("fraternity.request", "S")}
            if own.state == "draft":
                values.update(own._prepare_route(), **own._prepare_summary())
            own.write(values)
        return requests

    def write(self, vals):
        if not self.env.su:
            if self._protected_fields & vals.keys():
                raise AccessError(_("A request advances with its buttons."))
            if self.filtered(lambda r: r.state != "draft"):
                raise UserError(_("A request that has been sent is not edited: cancel it and open another."))
            if "body_id" in vals:
                raise UserError(_("A request does not change body: delete it and open another."))
        result = super().write(vals)
        if not self.env.su and {*ORIGINS, "kind"} & vals.keys():
            for request in self.sudo():
                super(FraternityRequest, request).write(request._prepare_summary())
        return result

    @api.ondelete(at_uninstall=False)
    def _unlink_except_sent(self):
        if not self.env.su and self.filtered(lambda r: r.state != "draft"):
            raise UserError(_("A request that has been sent is part of the history: cancel it."))

    @api.constrains("body_id", "kind", *ORIGINS)
    def _check_origin(self):
        for request in self.sudo():
            origins = [name for name in ORIGINS if request[name]]
            if len(origins) > 1 or (origins and ORIGINS[origins[0]] != request.kind):
                raise ValidationError(_("A request is about one thing only, of its same kind."))
            if origins and request[origins[0]].body_id != request.body_id:
                raise ValidationError(_("What is asked for belongs to another body."))

    def _get_origin(self):
        self.ensure_one()
        return next((self[name] for name in ORIGINS if self[name]), None)

    def _prepare_route(self):
        """Whom it is asked to, as the tree of bodies is today."""
        self.ensure_one()
        superior, intermediate = self.body_id._get_authority()
        return {
            "superior_body_id": superior.id,
            "intermediate_body_id": intermediate.id,
            "intermediate_state": "pending" if intermediate else False,
        }

    def _prepare_summary(self):
        """What the superior body reads, taken from what waits for the answer."""
        self.ensure_one()
        if self.candidate_id:
            candidate = self.candidate_id
            return {
                "subject_name": candidate.name,
                "subject_uuid": candidate.uuid,
                "birth_date": candidate.birth_date,
                "nationality_id": candidate.nationality_id.id,
                "degree_id": candidate.admission_degree_id.id,
                "date": candidate.admission_date or self.date,
                "movement_type_id": self.env["fraternity.movement.type"]._find("admission", self.order_id).id,
            }
        if self.movement_id:
            movement = self.movement_id
            return {
                "subject_name": movement.member_id.name,
                "subject_number": movement.membership_id.number,
                "subject_uuid": movement.member_id.uuid,
                "movement_type_id": movement.type_id.id,
                "date": movement.date_effective,
            }
        if self.entry_request_id:
            entry = self.entry_request_id
            return {
                "subject_name": entry.name,
                "subject_number": entry.number,
                "movement_type_id": entry.type_id.id,
                "date": entry.date_joined,
            }
        if self.award_id:
            award = self.award_id
            return {
                "subject_name": award.member_id.name,
                "subject_number": award.membership_id.number,
                "subject_uuid": award.member_id.uuid,
                "degree_id": award.degree_id.id,
                "date": award.date,
                "details": award.unmet_requirements or self.details,
            }
        return {}

    # Steps of the body -----------------------------------------------------

    @api.model
    def _open_for(self, origin, send=False, **values):
        """Request about ``origin``, the one already open if there is one.

        sudo: whoever calls it has checked the access to ``origin``.
        """
        name = next(key for key in ORIGINS if self._fields[key].comodel_name == origin._name)
        Request = self.env["fraternity.request"].sudo()
        request = Request.search([(name, "=", origin.id), ("state", "not in", CLOSED)], limit=1)
        if not request:
            request = Request.create({name: origin.id, "kind": ORIGINS[name], "body_id": origin.sudo().body_id.id, **values})
        if send and request.state == "draft":
            request.action_send()
        return request.with_env(self.env)

    def _get_problems(self):
        """Reasons why the request cannot be sent, in plain words."""
        self.ensure_one()
        problems = []
        if not self.superior_body_id:
            problems.append(_("The body does not depend on any superior one in this system."))
        if self.kind in ORIGINS.values() and not self._get_origin():
            problems.append(_("Choose what the request is about."))
        if self.candidate_id and self.candidate_id.state != "accepted":
            problems.append(_("The candidate must be accepted by the ballot first."))
        if self.award_id and self.award_id.state not in ("draft", "approved"):
            problems.append(_("The dispensation is asked for before the degree is received."))
        if not self._get_origin() and not self.reason:
            problems.append(_("Write what you ask for."))
        if self.deadline < fields.Date.context_today(self):
            # From that day the opinion of the body in the middle is not waited for.
            problems.append(_("The answer is needed by a day that has already passed: write another one."))
        return problems

    def action_send(self):
        self.check_access("write")
        for request in self.sudo():
            if request.state != "draft":
                raise UserError(_("The request has already been sent."))
            request.write({**request._prepare_route(), **request._prepare_summary()})
            problems = request._get_problems()
            if problems:
                raise ValidationError("\n".join(problems))
            request.write({"state": "sent", "sent_date": fields.Datetime.now()})
            request._notify_next()
            request._after_send()
        return True

    def _notify_next(self):
        for request in self:
            waiting = request.state == "sent" and request.intermediate_body_id
            (waiting or request.superior_body_id)._notify_role("secretary", _("A request waits for an answer."))

    def _after_send(self):
        """Hook: take the request to another system."""

    def action_cancel(self):
        """The body no longer needs it."""
        self.check_access("write")
        if self.filtered(lambda r: r.state in ("draft", *CLOSED)):
            raise UserError(_("Only a request without an answer can be cancelled."))
        self.sudo()._cancel()
        return True

    def _cancel(self):
        self.write({"state": "cancelled"})
        self._after_cancel()

    def _after_cancel(self):
        """Hook: tell the other system."""

    def _close_origin(self):
        """What waited for these requests is over: they are not needed."""
        self.filtered(lambda r: r.state == "draft").unlink()
        self.exists().filtered(lambda r: r.state not in CLOSED)._cancel()

    # Answer ------------------------------------------------------------------

    def _check_officer_of(self, companies, message):
        user = self.env.user
        officer = user.has_group("fraternity.group_secretary") or user.has_group("fraternity.group_presiding")
        if not self.env.su and (not officer or not companies or companies - self.env.companies):
            raise AccessError(message)

    def _check_can_answer(self):
        """Hook: who decides in the superior body."""
        self._check_officer_of(self.sudo().superior_company_id, _("Only the superior body answers a request."))

    def _check_can_inform(self):
        self._check_officer_of(
            self.sudo().intermediate_company_id, _("Only the body that the request passes through gives an opinion.")
        )

    def _is_ready_to_answer(self):
        """The opinion comes first, unless the time for it has passed."""
        self.ensure_one()
        return self.state == "informed" or (
            self.state == "sent" and (self.intermediate_state != "pending" or self.overdue)
        )

    def _inform(self, favourable, note=None):
        for request in self.sudo():
            if request.state != "sent" or request.intermediate_state != "pending":
                raise UserError(_("The request does not wait for an opinion."))
            if not favourable and not note:
                raise UserError(_("Write the reason of the opinion."))
            request.write(
                {
                    "intermediate_state": "favourable" if favourable else "unfavourable",
                    "intermediate_note": note,
                    "state": "informed",
                }
            )
            request._notify_next()

    def _raise_if_not_ready(self):
        for request in self:
            if request.state not in ("sent", "informed"):
                raise UserError(_("The request does not wait for an answer."))
            if not request._is_ready_to_answer():
                raise UserError(_("The request waits for the opinion of %s.", request.intermediate_body_id.display_name))

    def _get_numbering_body(self):
        return self.body_id.sudo()._get_numbering_body()

    def _must_type_number(self):
        """The jurisdiction gives the numbers, and does it by hand."""
        self.ensure_one()
        numbering = self._get_numbering_body()
        return self.kind == "registration" and numbering != self.body_id and numbering.member_number_mode != "auto"

    def _prepare_number(self, number):
        """Number that goes with the answer: the one given, or the next one."""
        self.ensure_one()
        number = (number or "").strip()
        if number:
            self._check_number_free(number)
            return number
        if self._must_type_number():
            raise UserError(_("Write the member number that the candidate receives."))
        numbering = self._get_numbering_body()
        if self.kind not in ("registration", "entry") or self.subject_number or numbering.member_number_mode != "auto":
            return False
        return self.body_id._next_member_number()

    def _check_number_free(self, number):
        """Nobody of the jurisdiction has it, and nobody is about to."""
        if self.body_id.type_id.number_policy == "body":
            return
        root = self.body_id._get_root()
        order = self.body_id.order_id
        members = self.env["fraternity.standing"].search([("order_id", "=", order.id), ("number", "=", number)]).member_id
        used = members.with_context(active_test=False).membership_ids.filtered(lambda m: m.order_id == order).body_id
        # An admitted candidate is a member, already counted above.
        used |= self.env["fraternity.candidate"].search([("number", "=", number), ("state", "=", "accepted"), ("id", "!=", self.candidate_id.id)]).body_id
        used |= self.search([("number_given", "=", number), ("id", "!=", self.id)]).body_id
        if any(body._get_root() == root for body in used):
            raise ValidationError(_("The member number %s is already in use.", number))

    def _grant(self, reference=None, values=None):
        """The superior body agrees. Whoever calls it has checked who answers.

        :param reference: of its letter; by default, that of the request.
        :param values: ``number`` for the member, and ``note``.
        """
        values = values or {}
        for request in self.sudo():
            request._raise_if_not_ready()
            request.write(
                {
                    **request._prepare_answer(values.get("note"), values.get("date")),
                    "state": "granted",
                    "answer_ref": (reference or "").strip() or request.name,
                    "number_given": request._prepare_number(values.get("number")),
                }
            )
            request._complete_origin()
            request._notify_answer()
            request._after_answer()

    def _refuse(self, reason):
        for request in self.sudo():
            request._raise_if_not_ready()
            if not (reason or "").strip():
                raise UserError(_("Write the reason: the body that asked reads it."))
            request.write({**request._prepare_answer(reason), "state": "refused"})
            request._refuse_origin()
            request._notify_answer()
            request._after_answer()

    def _prepare_answer(self, note, date=None):
        return {
            "answer": note,
            "answer_date": date or fields.Date.context_today(self),
            "answered_by_id": self.env.uid,
        }

    def _notify_answer(self):
        for request in self:
            request.body_id._notify_role("secretary", _("A request has an answer."))

    def _after_answer(self):
        """Hook: take the answer to another system, issue a document."""

    def _complete_origin(self):
        """What waited for the answer goes on with it."""
        self.ensure_one()
        origin = self._get_origin()
        if not origin:
            return
        origin = origin.with_company(self.company_id)
        try:
            with self.env.cr.savepoint():
                origin._receive_authorization(self)
            with self.env.cr.savepoint():
                origin._go_on()
        except (UserError, AccessError) as error:
            # A debt or a later movement: the answer is kept, and the secretary
            # finishes by hand once he has solved it.
            _logger.info("Request %s granted, and its origin could not go on: %s", self.id, error)
            self.body_id._notify_role("secretary", _("An authorization has arrived, but it could not be recorded: open it and record it."))

    def _refuse_origin(self):
        self.ensure_one()
        origin = self._get_origin()
        if origin:
            origin._receive_refusal(self)

    def _open_answer(self, decision):
        self.ensure_one()
        self.check_access("read")
        return {
            "type": "ir.actions.act_window",
            "name": dict(self.env["fraternity.request.answer.wizard"]._fields["decision"]._description_selection(self.env))[decision],
            "res_model": "fraternity.request.answer.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {"default_request_id": self.id, "default_decision": decision},
        }

    def action_grant(self):
        return self._open_answer("grant")

    def action_refuse(self):
        return self._open_answer("refuse")

    def action_favourable(self):
        return self._open_answer("favourable")

    def action_unfavourable(self):
        return self._open_answer("unfavourable")

    @api.autovacuum
    def _gc_closed(self):
        """What was refused is kept as long as a rejected candidate.

        Of what was granted stays who it was about and the answer: the rest is
        in the file of the member, if he entered.
        """
        today = fields.Date.today()
        closed = self.sudo().search([("state", "in", CLOSED)]).filtered(
            lambda r: (r.answer_date or r.write_date.date()) + relativedelta(months=r.body_id._get_root().rejected_months) <= today
        )
        granted = closed.filtered(lambda r: r.state == "granted" and (r.birth_date or r.nationality_id or r.details or r.reason))
        granted.write({"birth_date": False, "nationality_id": False, "details": False, "reason": False})
        closed.filtered(lambda r: r.state != "granted").unlink()

    # Exchange --------------------------------------------------------------

    @api.model
    def _exchange_fields(self):
        kinds = [value for value, _label in self._fields["kind"].selection]
        return {
            "uuid": field(_("Identifier"), "uuid", required=True),
            "reference": field(_("Reference"), required=True),
            "kind": field(_("Kind"), "code", required=True, choices=kinds),
            "subject_uuid": field(_("Identifier of the person"), "uuid"),
            "subject_name": field(_("Name of the person")),
            "subject_number": field(_("Member number")),
            "birth_date": field(_("Birth date"), "date"),
            "nationality": field(_("Nationality"), "code"),
            "degree": field(_("Degree"), "code"),
            "movement_type": field(_("Movement"), "code"),
            "date": field(_("Planned date"), "date"),
            "details": field(_("Details"), "text", max=4000),
            "reason": field(_("Reason written for the superior body"), "text", max=4000),
            "deadline": field(_("Answer needed by"), "date", required=True),
            "sent_date": field(_("Sent on"), "datetime", required=True),
        }

    def _to_payload(self):
        self.ensure_one()
        date = self._exchange_date
        return {
            "uuid": self.uuid,
            "reference": self.name,
            "kind": self.kind,
            "subject_uuid": self.subject_uuid or None,
            "subject_name": self.subject_name or None,
            "subject_number": self.subject_number or None,
            "birth_date": date(self.birth_date),
            "nationality": self.nationality_id.code or None,
            "degree": self._exchange_key(self.degree_id),
            "movement_type": self._exchange_key(self.movement_type_id),
            "date": date(self.date),
            "details": self.details or None,
            "reason": self.reason or None,
            "deadline": date(self.deadline),
            "sent_date": fields.Datetime.to_string(self.sent_date),
        }

    @api.model
    def _from_payload(self, payload, body):
        """The request of a body that keeps its register in another system."""
        Request = self.sudo()
        known = Request.search([("uuid", "=", payload["uuid"])])
        if known:
            if known.body_id != body:
                raise ValidationError(_("The identifier is already in use."))
            return known
        request = Request.create(
            {
                "uuid": payload["uuid"],
                "name": payload["reference"],
                "body_id": body.id,
                "kind": payload["kind"],
                "subject_uuid": payload.get("subject_uuid"),
                "subject_name": payload.get("subject_name"),
                "subject_number": payload.get("subject_number"),
                "birth_date": payload.get("birth_date"),
                "nationality_id": self.env["res.country"].search([("code", "=", payload.get("nationality"))], limit=1).id
                if payload.get("nationality")
                else False,
                "degree_id": self._exchange_find("fraternity.degree", payload.get("degree"), body.order_id).id,
                "movement_type_id": self._exchange_find("fraternity.movement.type", payload.get("movement_type"), body.order_id).id,
                "date": payload.get("date"),
                "details": payload.get("details"),
                "reason": payload.get("reason"),
                "deadline": payload["deadline"],
                "sent_date": payload["sent_date"],
                "state": "sent",
            }
        )
        request.write(request._prepare_route())
        if not request.superior_body_id:
            raise ValidationError(_("The body does not depend on any superior one in this system."))
        request._notify_next()
        return request

    @api.model
    def _from_cancellation(self, payload, body):
        request = self.sudo().search([("uuid", "=", payload["uuid"]), ("body_id", "=", body.id)])
        if request.state in ("sent", "informed"):
            request.write({"state": "cancelled", "birth_date": False, "nationality_id": False, "details": False, "reason": False})
        return request

    @api.model
    def _exchange_answer_fields(self):
        return {
            "uuid": field(_("Identifier"), "uuid", required=True),
            "state": field(_("Answer"), "code", required=True, choices=["granted", "refused"]),
            "reference": field(_("Reference of the answer")),
            "date": field(_("Date of the answer"), "date", required=True),
            "note": field(_("Text of the answer"), "text", max=4000),
            "number": field(_("Member number given")),
        }

    def _to_answer(self):
        self.ensure_one()
        return {
            "uuid": self.uuid,
            "state": self.state,
            "reference": self.answer_ref or None,
            "date": self._exchange_date(self.answer_date),
            "note": self.answer or None,
            "number": self.number_given or None,
        }

    @api.model
    def _from_answer(self, payload, body):
        """The answer of the superior body to a request of ``body``."""
        request = self.sudo().search([("uuid", "=", payload["uuid"]), ("body_id", "=", body.id)])
        if not request:
            raise ValidationError(_("The answer is about a request that does not exist."))
        if request.state not in ("sent", "informed"):
            return request
        if request.intermediate_state == "pending":
            request.state = "informed"  # the other system has already asked for the opinion
        if payload["state"] == "granted":
            values = {"number": payload.get("number"), "note": payload.get("note"), "date": payload["date"]}
            request._grant(payload.get("reference"), values)
        else:
            request._refuse(payload.get("note") or _("Without a reason."))
        return request

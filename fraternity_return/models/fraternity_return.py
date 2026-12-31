import uuid
from collections import Counter

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

from .exchange_document import field

MEMBER_STATES = ("active", "leave", "suspended")
# Kinds of line of each type of return.
KINDS = {"movements": ("movement", "degree"), "officers": ("officer",), "annual": ("count", "member")}


class FraternityReturn(models.Model):
    """What a body declares to its superior one, approved by who presides it.

    It fills itself from the register, and is accepted or returned whole. What
    has been accepted never changes: a mistake found later is declared in
    another return, a rectification, that points to the first one.
    """

    _name = "fraternity.return"
    _description = "Return to the Superior Body"
    _inherit = ["fraternity.uuid.mixin", "fraternity.exchange.document"]
    _order = "date_to desc, id desc"
    _exchange_type = "return"

    name = fields.Char(string="Reference", readonly=True, copy=False)
    type = fields.Selection(
        [("movements", "Movements"), ("officers", "Officers"), ("annual", "Annual return")],
        required=True,
        default="movements",
        index=True,
    )
    body_id = fields.Many2one(
        "fraternity.body",
        required=True,
        ondelete="restrict",
        index=True,
        default=lambda self: self.env["fraternity.body"].search([("company_id", "=", self.env.company.id)], order="id", limit=1),
    )
    company_id = fields.Many2one(related="body_id.company_id", store=True, index=True)
    order_id = fields.Many2one(related="body_id.order_id", store=True)
    date_from = fields.Date(string="From", required=True, default=lambda self: fields.Date.context_today(self).replace(day=1))
    date_to = fields.Date(string="To", required=True, default=fields.Date.context_today)
    series = fields.Char(
        default=lambda self: str(uuid.uuid4()), required=True, readonly=True, copy=False, index=True, help="Shared by all its revisions."
    )
    revision = fields.Integer(default=1, readonly=True, copy=False)
    previous_revision_id = fields.Many2one("fraternity.return", string="Corrects", readonly=True, copy=False, ondelete="restrict", index=True)
    rectifies_id = fields.Many2one(
        "fraternity.return", string="Rectifies", readonly=True, copy=False, ondelete="restrict", index=True, help="Accepted return in which a mistake was found later."
    )
    note = fields.Text(string="Message for the Superior Body")
    line_ids = fields.One2many("fraternity.return.line", "return_id", string="Lines")
    line_count = fields.Integer(compute="_compute_line_count")
    state = fields.Selection(
        [
            ("draft", "Draft"),
            ("approved", "Approved"),
            ("sent", "Sent"),
            ("accepted", "Accepted"),
            ("returned", "Returned"),
            ("rectified", "Rectified later"),
        ],
        required=True,
        default="draft",
        readonly=True,
        copy=False,
        index=True,
    )
    collected_date = fields.Datetime(string="Filled On", readonly=True, copy=False)
    approved_by_id = fields.Many2one("res.users", string="Approved By", readonly=True, copy=False)
    approved_by_name = fields.Char(string="Signed By", readonly=True, copy=False)
    approved_date = fields.Datetime(string="Approved On", readonly=True, copy=False)
    superior_body_id = fields.Many2one("fraternity.body", string="Declared To", readonly=True, copy=False, ondelete="restrict")
    superior_company_id = fields.Many2one(related="superior_body_id.company_id", string="Company It Is Declared To", store=True, index=True)
    sent_date = fields.Datetime(string="Sent On", readonly=True, copy=False)
    answer = fields.Text(string="Answer", readonly=True, copy=False)
    answer_date = fields.Date(string="Answered On", readonly=True, copy=False)
    answered_by_id = fields.Many2one("res.users", string="Answered By", readonly=True, copy=False)
    can_answer = fields.Boolean(compute="_compute_can_answer")
    is_corrected = fields.Boolean(compute="_compute_is_corrected", compute_sudo=True)

    _series_revision_uniq = models.Constraint("UNIQUE(series, revision)", "This revision of the return already exists.")
    _dates_ok = models.Constraint("CHECK(date_from <= date_to)", "The period ends before it starts.")

    _protected_fields = {
        "name",
        "series",
        "revision",
        "previous_revision_id",
        "rectifies_id",
        "state",
        "collected_date",
        "approved_by_id",
        "approved_by_name",
        "approved_date",
        "superior_body_id",
        "sent_date",
        "answer",
        "answer_date",
        "answered_by_id",
        "line_ids",
    }

    @api.depends("name", "type", "revision")
    def _compute_display_name(self):
        labels = dict(self._fields["type"]._description_selection(self.env))
        for record in self:
            revision = _("revision %s", record.revision) if record.revision > 1 else False
            record.display_name = " · ".join(part for part in (record.name, labels.get(record.type), revision) if part)

    @api.depends("line_ids")
    def _compute_line_count(self):
        counts = dict(self.env["fraternity.return.line"]._read_group([("return_id", "in", self.ids)], ["return_id"], ["__count"]))
        for record in self:
            record.line_count = counts.get(record, 0)

    @api.depends("state")
    @api.depends_context("uid", "allowed_company_ids")
    def _compute_can_answer(self):
        for record in self:
            try:
                record._check_can_answer()
                record.can_answer = record.state == "sent"
            except AccessError:
                record.can_answer = False

    def _compute_is_corrected(self):
        following = self.search([("previous_revision_id", "in", self.ids)]).previous_revision_id
        for record in self:
            record.is_corrected = record in following

    # Writing ---------------------------------------------------------------

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su and any(self._protected_fields & vals.keys() for vals in vals_list):
            raise AccessError(_("A return advances with its buttons."))
        returns = super().create(self._with_protected_defaults(vals_list, self._protected_fields - {"line_ids"}))
        for record in returns.sudo().filtered(lambda r: not r.name):
            record.name = record.body_id._next_reference("fraternity.return", "R")
        return returns

    def write(self, vals):
        if not self.env.su:
            if self._protected_fields & vals.keys():
                raise AccessError(_("A return advances with its buttons."))
            if self.filtered(lambda r: r.state != "draft"):
                raise UserError(_("Only a draft return can be edited."))
            if {"body_id", "type"} & vals.keys():
                raise UserError(_("A return does not change body or type: delete it and open another."))
        result = super().write(vals)
        if not self.env.su and {"date_from", "date_to"} & vals.keys():
            # The lines were those of another period.
            self.sudo().line_ids.unlink()
            self.sudo().collected_date = False
        return result

    @api.ondelete(at_uninstall=False)
    def _unlink_except_sent(self):
        if not self.env.su and self.filtered(lambda r: r.state != "draft"):
            raise UserError(_("A return that has been approved or sent is not deleted."))

    # Lines -----------------------------------------------------------------

    def action_collect(self):
        self.check_access("write")
        if self.filtered(lambda r: r.state != "draft"):
            raise UserError(_("Only a draft return can be filled in."))
        self._collect_lines()
        return True

    def _collect_lines(self):
        """Fill the return from the register. Nobody types a line.

        sudo: the lines have no permission to write. Each return takes only
        the data of its own body.
        """
        Line = self.env["fraternity.return.line"].sudo()
        for record in self.sudo():
            record.line_ids.unlink()
            vals_list = getattr(record, f"_collect_{record.type}")()
            Line.create([{"return_id": record.id, "sequence": index, **vals} for index, vals in enumerate(vals_list, start=1)])
            record.collected_date = fields.Datetime.now()

    def _get_declared(self, name):
        """Lines about a ``name`` in the other returns of the body.

        The same fact is not declared twice, unless the return came back.
        """
        self.ensure_one()
        return self.env["fraternity.return.line"].sudo().search(
            [("body_id", "=", self.body_id.id), ("return_id.state", "!=", "returned"), ("return_id", "!=", self.id), (name, "!=", False)]
        )

    def _collect_movements(self):
        """Movements and degrees recorded and not declared yet, whatever their date.

        One recorded late would otherwise never be declared.
        """
        self.ensure_one()
        body = [("company_id", "=", self.company_id.id), ("body_id", "=", self.body_id.id)]
        declared = self._get_declared("movement_id").movement_id
        movements = self.env["fraternity.movement"].search(
            [*body, ("state", "=", "done"), ("date_effective", "<=", self.date_to), ("id", "not in", declared.ids)],
            order="date_effective, id",
        )
        # A movement cancelled before it was declared never existed outside.
        movements = movements.filtered(lambda m: not m.reverses_id or m.reverses_id in declared)
        vals_list = [{"kind": "movement", "movement_id": m.id, "data": self._snapshot_movement(m)} for m in movements]
        lines = self._get_declared("award_id")
        withdrawn = lines.filtered(lambda line: line.data.get("cancelled")).award_id
        awards = self.env["fraternity.degree.award"].search(
            [*body, ("state", "=", "done"), ("date", "<=", self.date_to), ("id", "not in", (lines.award_id - withdrawn).ids)], order="date, id"
        )
        awards |= (lines.award_id - withdrawn).filtered(lambda a: a.state == "cancelled")
        return vals_list + [{"kind": "degree", "award_id": a.id, "data": self._snapshot_award(a)} for a in awards]

    def _collect_officers(self):
        terms = self.env["fraternity.office.term"].search(
            [("body_id", "=", self.body_id.id), ("state", "in", ("active", "ended")), ("date_start", "<=", self.date_to)],
            order="office_sequence, date_start desc, id",
        ).filtered(lambda t: not t.date_end or t.date_end > self.date_to)
        return [{"kind": "officer", "term_id": t.id, "data": self._snapshot_term(t)} for t in terms]

    def _collect_annual(self):
        """How many there are of each category, and who the members are."""
        memberships = self.env["fraternity.membership"].with_context(active_test=False).search(
            [("body_id", "=", self.body_id.id), ("blocked", "=", False)], order="member_name, id"
        )
        counts, members = Counter(), []
        for membership in memberships:
            fold = membership._fold(self.date_to)
            if fold["state"] in MEMBER_STATES:
                category = membership.kind if fold["state"] == "active" else fold["state"]
                counts[category] += 1
                members.append(
                    {"kind": "member", "membership_id": membership.id, "data": self._snapshot_membership(membership, fold)}
                )
        for movement in self.env["fraternity.movement"].search(
            [
                ("body_id", "=", self.body_id.id),
                ("state", "=", "done"),
                ("initial_load", "=", False),
                ("date_effective", ">=", self.date_from),
                ("date_effective", "<=", self.date_to),
            ]
        ):
            category = {"admission": "admitted", "affiliation": "joined", "transfer_in": "joined", "reinstatement": "joined", "death": "deceased"}.get(movement.kind)
            if not category and movement.type_id.membership_state == "ended":
                category = "left"
            if category:
                counts[category] += 1
        categories = [value for value, _label in self.env["fraternity.return.line"]._get_categories()]
        return [
            {"kind": "count", "data": {"category": category, "count": counts[category]}} for category in categories
        ] + members

    def _snapshot_member(self, membership):
        return {
            "membership_uuid": membership.uuid,
            "member_uuid": membership.member_id.uuid,
            "member_number": membership.number or None,
            "member_name": membership.member_id.name,
        }

    def _snapshot_movement(self, movement):
        date = self._exchange_date
        return {
            "uuid": movement.uuid,
            **self._snapshot_member(movement.membership_id),
            "membership_kind": movement.membership_id.kind,
            "type": self._exchange_key(movement.type_id),
            "date": date(movement.date_effective),
            "date_end": date(movement.date_end),
            "authorization": movement.authorization_ref or None,
            "reverses": movement.reverses_id.uuid or None,
        }

    def _snapshot_award(self, award):
        return {
            "uuid": award.uuid,
            **self._snapshot_member(award.membership_id),
            "degree": self._exchange_key(award.degree_id),
            "date": self._exchange_date(award.date),
            "dispensation": award.dispensation_ref or None,
            "initial_load": award.initial_load,
            "cancelled": award.state == "cancelled",
        }

    def _snapshot_term(self, term):
        date = self._exchange_date
        return {
            "uuid": term.uuid,
            **self._snapshot_member(term.membership_id),
            "office": self._exchange_key(term.office_id),
            "date": date(term.date_start),
            "date_end": date(term.date_planned_end),
        }

    def _snapshot_membership(self, membership, fold):
        awards = membership.member_id.award_ids.filtered(
            lambda a: a.state == "done" and a.date <= self.date_to and a.order_id == self.order_id and a.degree_id.track_id.is_main
        )
        return {
            **self._snapshot_member(membership),
            "membership_kind": membership.kind,
            "state": fold["state"],
            "degree": self._exchange_key(awards.degree_id.sorted("sequence")[-1:]),
            "date": self._exchange_date(fold["start"]),
        }

    # Steps of the body -----------------------------------------------------

    def _get_problems(self):
        self.ensure_one()
        problems = []
        if not self.collected_date:
            problems.append(_("Fill in the return first."))
        elif not self.line_ids:
            problems.append(_("There is nothing to declare in this period."))
        if not self.body_id._get_authority()[0]:
            problems.append(_("The body does not depend on any superior one in this system."))
        if self.type == "annual" and self.body_id._must_report_movements():
            # The annual return only confirms what has been accepted.
            waiting = self._collect_movements() or self.search_count(
                [("body_id", "=", self.body_id.id), ("type", "=", "movements"), ("state", "not in", ("accepted", "returned", "rectified"))], limit=1
            )
            if waiting:
                problems.append(_("Some movements have not been accepted yet: declare them first, and fill in the annual return again."))
        return problems

    def action_approve(self):
        """Whoever presides the body answers for what is declared."""
        if not (self.env.su or self.env.user.has_group("fraternity.group_presiding")):
            raise AccessError(_("Only the presiding officer approves a return."))
        self.check_access("read")
        self._raise_if_not_mine()
        for record in self.sudo():
            if record.state != "draft":
                raise UserError(_("Only a draft return can be approved."))
            problems = record._get_problems()
            if problems:
                raise ValidationError("\n".join(problems))
            record.write(
                {
                    "state": "approved",
                    "approved_by_id": self.env.uid,
                    "approved_by_name": self.env.user.name,
                    "approved_date": fields.Datetime.now(),
                }
            )
        return True

    def _raise_if_not_mine(self):
        """The superior body reads the return too, and does not press its buttons."""
        if not self.env.su and self.filtered(lambda r: r.company_id not in self.env.companies):
            raise AccessError(_("The return belongs to another body."))

    def action_back_to_draft(self):
        """To correct it: the approval was for what it said."""
        self.check_access("write")
        if self.filtered(lambda r: r.state != "approved"):
            raise UserError(_("Only an approved return that has not been sent goes back to draft."))
        self.sudo().write({"state": "draft", "approved_by_id": False, "approved_by_name": False, "approved_date": False})
        return True

    def action_send(self):
        self.check_access("write")
        for record in self.sudo():
            if record.state != "approved":
                raise UserError(_("The presiding officer must approve the return first."))
            superior = record.body_id._get_authority()[0]
            if not superior:
                raise UserError(_("The body does not depend on any superior one in this system."))
            record.write({"state": "sent", "sent_date": fields.Datetime.now(), "superior_body_id": superior.id})
            superior._notify_role("secretary", _("A return waits for an answer."))
            record._after_send()
        return True

    def _after_send(self):
        """Hook: take the return to another system."""

    def action_correct(self):
        """Open the next revision of a return that came back."""
        self.ensure_one()
        self.check_access("write")
        if self.state != "returned":
            raise UserError(_("Only a returned return is corrected."))
        following = self.search([("previous_revision_id", "=", self.id)], limit=1)
        return self._open(following or self._copy_as({"series": self.series, "revision": self.revision + 1, "previous_revision_id": self.id, "rectifies_id": self.rectifies_id.id}))

    def action_rectify(self):
        """Declare that something in an accepted return was wrong."""
        self.ensure_one()
        self.check_access("write")
        if self.state != "accepted":
            raise UserError(_("Only an accepted return is rectified. One that came back is corrected."))
        following = self.search([("rectifies_id", "=", self.id), ("state", "not in", ("accepted", "returned"))], limit=1)
        return self._open(following or self._copy_as({"rectifies_id": self.id}))

    def _copy_as(self, values):
        # sudo: these references are not typed. The body is that of the return.
        new = self.sudo().create(
            {"type": self.type, "body_id": self.body_id.id, "date_from": self.date_from, "date_to": self.date_to, **values}
        )
        new._collect_lines()
        return new.with_env(self.env)

    def _open(self, record):
        return {"type": "ir.actions.act_window", "res_model": self._name, "view_mode": "form", "res_id": record.id}

    def action_open_lines(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": self.display_name,
            "res_model": "fraternity.return.line",
            "view_mode": "list,form",
            "domain": [("return_id", "=", self.id)],
        }

    # Answer ------------------------------------------------------------------

    def _check_can_answer(self):
        """Hook: who decides in the superior body."""
        user = self.env.user
        officer = user.has_group("fraternity.group_secretary") or user.has_group("fraternity.group_presiding")
        companies = self.sudo().superior_company_id
        if not self.env.su and (not officer or not companies or companies - self.env.companies):
            raise AccessError(_("Only the superior body answers a return."))

    def action_accept(self):
        self.check_access("read")
        self._check_can_answer()
        self._accept()
        return True

    def action_return(self):
        """Give it back whole, with the reason of each line."""
        self.ensure_one()
        self.check_access("read")
        self._check_can_answer()
        return {
            "type": "ir.actions.act_window",
            "name": _("Give Back"),
            "res_model": "fraternity.return.answer.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {"default_return_id": self.id},
        }

    def _accept(self, note=None, date=None):
        """Whoever calls it has checked who answers."""
        for record in self.sudo():
            record._raise_if_answered()
            record.write({**record._prepare_answer(note, date), "state": "accepted"})
            record.line_ids.write({"error": False})
            record.rectifies_id.filtered(lambda r: r.state == "accepted").state = "rectified"
            record._notify_answer()
            record._after_answer()

    def _return(self, reason, errors=None, date=None):
        """:param errors: id of a line -> what is wrong in it."""
        errors = errors or {}
        for record in self.sudo():
            record._raise_if_answered()
            lines = record.line_ids.filtered(lambda line: (errors.get(line.id) or "").strip())
            if not lines and not (reason or "").strip():
                raise UserError(_("Write what is wrong, in general or in each line."))
            texts = {line: errors[line.id].strip() for line in lines}
            record.line_ids.write({"error": False})
            for line, text in texts.items():
                line.error = text
            record.write({**record._prepare_answer(reason, date), "state": "returned"})
            record._notify_answer()
            record._after_answer()

    def _raise_if_answered(self):
        if self.filtered(lambda r: r.state != "sent"):
            raise UserError(_("The return does not wait for an answer."))

    def _prepare_answer(self, note, date=None):
        return {"answer": note, "answer_date": date or fields.Date.context_today(self), "answered_by_id": self.env.uid}

    def _notify_answer(self):
        for record in self:
            record.body_id._notify_role("secretary", _("A return has an answer."))

    def _after_answer(self):
        """Hook: take the answer to another system, update the register."""

    # Exchange ----------------------------------------------------------------

    @api.model
    def _exchange_fields(self):
        """Fields of the document. Each kind of line goes in a list of its own."""
        Line = self.env["fraternity.return.line"]
        types = [value for value, _label in self._fields["type"].selection]
        labels = dict(Line._fields["kind"]._description_selection(self.env))
        return {
            "uuid": field(_("Identifier"), "uuid", required=True),
            "series": field(_("Identifier of the return"), "uuid", required=True),
            "revision": field(_("Revision"), "int", required=True),
            "rectifies": field(_("Return that it rectifies"), "uuid"),
            "reference": field(_("Reference"), required=True),
            "type": field(_("Type"), "code", required=True, choices=types),
            "date_from": field(_("From"), "date", required=True),
            "date_to": field(_("To"), "date", required=True),
            "note": field(_("Message for the superior body"), "text", max=4000),
            "approved_by": field(_("Officer who approved it"), required=True),
            "approved_date": field(_("Approved on"), "datetime", required=True),
            **{kind: field(labels[kind], "list", fields=line_fields) for kind, line_fields in Line._get_snapshot_fields().items()},
        }

    def _to_payload(self):
        self.ensure_one()
        kinds = self.env["fraternity.return.line"]._get_snapshot_fields()
        return {
            "uuid": self.uuid,
            "series": self.series,
            "revision": self.revision,
            "rectifies": self.rectifies_id.uuid or None,
            "reference": self.name,
            "type": self.type,
            "date_from": self._exchange_date(self.date_from),
            "date_to": self._exchange_date(self.date_to),
            "note": self.note or None,
            "approved_by": self.approved_by_name,
            "approved_date": fields.Datetime.to_string(self.approved_date),
            **{kind: self.line_ids.filtered(lambda line, kind=kind: line.kind == kind).mapped("data") for kind in kinds},
        }

    @api.model
    def _from_payload(self, payload, body):
        """The return of a body that keeps its register in another system."""
        Return = self.sudo()
        revisions = Return.search([("series", "=", payload["series"])], order="revision desc")
        if revisions.body_id - body or Return.search_count([("uuid", "=", payload["uuid"]), ("series", "!=", payload["series"])], limit=1):
            raise ValidationError(_("The identifier is already in use."))
        known = revisions.filtered(lambda r: r.revision == payload["revision"])
        if known:
            if known.uuid != payload["uuid"]:
                raise ValidationError(_("This revision has already arrived with another content: send the next one."))
            return known
        last = revisions[:1]
        if last and last.state != "returned":
            raise ValidationError(_("The previous revision has not been given back: it cannot be replaced."))
        if payload["revision"] <= last.revision:
            raise ValidationError(_("The revision %s is older than the last one received.", payload["revision"]))
        rectified = Return.browse()
        if payload.get("rectifies"):
            rectified = Return.search([("uuid", "=", payload["rectifies"]), ("body_id", "=", body.id), ("state", "in", ("accepted", "rectified"))])
            if not rectified:
                raise ValidationError(_("The return that it rectifies does not exist or has not been accepted."))
        superior = body._get_authority()[0]
        if not superior:
            raise ValidationError(_("The body does not depend on any superior one in this system."))
        if payload["date_from"] > payload["date_to"]:
            raise ValidationError(_("The period ends before it starts."))
        Line = self.env["fraternity.return.line"].sudo()
        kinds = Line._get_snapshot_fields()
        if any(payload.get(kind) for kind in kinds if kind not in KINDS[payload["type"]]):
            raise ValidationError(_("The return has lines that are not of its type."))
        record = Return.create(
            {
                "uuid": payload["uuid"],
                "series": payload["series"],
                "revision": payload["revision"],
                "previous_revision_id": last.id,
                "rectifies_id": rectified.id,
                "name": payload["reference"],
                "type": payload["type"],
                "body_id": body.id,
                "date_from": payload["date_from"],
                "date_to": payload["date_to"],
                "note": payload.get("note"),
                "approved_by_name": payload["approved_by"],
                "approved_date": payload["approved_date"],
                "superior_body_id": superior.id,
                "sent_date": fields.Datetime.now(),
                "collected_date": payload["approved_date"],
                "state": "sent",
            }
        )
        vals_list = [
            {"return_id": record.id, "kind": kind, "data": data, **Line._find_links(kind, data, body)}
            for kind in kinds
            for data in payload.get(kind) or ()
        ]
        Line.create([{**vals, "sequence": index} for index, vals in enumerate(vals_list, start=1)])
        superior._notify_role("secretary", _("A return waits for an answer."))
        return record

    @api.model
    def _exchange_answer_fields(self):
        return {
            "uuid": field(_("Identifier"), "uuid", required=True),
            "state": field(_("Answer"), "code", required=True, choices=["accepted", "returned"]),
            "date": field(_("Date of the answer"), "date", required=True),
            "note": field(_("Text of the answer"), "text", max=4000),
            "errors": field(
                _("Lines"),
                "list",
                fields={
                    "line": field(_("Number of the line"), "int", required=True),
                    "error": field(_("What is wrong"), "text", required=True, max=2000),
                },
            ),
        }

    def _to_answer(self):
        self.ensure_one()
        return {
            "uuid": self.uuid,
            "state": "returned" if self.state == "returned" else "accepted",
            "date": self._exchange_date(self.answer_date),
            "note": self.answer or None,
            "errors": [{"line": line.sequence, "error": line.error} for line in self.line_ids if line.error],
        }

    @api.model
    def _from_answer(self, payload, body):
        record = self.sudo().search([("uuid", "=", payload["uuid"]), ("body_id", "=", body.id)])
        if not record:
            raise ValidationError(_("The answer is about a return that does not exist."))
        if record.state != "sent":
            return record
        if payload["state"] == "accepted":
            record._accept(payload.get("note"), payload["date"])
        else:
            by_position = {line.sequence: line.id for line in record.line_ids}
            errors = {by_position[e["line"]]: e["error"] for e in payload.get("errors") or () if e["line"] in by_position}
            record._return(payload.get("note") or _("See each line."), errors, payload["date"])
        return record

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError


class FraternityRequest(models.Model):
    """With the superior body in the system, its answer is the only one."""

    _inherit = "fraternity.request"

    authority_role = fields.Selection(
        selection=lambda self: self.env["fraternity.movement.type"]._selection_authority_role(),
        string="Who Answers",
        compute="_compute_authority_role",
        compute_sudo=True,
    )
    debt_warning = fields.Char(string="Debt", compute="_compute_debt_warning", compute_sudo=True)
    recognized_body_id = fields.Many2one(
        related="entry_request_id.recognized_body_id", string="Comes From", groups="fraternity.group_secretary,fraternity.group_presiding,fraternity.group_supervisor"
    )
    diploma_id = fields.Many2one(
        "fraternity.diploma",
        string="Diploma to Issue Again",
        ondelete="cascade",
        copy=False,
        domain="[('body_id', '=', body_id), ('state', '!=', 'cancelled')]",
    )

    @api.depends("movement_type_id.authority_role", "kind", "degree_id", "body_id")
    def _compute_authority_role(self):
        for request in self:
            role = "grand_secretary"
            if request.kind == "dispensation" and request.degree_id:
                role = request.degree_id._get_rule(request.body_id).dispensation_role
            elif request.kind in ("movement", "entry") and request.movement_type_id:
                role = request.movement_type_id.authority_role
            request.authority_role = role or "grand_secretary"

    def _compute_debt_warning(self):
        for request in self:
            request.debt_warning = request.body_id._is_stopped_by_debt()[1] if request.body_id else False

    @api.constrains("diploma_id", "body_id", "kind")
    def _check_diploma(self):
        for request in self.sudo():
            if request.diploma_id and (request.kind != "duplicate" or request.diploma_id.body_id != request.body_id):
                raise ValidationError(_("The diploma belongs to another body, or the request is not about a duplicate."))

    def _get_problems(self):
        return super()._get_problems() + self._get_debt_problems(self.body_id)

    @api.model
    def _get_debt_problems(self, body):
        policy, message = body._is_stopped_by_debt()
        return [_("The superior body does not take requests until it is paid. %s", message)] if policy == "block" else []

    @api.model
    def _from_payload(self, payload, body):
        """A lodge with its own system does not know this rule until it asks."""
        if not self.sudo().search_count([("uuid", "=", payload["uuid"])], limit=1):
            problems = self._get_debt_problems(body)
            if problems:
                raise ValidationError(problems[0])
        return super()._from_payload(payload, body)

    def _check_can_answer(self):
        """Only the authority that the rules name, and never for its own body."""
        super()._check_can_answer()
        if self.env.su:
            return
        user = self.env.user
        for request in self.sudo():
            if not request.superior_body_id.answers_requests:
                continue
            if request.authority_role == "grand_master":
                if not user.has_group("fraternity_grand.group_grand_master"):
                    raise AccessError(_("The rules reserve this answer to the Grand Master."))
            elif not (
                user.has_group("fraternity_grand.group_grand_secretary") or user.has_group("fraternity_grand.group_grand_master")
            ):
                raise AccessError(_("Only the Grand Secretary answers this request."))

    def _notify_next(self):
        super()._notify_next()
        for request in self:
            waiting = request.state == "sent" and request.intermediate_body_id
            if not waiting and request.superior_body_id.answers_requests and request.authority_role == "grand_master":
                request.superior_body_id._notify_role("presiding", _("A request waits for an answer."))

    def _prepare_summary(self):
        values = super()._prepare_summary()
        entry = self.entry_request_id
        if entry.recognized_body_id or entry.origin_name:
            values["details"] = _("Comes from: %s", entry.recognized_body_id.display_name or entry.origin_name)
        if self.diploma_id:
            values.update(
                subject_name=self.diploma_id.member_name,
                degree_id=self.diploma_id.degree_id.id,
                details=_("Duplicate of the diploma %s", self.diploma_id.number),
            )
        return values

    def _grant(self, reference=None, values=None):
        for request in self.sudo():
            request.entry_request_id._check_origin()
        return super()._grant(reference, values)

    def _after_answer(self):
        super()._after_answer()
        for request in self.filtered(lambda r: r.state == "granted" and r.kind == "duplicate" and r.diploma_id):
            diploma = request.diploma_id.duplicate_of_id or request.diploma_id
            self.env["fraternity.diploma"]._issue(diploma.award_id, duplicate_of=diploma)


class FraternityReturn(models.Model):
    _inherit = "fraternity.return"

    def _check_can_answer(self):
        super()._check_can_answer()
        user = self.env.user
        if (
            not self.env.su
            and self.sudo().superior_body_id.filtered("answers_requests")
            and not user.has_group("fraternity_grand.group_grand_secretary")
        ):
            raise AccessError(_("Only the Grand Secretary reviews the returns."))


class FraternityMovement(models.Model):
    _inherit = "fraternity.movement"

    is_answered_here = fields.Boolean(compute="_compute_is_answered_here", compute_sudo=True)

    @api.depends("body_id")
    def _compute_is_answered_here(self):
        for movement in self:
            movement.is_answered_here = bool(movement.body_id and movement.body_id._get_managing_body())

    def write(self, vals):
        if not self.env.su and self._authorization_fields & vals.keys() and self.filtered("is_answered_here"):
            raise UserError(_("The authorization arrives with the answer of the superior body: it is not written by hand."))
        return super().write(vals)

    @api.model_create_multi
    def create(self, vals_list):
        movements = super().create(vals_list)
        if not self.env.su and movements.filtered(lambda m: m.is_answered_here and (m.authorization_ref or m.authorization_date or m.authorization_filename)):
            raise UserError(_("The authorization arrives with the answer of the superior body: it is not written by hand."))
        return movements

    def _is_authorized(self):
        if self.type_id.authorization == "authorization" and self.body_id._get_managing_body():
            # Back in draft, somebody could change what was authorized.
            return bool(
                self.sudo().request_ids.filtered(
                    lambda request: request.state == "granted"
                    and request.movement_type_id == self.type_id
                    and request.subject_uuid == self.sudo().member_id.uuid
                    and request.date <= self.date_effective
                )
            )
        return super()._is_authorized()


class FraternityEntryRequest(models.Model):
    _inherit = "fraternity.entry.request"

    recognized_body_id = fields.Many2one("fraternity.recognized.body", string="Jurisdiction of Origin", ondelete="restrict", readonly=True)
    origin_name = fields.Char(string="Origin Not in the List", readonly=True)
    is_answered_here = fields.Boolean(compute="_compute_is_answered_here", compute_sudo=True)

    @api.depends("body_id")
    def _compute_is_answered_here(self):
        for entry in self:
            entry.is_answered_here = bool(entry.body_id and entry.body_id._get_managing_body())

    @api.constrains("recognized_body_id", "body_id")
    def _check_recognized_body(self):
        for entry in self.sudo():
            if entry.recognized_body_id and not entry.body_id.parent_path.startswith(entry.recognized_body_id.body_id.parent_path):
                raise ValidationError(_("Choose a jurisdiction of the list of your superior body."))

    @api.model_create_multi
    def create(self, vals_list):
        # The form writes them in the context: the request leaves as soon as it is created.
        origin = self.env.context.get("fraternity_origin") or {}
        entries = super().create([{**vals, **{key: origin[key] for key in ("recognized_body_id", "origin_name") if origin.get(key)}} for vals in vals_list])
        for entry in entries:
            if entry.type_id.from_outside and entry._get_managing() and not (entry.recognized_body_id or entry.origin_name):
                raise ValidationError(_("Choose the jurisdiction from which the person comes, or write its name."))
        return entries

    def _get_managing(self):
        self.ensure_one()
        return self.body_id._get_managing_body()

    def write(self, vals):
        if not self.env.su and {key for key in self._answer_fields if key.startswith("authorization")} & vals.keys() and self.filtered("is_answered_here"):
            raise UserError(_("The authorization arrives with the answer of the superior body: it is not written by hand."))
        return super().write(vals)

    def _check_origin(self):
        """It waits until the jurisdiction of origin has been verified."""
        for entry in self.filtered(lambda e: e.type_id.from_outside and e._get_managing() and not e.type_id.accepts_unrecognized):
            if not entry.recognized_body_id:
                raise UserError(_("Verify the jurisdiction of origin, “%s”, add it to the list and choose it in the answer.", entry.origin_name))
            if entry.recognized_body_id.state != "recognized":
                raise UserError(_("The jurisdiction “%s” is not verified as recognized: the entry waits.", entry.recognized_body_id.display_name))

    def _is_authorized(self):
        if self._get_managing():
            return bool(self.sudo().request_ids.filtered(lambda request: request.state == "granted"))
        return super()._is_authorized()

    def action_confirm(self):
        self.check_access("write")
        if self.filtered(lambda e: e.state == "waiting" and e._get_managing() and not e._is_authorized()):
            raise UserError(_("The superior body has not answered yet."))
        return super().action_confirm()


class FraternityCandidate(models.Model):
    _inherit = "fraternity.candidate"

    is_answered_here = fields.Boolean(compute="_compute_is_answered_here", compute_sudo=True)

    @api.depends("body_id")
    def _compute_is_answered_here(self):
        for candidate in self:
            candidate.is_answered_here = bool(candidate.body_id and candidate.body_id._get_managing_body())

    def write(self, vals):
        if not self.env.su and "registration_ref" in vals and self.filtered("is_answered_here"):
            raise UserError(_("The number arrives with the answer of the superior body: ask for the registration."))
        return super().write(vals)

    def _set_received_number(self, number, reference):
        if not self.env.su and self.is_answered_here:
            raise UserError(_("The number arrives with the answer of the superior body: ask for the registration."))
        return super()._set_received_number(number, reference)

    def _is_registered(self):
        if self.body_id._get_managing_body() and self._needs_registration():
            return bool(self.sudo().request_ids.filtered(lambda request: request.state == "granted"))
        return super()._is_registered()


class FraternityDegreeAward(models.Model):
    _inherit = "fraternity.degree.award"

    is_answered_here = fields.Boolean(compute="_compute_is_answered_here", compute_sudo=True)

    @api.depends("body_id")
    def _compute_is_answered_here(self):
        for award in self:
            award.is_answered_here = bool(award.body_id and award.body_id._get_managing_body())

    @api.model_create_multi
    def create(self, vals_list):
        awards = super().create(vals_list)
        if not self.env.su and awards.filtered(lambda a: a.is_answered_here and a.dispensation_ref):
            raise UserError(_("The dispensation arrives with the answer of the superior body: ask for it."))
        return awards

    def write(self, vals):
        if not self.env.su and vals.get("dispensation_ref") and self.filtered("is_answered_here"):
            raise UserError(_("The dispensation arrives with the answer of the superior body: ask for it."))
        return super().write(vals)

    def _is_dispensed(self):
        if self.body_id._get_managing_body():
            return bool(
                self.sudo().request_ids.filtered(
                    lambda request: request.state == "granted"
                    and request.degree_id == self.degree_id
                    and request.subject_uuid == self.sudo().member_id.uuid
                    and request.date <= self.date
                )
            )
        return super()._is_dispensed()

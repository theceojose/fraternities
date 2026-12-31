"""What waits for the answer to a request, and goes on with it."""

from odoo import _, api, fields, models
from odoo.exceptions import UserError


# The treasurer reads the movements, and not the requests.
READERS = "fraternity.group_secretary,fraternity.group_presiding,fraternity.group_supervisor"


class FraternityRequestOrigin(models.AbstractModel):
    """A record that needs something from the superior body."""

    _name = "fraternity.request.origin"
    _description = "Fraternity: what a request is about"

    # Each model declares ``request_ids`` with its own inverse field.
    request_state = fields.Char(string="Request to the Superior Body", compute="_compute_request_state", compute_sudo=True)

    can_request = fields.Boolean(compute="_compute_request_state", compute_sudo=True, help="Nothing asked for yet, or it was refused: it can be asked for again.")

    @api.depends("request_ids.state")
    def _compute_request_state(self):
        labels = dict(self.env["fraternity.request"]._fields["state"]._description_selection(self.env))
        for record in self:
            last = record.request_ids.sorted("id")[-1:]
            record.request_state = labels.get(last.state, False)
            record.can_request = last.state in (False, "refused", "cancelled")

    def _open_requests(self, send=False, **values):
        """Open the request about each record. The caller has checked the access."""
        requests = self.env["fraternity.request"]
        for record in self:
            requests |= requests._open_for(record, send=send, **values)
        return requests

    def _get_request_action(self, request):
        return {
            "type": "ir.actions.act_window",
            "res_model": "fraternity.request",
            "view_mode": "form",
            "res_id": request.id,
        }

    def action_open_request(self):
        """The last request about this record."""
        self.ensure_one()
        self.check_access("read")
        request = self.env["fraternity.request"].search([("id", "in", self.sudo().request_ids.ids)], order="id desc", limit=1)
        if not request:
            raise UserError(_("Nothing has been asked for yet."))
        return self._get_request_action(request)

    def _receive_authorization(self, request):
        """The request has been granted: keep its answer."""
        raise NotImplementedError

    def _go_on(self):
        """Finish what waited. If it is not possible the answer stays."""

    def _receive_refusal(self, request):
        """The request has been refused."""


class FraternityCandidate(models.Model):
    _name = "fraternity.candidate"
    _inherit = ["fraternity.candidate", "fraternity.request.origin"]

    request_ids = fields.One2many("fraternity.request", "candidate_id", string="Requests", groups=READERS)

    def action_request_registration(self):
        """Ask for the number before the ceremony."""
        self.ensure_one()
        self.check_access("write")
        if self.state != "accepted":
            raise UserError(_("The candidate has not been accepted yet."))
        if self.number:
            raise UserError(_("The candidate already has a number."))
        return self._get_request_action(self._open_requests())

    def _needs_registration(self):
        """Whether the order asks for a number before the admission."""
        self.ensure_one()
        admission = self.env["fraternity.movement.type"]._find("admission", self.order_id)
        return admission.authorization == "registration" and bool(self.body_id._get_authority()[0])

    def _is_registered(self):
        # The lodge does not take a number of the jurisdiction by itself.
        granted = self.sudo().request_ids.filtered(lambda r: r.state == "granted")
        return super()._is_registered() and (bool(granted) or not self._needs_registration())

    def _receive_authorization(self, request):
        if self.state != "accepted":
            raise UserError(_("The candidate is no longer waiting for a number."))
        values = {"registration_ref": request.answer_ref}
        if request.number_given:
            values["number"] = request.number_given
        self.sudo().write(values)

    def _minimise(self):
        # The superior body stops reading what the file no longer says.
        requests = self.sudo().request_ids
        requests._close_origin()
        requests.exists().write({"birth_date": False, "nationality_id": False, "details": False, "reason": False})
        return super()._minimise()


class FraternityMovement(models.Model):
    _name = "fraternity.movement"
    _inherit = ["fraternity.movement", "fraternity.request.origin"]

    request_ids = fields.One2many("fraternity.request", "movement_id", string="Requests", groups=READERS)

    def _after_waiting(self):
        """It is asked for at once: the secretary has nothing else to do."""
        result = super()._after_waiting()
        for movement in self:
            if movement.body_id._get_authority()[0]:
                movement._open_requests(send=True)
        return result

    def _receive_authorization(self, request):
        movement = self.sudo()
        movement.write({"authorization_ref": request.answer_ref, "authorization_date": request.answer_date})
        if request.number_given and not movement.membership_id._has_number():
            movement.membership_id._set_number(request.number_given)

    def _go_on(self):
        self.sudo().filtered(lambda m: m.state == "waiting").action_confirm()

    def _receive_refusal(self, request):
        waiting = self.sudo().filtered(lambda m: m.state == "waiting")
        if waiting:
            waiting.action_refuse()

    def action_refuse(self):
        result = super().action_refuse()
        self.sudo().request_ids._close_origin()
        return result

    def action_back_to_draft(self):
        result = super().action_back_to_draft()
        self.sudo().request_ids._close_origin()
        return result


class FraternityEntryRequest(models.Model):
    _name = "fraternity.entry.request"
    _inherit = ["fraternity.entry.request", "fraternity.request.origin"]

    request_ids = fields.One2many("fraternity.request", "entry_request_id", string="Requests", groups=READERS)

    def _after_waiting(self):
        result = super()._after_waiting()
        for entry in self:
            if entry.body_id._get_authority()[0]:
                entry._open_requests(send=True)
        return result

    def _receive_authorization(self, request):
        entry = self.sudo()
        values = {"authorization_ref": request.answer_ref, "authorization_date": request.answer_date}
        if request.number_given and not entry.is_known and not entry.number:
            values["number"] = request.number_given
        entry.write(values)

    def _go_on(self):
        self.sudo().filtered(lambda r: r.state == "waiting").action_confirm()

    def _receive_refusal(self, request):
        waiting = self.sudo().filtered(lambda r: r.state == "waiting")
        if waiting:
            waiting.action_refuse()

    def action_refuse(self):
        result = super().action_refuse()
        self.sudo().request_ids._close_origin()
        return result


class FraternityDegreeAward(models.Model):
    _name = "fraternity.degree.award"
    _inherit = ["fraternity.degree.award", "fraternity.request.origin"]

    request_ids = fields.One2many("fraternity.request", "award_id", string="Requests", groups=READERS)

    def action_request_dispensation(self):
        self.ensure_one()
        self.check_access("write")
        if self.state not in ("draft", "approved") or not self.unmet_requirements:
            raise UserError(_("A dispensation is for a proposed degree that does not meet some requirement."))
        return self._get_request_action(self._open_requests(reason=self.dispensation_reason))

    def _receive_authorization(self, request):
        award = self.sudo()
        award.write(
            {
                "dispensation": True,
                "dispensation_ref": request.answer_ref,
                "dispensation_reason": award.dispensation_reason or request.reason or request.details,
            }
        )

    def action_cancel(self):
        result = super().action_cancel()
        self.sudo().request_ids._close_origin()
        return result

import base64
import json

from odoo import _, api, fields, models
from odoo.exceptions import AccessError


class FraternityExchangeStatus(models.AbstractModel):
    """Shows how the document of a record is going."""

    _name = "fraternity.exchange.status"
    _description = "Fraternity: delivery of a record"

    # Written by the connection and by its check, and read by whoever answers.
    _exchange_protected = {"from_outside"}

    from_outside = fields.Boolean(string="From Another System", readonly=True, copy=False)
    exchange_state = fields.Char(string="Delivery", compute="_compute_exchange_state", compute_sudo=True)

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su and any(self._exchange_protected & vals.keys() for vals in vals_list):
            raise AccessError(_("Only the connection with the other system writes this."))
        return super().create(self._with_protected_defaults(vals_list, self._exchange_protected))

    def write(self, vals):
        if not self.env.su and self._exchange_protected & vals.keys():
            raise AccessError(_("Only the connection with the other system writes this."))
        return super().write(vals)

    @api.depends("state")
    def _compute_exchange_state(self):
        Message = self.env["fraternity.exchange.message"]
        labels = dict(Message._fields["state"]._description_selection(self.env))
        for record in self:
            message = Message.search(
                [("res_model", "=", record._name), ("res_id", "=", record._origin.id), ("direction", "=", "out")], order="id desc", limit=1
            )
            record.exchange_state = labels.get(message.state, False)

    def _queue_up(self, kind, payload):
        """Send it to the superior body, if it uses another system.

        :return: whether it does.
        """
        self.ensure_one()
        peer = self.env["fraternity.peer"]._for_body(self.body_id, "superior")
        if not peer:
            return False
        self.env["fraternity.exchange.message"]._queue(peer, kind, payload, self, revision=self._get_exchange_revision())
        peer._trigger_soon()
        return True

    def _queue_answer(self, kind):
        """Send the answer to the body, if its document came from its system."""
        for record in self.filtered("from_outside"):
            peer = self.env["fraternity.peer"]._for_body(record.body_id, "subordinate")
            if peer:
                self.env["fraternity.exchange.message"]._queue(
                    peer, kind, record._to_answer(), record, revision=record._get_exchange_revision()
                )

    def _get_exchange_revision(self):
        return 1

    def _exchange_acknowledged(self):
        self.filtered(lambda r: r.state == "queued").write({"state": "sent"})


class FraternityRequest(models.Model):
    _name = "fraternity.request"
    _inherit = ["fraternity.request", "fraternity.exchange.status"]

    state = fields.Selection(
        selection_add=[("queued", "Pending: not acknowledged yet"), ("sent",)], ondelete={"queued": lambda records: records.write({"state": "sent"})}
    )

    def _after_send(self):
        result = super()._after_send()
        for request in self:
            if request._queue_up("request", request._to_payload()):
                request.state = "queued"
        return result

    def _after_cancel(self):
        result = super()._after_cancel()
        for request in self.filtered(lambda r: not r.from_outside):
            # What had not left yet does not need to.
            self.env["fraternity.exchange.message"].sudo().search(
                [("res_model", "=", self._name), ("res_id", "=", request.id), ("state", "in", ("pending", "failed", "rejected")), ("attempts", "=", 0)]
            ).unlink()
            request._queue_up("request.cancel", {"uuid": request.uuid})
        return result

    def _exchange_rejected(self, error):
        """It has not entered the other system: the secretary corrects it."""
        for request in self.filtered(lambda r: r.state == "queued"):
            request.write({"state": "draft", "answer": error})

    def _after_answer(self):
        result = super()._after_answer()
        self._queue_answer("request.answer")
        return result

    @api.model
    def _from_payload(self, payload, body):
        request = super()._from_payload(payload, body)
        request.from_outside = True
        return request

    @api.model
    def _from_answer(self, payload, body):
        # An answer proves that the request arrived, even if its acknowledgement was lost.
        self.sudo().search([("uuid", "=", payload["uuid"]), ("body_id", "=", body.id)])._exchange_acknowledged()
        return super()._from_answer(payload, body)


class FraternityReturn(models.Model):
    _name = "fraternity.return"
    _inherit = ["fraternity.return", "fraternity.exchange.status"]

    state = fields.Selection(
        selection_add=[("queued", "Pending: not acknowledged yet"), ("sent",)], ondelete={"queued": lambda records: records.write({"state": "sent"})}
    )

    _exchange_protected = {"from_outside", "register_note", "check_pending"}

    export_file = fields.Binary(compute="_compute_export_file", groups="fraternity.group_secretary")

    def _get_exchange_revision(self):
        return self.revision

    def _after_send(self):
        result = super()._after_send()
        for record in self:
            if record._queue_up("return", record._to_payload()):
                record.state = "queued"
        return result

    def action_download_file(self):
        """The same document in a file, for a body without a connection."""
        self.ensure_one()
        self.check_access("write")
        return {"type": "ir.actions.act_url", "url": f"/web/content/{self._name}/{self.id}/export_file/{self.name.replace('/', '-')}.json?download=true", "target": "self"}

    def _compute_export_file(self):
        for record in self:
            data = {"type": "return", "payload": record._to_payload()} if record.approved_date else None
            record.export_file = base64.b64encode(json.dumps(data, ensure_ascii=False, indent=1).encode()) if data else False

    def _exchange_rejected(self, error):
        """It did not enter the other system. It is corrected in a new revision."""
        for record in self.filtered(lambda r: r.state == "queued"):
            record.write({"state": "returned", "answer": _("Rejected by the other system: %s", error), "answer_date": fields.Date.context_today(self)})

    @api.model
    def _from_answer(self, payload, body):
        self.sudo().search([("uuid", "=", payload["uuid"]), ("body_id", "=", body.id)])._exchange_acknowledged()
        return super()._from_answer(payload, body)

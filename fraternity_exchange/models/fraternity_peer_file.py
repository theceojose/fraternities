import base64
import uuid

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

from odoo.addons.fraternity_return.models.exchange_document import field

from ..envelope import MAX_FILE

READ_DAYS = 7


class FraternityPeerFile(models.Model):
    """Minutes or the file of a candidate, asked for with a reason.

    They never travel by themselves. The body reads who asks and why, and
    sends them or says no. The superior body keeps the file for seven days.
    """

    _name = "fraternity.peer.file"
    _description = "File Asked For"
    _order = "id desc"

    peer_id = fields.Many2one(
        "fraternity.peer", string="Body", required=True, ondelete="cascade", index=True, domain="[('role', '=', 'subordinate'), ('state', '=', 'confirmed')]"
    )
    company_id = fields.Many2one(related="peer_id.company_id", store=True, index=True)
    is_ours = fields.Boolean(string="Asked by Us", compute="_compute_is_ours")
    uuid = fields.Char(default=lambda self: str(uuid.uuid4()), required=True, readonly=True, copy=False, index=True)
    kind = fields.Selection([("candidate", "File of a candidate"), ("minutes", "Minutes")], required=True, default="minutes")
    about = fields.Char(string="Which One", required=True, help="Number or date of the minutes, or reference of the registration request.")
    reason = fields.Text(required=True)
    requested_by = fields.Char(readonly=True, copy=False)
    requested_date = fields.Datetime(string="Asked On", readonly=True, copy=False)
    state = fields.Selection(
        [("draft", "Draft"), ("requested", "Asked for"), ("answered", "Sent"), ("refused", "Refused"), ("expired", "Finished")],
        required=True,
        default="draft",
        readonly=True,
        copy=False,
    )
    note = fields.Text(string="Answer", copy=False)
    # The supervision reads candidates and minutes with a reason of its own, and
    # this one was written by another officer.
    file = fields.Binary(attachment=True, copy=False, groups="fraternity.group_secretary,fraternity.group_presiding")
    file_name = fields.Char(copy=False)
    expires = fields.Date(string="Available Until", readonly=True, copy=False)

    _once = models.Constraint("UNIQUE(peer_id, uuid)", "This request already exists.")
    _protected_fields = {"uuid", "requested_by", "requested_date", "state", "expires"}

    @api.depends("peer_id")
    def _compute_is_ours(self):
        for record in self:
            record.is_ours = record.peer_id.role != "superior"

    @api.depends("kind", "about")
    def _compute_display_name(self):
        labels = dict(self._fields["kind"]._description_selection(self.env))
        for record in self:
            record.display_name = " · ".join(part for part in (labels.get(record.kind), record.about) if part)

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su and any(self._protected_fields & vals.keys() for vals in vals_list):
            raise AccessError(_("A request advances with its buttons."))
        records = super().create(self._with_protected_defaults(vals_list, self._protected_fields))
        if not self.env.su and records.peer_id.sudo().filtered(lambda p: p.role != "subordinate"):
            raise UserError(_("Only the superior body asks for a file."))
        return records

    def write(self, vals):
        if not self.env.su:
            if self._protected_fields & vals.keys():
                raise AccessError(_("A request advances with its buttons."))
            for record in self:
                # The one who asks writes the question, and the other the answer.
                mine = {"kind", "about", "reason", "peer_id"} if record.state == "draft" else set()
                if record.state == "requested" and not record.is_ours:
                    mine = {"note", "file", "file_name"}
                if vals.keys() - mine:
                    raise UserError(_("This request can no longer be edited."))
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_sent(self):
        if not self.env.su and self.filtered(lambda r: r.state != "draft"):
            raise UserError(_("A request that has been sent is part of the history."))

    def _check_step(self, state, ours):
        self.check_access("write")
        self.peer_id._check_can_manage()
        if self.filtered(lambda r: r.state != state or r.is_ours != ours):
            raise UserError(_("This step is not possible now."))

    def action_request(self):
        self._check_step("draft", True)
        for record in self.sudo():
            if record.peer_id.state != "confirmed":
                raise UserError(_("The connection with the body is not open."))
            record.write({"state": "requested", "requested_by": self.env.user.name, "requested_date": fields.Datetime.now()})
            payload = {name: record[name] for name in ("uuid", "kind", "about", "reason", "requested_by")}
            self.env["fraternity.exchange.message"]._queue(record.peer_id, "file.request", payload, record)
        return True

    def action_answer(self):
        self._check_step("requested", False)
        for record in self.sudo():
            if not record.file:
                raise UserError(_("Attach the file, or refuse the request."))
            record._answer("answered")
        return True

    def action_refuse(self):
        self._check_step("requested", False)
        for record in self.sudo():
            if not record.note:
                raise UserError(_("Write why it is not sent."))
            record._answer("refused")
        return True

    def _answer(self, state):
        self.ensure_one()
        content = self.with_context(bin_size=False).file if state == "answered" else False
        if content and len(base64.b64decode(content)) > MAX_FILE:
            raise UserError(_("The file is too big: %s MB at the most.", MAX_FILE // 1024 // 1024))
        self.state = state
        payload = {
            "uuid": self.uuid,
            "state": state,
            "note": self.note or None,
            "file_name": (self.file_name or _("file")) if content else None,
            "file": content.decode() if content else None,
        }
        self.env["fraternity.exchange.message"]._queue(self.peer_id, "file.answer", payload, self)

    def _exchange_acknowledged(self):
        """The copy that was attached to send it is not needed any more."""
        if not self.is_ours:
            self.write({"file": False})

    @api.autovacuum
    def _gc_expired(self):
        self.sudo().search([("expires", "<", fields.Date.today()), ("state", "=", "answered")]).write({"file": False, "state": "expired"})

    # Exchange ------------------------------------------------------------------

    @api.model
    def _exchange_fields(self):
        return {
            "uuid": field(_("Identifier"), "uuid", required=True),
            "kind": field(_("Kind"), "code", required=True, choices=["candidate", "minutes"]),
            "about": field(_("Which one"), required=True),
            "reason": field(_("Reason"), "text", required=True, max=4000),
            "requested_by": field(_("Officer who asks"), required=True),
        }

    @api.model
    def _exchange_answer_fields(self):
        return {
            "uuid": field(_("Identifier"), "uuid", required=True),
            "state": field(_("Answer"), "code", required=True, choices=["answered", "refused"]),
            "note": field(_("Text of the answer"), "text", max=4000),
            "file_name": field(_("Name of the file")),
            "file": field(_("File asked for with a reason"), "file", max=MAX_FILE * 4 // 3 + 4),
        }

    @api.model
    def _from_payload(self, payload, body):
        peer = self.env["fraternity.peer"]._for_body(body, "superior")
        record = self.sudo().search([("peer_id", "=", peer.id), ("uuid", "=", payload["uuid"])])
        if not record:
            record = self.sudo().create({**payload, "peer_id": peer.id, "state": "requested", "requested_date": fields.Datetime.now()})
            for role in ("secretary", "presiding"):
                body._notify_role(role, _("The superior body asks for a file."))
        return record

    @api.model
    def _from_answer(self, payload, body):
        peer = self.env["fraternity.peer"]._for_body(body, "subordinate")
        record = self.sudo().search([("peer_id", "=", peer.id), ("uuid", "=", payload["uuid"]), ("state", "=", "requested")])
        if not record:
            raise ValidationError(_("Nobody has asked for this file."))
        answered = payload["state"] == "answered"
        # Whatever it is, the browser does not run it.
        record.with_context(attachments_mime_plainxml=True).write(
            {
                "state": payload["state"],
                "note": payload.get("note"),
                "file_name": payload.get("file_name"),
                "file": payload.get("file") if answered else False,
                "expires": fields.Date.today() + relativedelta(days=READ_DAYS) if answered else False,
            }
        )
        peer.company_body_id._notify_role("secretary", _("A file that was asked for has arrived."))
        return record

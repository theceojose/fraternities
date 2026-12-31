import logging
import uuid

from dateutil.relativedelta import relativedelta

from psycopg2 import IntegrityError, OperationalError

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.orm.models import NO_ACCESS
from odoo.tools import mute_logger

from ..envelope import MAX_CONTENT, build, canonical, digest, load

_logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 30  # about two weeks


class FraternityExchangeMessage(models.Model):
    """A document that leaves for another system, or that has arrived from it.

    What leaves is "pending" until the other system acknowledges it. The
    content is erased then: the register already has what it says, and here
    stays only what identifies it.
    """

    _name = "fraternity.exchange.message"
    _description = "Document Exchanged"
    _order = "id desc"

    peer_id = fields.Many2one("fraternity.peer", string="Connection", required=True, ondelete="cascade", index=True, readonly=True)
    body_id = fields.Many2one(related="peer_id.body_id", store=True)
    company_id = fields.Many2one(related="peer_id.company_id", store=True, index=True)
    direction = fields.Selection([("out", "Sent"), ("in", "Received")], required=True, readonly=True)
    uuid = fields.Char(string="Identifier", required=True, readonly=True, index=True)
    type = fields.Char(string="Document Type", required=True, readonly=True)
    type_label = fields.Char(string="Document", compute="_compute_type_label")
    revision = fields.Integer(default=1, readonly=True)
    subject = fields.Char(readonly=True, index=True, groups=NO_ACCESS, help="What it is about, to know whether it has already been sent.")
    content = fields.Text(readonly=True, groups=NO_ACCESS)
    sha256 = fields.Char(string="Fingerprint of the Content", readonly=True)
    signature = fields.Char(readonly=True)
    state = fields.Selection(
        [
            ("pending", "Pending"),
            ("sent", "Delivered, without acknowledgement yet"),
            ("acknowledged", "Acknowledged"),
            ("failed", "Not delivered"),
            ("rejected", "Rejected"),
        ],
        required=True,
        default="pending",
        readonly=True,
        index=True,
    )
    answered = fields.Boolean(readonly=True, help="The other system knows what happened with it.")
    attempts = fields.Integer(readonly=True)
    next_attempt = fields.Datetime(readonly=True)
    error = fields.Text(readonly=True)
    date_done = fields.Datetime(string="Acknowledged On", readonly=True)
    res_model = fields.Char(readonly=True, groups=NO_ACCESS)
    res_id = fields.Many2oneReference(model_field="res_model", readonly=True, groups=NO_ACCESS)

    _once = models.Constraint("UNIQUE(peer_id, direction, uuid)", "This document already exists.")
    _pending_idx = models.Index("(peer_id, direction, id) WHERE state IN ('pending', 'sent')")

    @api.depends("type")
    def _compute_type_label(self):
        labels = {kind: options["label"] for kind, options in self.env["fraternity.exchange.registry"]._get_types().items()}
        for message in self:
            message.type_label = labels.get(message.type, _("Unknown"))

    @api.depends("type_label")
    def _compute_display_name(self):
        for message in self:
            message.display_name = message.type_label

    # Leaving -----------------------------------------------------------------

    @api.model
    def _queue(self, peer, kind, payload, record=None, subject=None, revision=1, by_hand=True):
        """Leave a document in the queue. Only declared fields can enter it.

        :param subject: what it is about. A pending document about the same
            thing is replaced: only the last version matters.
        :param by_hand: False if nobody is there to read an error. One that
            cannot be sent is then kept as not delivered, and stops no other.
        """
        problem = False
        try:
            self.env["fraternity.exchange.registry"]._validate(kind, payload)
        except ValidationError as error:
            if by_hand:
                raise
            problem = str(error)
        if subject:
            peer._pending("out").filtered(lambda m: m.type == kind and m.subject == subject and m.state != "sent").unlink()
        content = canonical(payload)
        if not problem and len(content) > MAX_CONTENT:
            problem = _("The document is too big to be sent.")
        message = self.sudo().create(
            {
                "peer_id": peer.id,
                "direction": "out",
                "uuid": str(uuid.uuid4()),
                "type": kind,
                "revision": revision,
                "subject": subject,
                "content": False if problem else content,
                "sha256": digest(content),
                "state": "failed" if problem else "pending",
                "error": problem,
                "next_attempt": fields.Datetime.now(),
                "res_model": record._name if record else False,
                "res_id": record.id if record else False,
            }
        )
        if problem:
            message._notify(_("A document could not be sent to the other system."))
        return message

    def _build_document(self):
        """Text to sign. Its date is that of each attempt."""
        self.ensure_one()
        peer = self.peer_id
        return build(peer.local_uuid, peer.remote_uuid, self.type, load(self.content), identifier=self.uuid, revision=self.revision)

    def _get_record(self):
        self.ensure_one()
        if not self.res_model or self.res_model not in self.env:
            return None
        return self.env[self.res_model].sudo().browse(self.res_id).exists() or None

    def _notify(self, summary):
        for message in self:
            message.peer_id.company_body_id._notify_role("secretary", summary)

    def _register_failure(self, error):
        """It could not be delivered: wait longer each time."""
        for message in self:
            attempts = message.attempts + 1
            message.write(
                {
                    "attempts": attempts,
                    "error": error,
                    "next_attempt": fields.Datetime.now() + relativedelta(minutes=min(2 ** min(attempts, 10), 720)),
                    "state": "failed" if attempts >= MAX_ATTEMPTS else "pending",
                }
            )
            if message.state == "failed":
                message._notify(_("A document could not be sent to the other system."))

    def _register_answer(self, answer):
        """What the other system says about a document that it has received."""
        self.ensure_one()
        if self.state in ("acknowledged", "rejected"):
            return
        record = self._get_record()
        if answer["state"] == "acknowledged":
            if answer["sha256"] != self.sha256:
                self._register_failure(_("The other system acknowledged another content."))
                return
            self.write({"state": "acknowledged", "date_done": fields.Datetime.now(), "error": False, "content": False})
            if record is not None and hasattr(record, "_exchange_acknowledged"):
                record._exchange_acknowledged()
        else:
            self.write({"state": "rejected", "error": answer.get("error") or _("Without a reason.")})
            self._notify(_("The other system has rejected a document."))
            if record is not None and hasattr(record, "_exchange_rejected"):
                record._exchange_rejected(self.error)

    def _abandon(self, reason):
        """The connection is closed: what had not left is forgotten, and its
        record goes back to whoever wrote it."""
        for message in self:
            message.write({"state": "failed", "error": reason, "content": False})
            record = message._get_record()
            if record is not None and hasattr(record, "_exchange_rejected"):
                record._exchange_rejected(reason)

    def action_retry(self):
        """Send again something that was not delivered or was rejected."""
        self.check_access("read")
        self.peer_id._check_can_manage()
        for message in self.sudo():
            if message.direction != "out" or message.state not in ("failed", "rejected") or not message.content:
                raise UserError(_("This document cannot be sent again: open its record and send it from there."))
            message.write({"state": "pending", "attempts": 0, "error": False, "next_attempt": fields.Datetime.now()})
        return True

    # Arriving ------------------------------------------------------------------

    @api.model
    def _receive(self, peer, data, signature):
        """Apply a document whose envelope has been verified, at most once.

        :return: the answer for the other system. The same document gives the
            same answer and changes nothing.
        """
        content = canonical(data["payload"])
        fingerprint = digest(content)
        Message = self.sudo()
        message = Message.search([("peer_id", "=", peer.id), ("direction", "=", "in"), ("uuid", "=", data["uuid"])])
        if message.state == "acknowledged":
            message.answered = False  # the answer may have been lost
            if message.sha256 != fingerprint or message.type != data["type"]:
                _logger.warning("Exchange: peer %s used the identifier %s for two contents", peer.id, data["uuid"])
                return self._prepare_answer(data["uuid"], fingerprint, _("This identifier was already used for another content."))
            return message._get_answer()
        values = {
            "type": data["type"],
            "revision": data["revision"],
            "sha256": fingerprint,
            "signature": signature,
            "attempts": message.attempts + 1,
            "answered": False,
        }
        if message:
            message.write(values)
        else:
            message = Message.create({**values, "peer_id": peer.id, "direction": "in", "uuid": data["uuid"]})
        try:
            with mute_logger("odoo.sql_db"), self.env.cr.savepoint():
                peer._dispatch(data["type"], data["payload"])
        except (UserError, AccessError) as error:
            # Written for a person: the other body corrects it and sends it again.
            _logger.info("Exchange: document %s of peer %s rejected: %r", data["uuid"], peer.id, str(error))
            message.write({"state": "rejected", "error": str(error), "date_done": False})
        except IntegrityError as error:
            _logger.warning("Exchange: document %s of peer %s does not fit: %s", data["uuid"], peer.id, error)
            message.write({"state": "rejected", "error": _("It contradicts something that is already here."), "date_done": False})
        except OperationalError:
            raise  # two at the same time: Odoo repeats the whole letter
        except Exception:  # noqa: BLE001 - it would come again for ever, and stop those behind it
            _logger.exception("Exchange: document %s of peer %s could not be read", data["uuid"], peer.id)
            message.write({"state": "rejected", "error": _("The other system could not read it: tell whoever administers it."), "date_done": False})
        else:
            message.write({"state": "acknowledged", "error": False, "date_done": fields.Datetime.now()})
        return message._get_answer()

    @api.model
    def _prepare_answer(self, identifier, fingerprint, error=None):
        return {
            "uuid": identifier,
            "state": "rejected" if error else "acknowledged",
            "sha256": fingerprint,
            "error": error[:2000] if error else None,
        }

    def _get_answer(self):
        self.ensure_one()
        return self._prepare_answer(self.uuid, self.sha256, self.error if self.state == "rejected" else None)

    @api.model
    def _log_rejection(self, peer, reason):
        """Letter of a known system that was not accepted."""
        self.sudo().create(
            {
                "peer_id": peer.id,
                "direction": "in",
                "uuid": str(uuid.uuid4()),
                "type": "refused",
                "state": "rejected",
                "error": reason,
            }
        )

    @api.autovacuum
    def _gc_refused(self):
        """What was refused stays three months, and the content not longer."""
        limit = fields.Datetime.now() - relativedelta(months=3)
        old = self.sudo().search([("create_date", "<", limit), ("state", "in", ("rejected", "failed"))])
        old.filtered(lambda m: m.type == "refused").unlink()
        old.exists().filtered("content").write({"content": False})

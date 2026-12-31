import base64
import logging
import uuid

import requests
from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.orm.models import NO_ACCESS

from .. import envelope
from ..envelope import EnvelopeError

_logger = logging.getLogger(__name__)

CODE_HOURS = 48
MAX_BATCH = 20
OPEN_STATES = ("pairing", "confirmed")


class FraternityPeer(models.Model):
    """The Odoo of another body.

    The body that asks is always the one below: it calls, and takes in the same
    call whatever waits for it. So the superior body opens one address and the
    lodge opens none. Each connection has its own pair of keys, and nothing is
    accepted until both secretaries have compared the fingerprint.
    """

    _name = "fraternity.peer"
    _description = "Connection with Another System"
    _order = "body_id, id desc"

    role = fields.Selection(
        [("superior", "Our superior body, which uses another Odoo"), ("subordinate", "A body below us, which uses another Odoo")],
        string="The Other System Is",
        required=True,
    )
    body_id = fields.Many2one(
        "fraternity.body", string="Body Below", required=True, ondelete="restrict", index=True, help="The one that declares to the other."
    )
    company_id = fields.Many2one("res.company", string="Managed By", compute="_compute_company_id", store=True, index=True, precompute=True)
    company_body_id = fields.Many2one("fraternity.body", string="Our Body", compute="_compute_company_id", store=True, precompute=True)
    url = fields.Char(string="Address", help="Of the Odoo of the superior body, for example https://odoo.example.com")
    state = fields.Selection(
        [
            ("draft", "Not connected"),
            ("waiting", "Waiting for the other system"),
            ("pairing", "Compare the fingerprint"),
            ("confirmed", "Connected"),
            ("suspended", "Suspended"),
            ("revoked", "Closed"),
        ],
        required=True,
        default="draft",
        readonly=True,
        copy=False,
        index=True,
    )
    code_hash = fields.Char(readonly=True, copy=False, groups=NO_ACCESS, index=True)
    code_expires = fields.Datetime(string="Code Valid Until", readonly=True, copy=False)
    local_uuid = fields.Char(readonly=True, copy=False, groups=NO_ACCESS, index=True)
    remote_uuid = fields.Char(readonly=True, copy=False, groups=NO_ACCESS)
    key_id = fields.Many2one("certificate.key", readonly=True, copy=False, groups=NO_ACCESS, ondelete="restrict")
    remote_key = fields.Char(readonly=True, copy=False, groups=NO_ACCESS, help="Public key of the other system, DER in base64.")
    fingerprint = fields.Char(readonly=True, copy=False, help="It must be the same in both systems.")
    local_confirmed = fields.Boolean(string="We Have Compared It", readonly=True, copy=False)
    remote_confirmed = fields.Boolean(string="They Have Compared It", readonly=True, copy=False)
    last_contact = fields.Datetime(readonly=True, copy=False)
    last_error = fields.Char(readonly=True, copy=False)
    message_ids = fields.One2many("fraternity.exchange.message", "peer_id", string="Documents")
    pending_count = fields.Integer(string="Pending Documents", compute="_compute_pending_count")
    sent_fields = fields.Html(string="What Leaves This System", compute="_compute_sent_fields", sanitize=False)

    _local_uniq = models.Constraint("UNIQUE(local_uuid)", "There is already a connection with this identifier.")
    _body_uniq = models.UniqueIndex("(body_id, role) WHERE state != 'revoked'", "This body already has a connection.")

    _protected_fields = {
        "state",
        "code_hash",
        "code_expires",
        "local_uuid",
        "remote_uuid",
        "key_id",
        "remote_key",
        "fingerprint",
        "local_confirmed",
        "remote_confirmed",
        "last_contact",
        "last_error",
        "message_ids",
    }

    @api.depends("role", "body_id")
    def _compute_company_id(self):
        """Of the body that works in this system."""
        for peer in self:
            body = peer.body_id if peer.role == "superior" or not peer.body_id else peer.body_id._get_authority()[0]
            peer.company_body_id = body
            peer.company_id = body.company_id

    @api.depends("body_id", "role")
    def _compute_display_name(self):
        for peer in self:
            other = peer.body_id._get_authority()[0] if peer.role == "superior" and peer.body_id else peer.body_id
            peer.display_name = other.sudo().display_name or _("New connection")

    @api.depends("message_ids.state")
    def _compute_pending_count(self):
        counts = dict(
            self.env["fraternity.exchange.message"]._read_group(
                [("peer_id", "in", self.ids), ("direction", "=", "out"), ("state", "not in", ("acknowledged", "rejected"))], ["peer_id"], ["__count"]
            )
        )
        for peer in self:
            peer.pending_count = counts.get(peer, 0)

    @api.depends("role")
    @api.depends_context("lang")
    def _compute_sent_fields(self):
        """Every field that may leave, to read it before connecting."""
        Registry = self.env["fraternity.exchange.registry"]
        labels = {kind: options["label"] for kind, options in Registry._get_types().items()}
        for peer in self:
            groups = {}
            for kind, _name, label in Registry._describe("up" if peer.role == "superior" else "down"):
                groups.setdefault(kind, []).append(label)
            peer.sent_fields = self.env["ir.qweb"]._render(
                "fraternity_exchange.sent_fields", {"groups": [(labels[kind], names) for kind, names in groups.items()]}
            )

    @api.constrains("body_id", "role")
    def _check_body(self):
        for peer in self.sudo():
            superior = peer.body_id._get_authority()[0]
            if not superior:
                raise ValidationError(_("The body must depend on a superior one, with another company."))

    @api.constrains("url")
    def _check_url(self):
        for peer in self.filtered("url"):
            try:
                envelope.check_url(peer.url, self._allows_local())
            except EnvelopeError as error:
                raise ValidationError(_("Write the address as https://odoo.example.com, without anything after the name.")) from error

    @api.model
    def _allows_local(self):
        """Only the tests with two servers in one machine set this parameter."""
        return self.env["ir.config_parameter"].sudo().get_param("fraternity_exchange.allow_local_http") == "True"

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su and any(self._protected_fields & vals.keys() for vals in vals_list):
            raise AccessError(_("A connection advances with its buttons."))
        hidden = {name for name in self._protected_fields if self._fields[name].groups == NO_ACCESS}
        peers = super().create(self._with_protected_defaults(vals_list, self._protected_fields - hidden - {"message_ids"}))
        if not self.env.su:
            peers.sudo().write(dict.fromkeys(hidden, False))  # whatever the context said
        return peers

    def write(self, vals):
        if not self.env.su:
            if self._protected_fields & vals.keys():
                raise AccessError(_("A connection advances with its buttons."))
            if self.filtered(lambda p: p.state not in ("draft", "suspended")):
                raise UserError(_("Suspend the connection first: the other system has to be recognised again."))
            if {"body_id", "role"} & vals.keys() and self.filtered(lambda p: p.state != "draft"):
                raise UserError(_("This connection is of another body: open a new one."))
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_used(self):
        if not self.env.su and self.filtered(lambda p: p.state != "draft"):
            raise UserError(_("A connection that has been used is not deleted: close it."))

    @api.model
    def _for_body(self, body, role):
        """Connection of a body, whether it works now or not.

        sudo: the secretary who sends a document has checked it already.
        """
        return self.sudo().search([("body_id", "=", body.id), ("role", "=", role), ("state", "!=", "revoked")], limit=1)

    def _pending(self, direction):
        return self.env["fraternity.exchange.message"].sudo().search(
            [("peer_id", "in", self.ids), ("direction", "=", direction), ("state", "in", ("pending", "sent"))], order="id"
        )

    # Who manages it ------------------------------------------------------------

    def _check_can_manage(self):
        """Hook: who connects and disconnects the body."""
        user = self.env.user
        officer = user.has_group("fraternity.group_secretary") or user.has_group("fraternity.group_presiding")
        if not self.env.su and (not officer or self.sudo().company_id - self.env.companies):
            raise AccessError(_("Only the secretary of the body manages its connection."))

    def _check_other_system(self):
        """Each body works in one system, this one or the other.

        A lodge of this system would play its superior body with a server of
        its own, and grant what it asks for. And a superior body would write in
        the register of a lodge that has its secretary here.
        """
        for peer in self.sudo():
            other = peer.body_id._get_authority()[0] if peer.role == "superior" else peer.body_id
            if other._works_here():
                raise UserError(_("The body “%s” already works in this system: it needs no connection.", other.display_name))

    # Pairing -------------------------------------------------------------------

    def _reset_keys(self):
        """New keys: those of the previous pairing are worth nothing."""
        for peer in self.sudo():
            old = peer.key_id
            key = self.env["certificate.key"].sudo()._generate_ed25519_private_key(peer.company_id, name=_("Connection with another system"))
            key.fraternity_exchange = True
            peer.write(
                {
                    "key_id": key.id,
                    "local_uuid": str(uuid.uuid4()),
                    "remote_uuid": False,
                    "remote_key": False,
                    "fingerprint": False,
                    "local_confirmed": False,
                    "remote_confirmed": False,
                    "code_hash": False,
                    "code_expires": False,
                    "last_error": False,
                }
            )
            old.unlink()
            self.env["fraternity.exchange.nonce"].sudo().search([("peer_id", "=", peer.id)]).unlink()

    def _get_public_key(self):
        self.ensure_one()
        return self.sudo().key_id._get_public_key_bytes(formatting="base64").decode()

    def _set_fingerprint(self):
        self.ensure_one()
        self.fingerprint = envelope.fingerprint((self.local_uuid, self._get_public_key()), (self.remote_uuid, self.remote_key))

    def action_new_code(self):
        """The superior body opens the door for one system, once."""
        self.ensure_one()
        self.check_access("write")
        self._check_can_manage()
        if self.role != "subordinate":
            raise UserError(_("The superior body gives the code."))
        if self.state in ("confirmed", "revoked"):
            raise UserError(_("Suspend the connection first: the other system has to be recognised again."))
        self._check_other_system()
        code = envelope.new_code()
        peer = self.sudo()
        peer._reset_keys()
        peer.write(
            {
                "state": "waiting",
                "code_hash": envelope.hash_code(code),
                "code_expires": fields.Datetime.now() + relativedelta(hours=CODE_HOURS),
            }
        )
        # Shown once and not stored: here stays only its hash.
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Code: %s", code),
                "message": _(
                    "Give this code and the address %(url)s to the secretary of the body, by phone or by hand. It works once, in the next %(hours)s hours, and it is not shown again.",
                    url=self.get_base_url(),
                    hours=CODE_HOURS,
                ),
                "sticky": True,
                "type": "warning",
                "next": {"type": "ir.actions.client", "tag": "soft_reload"},
            },
        }

    def _connect(self, code):
        """The body below presents its key with the code that it was given."""
        self.ensure_one()
        self._check_can_manage()
        peer = self.sudo()
        if peer.role != "superior" or peer.state not in ("draft", "suspended", "pairing"):
            raise UserError(_("This connection cannot start now."))
        if not peer.url:
            raise UserError(_("Write the address of the superior body."))
        peer._check_other_system()
        peer._reset_keys()
        text = envelope.build(peer.local_uuid, None, "pair", {"code": code, "public_key": peer._get_public_key()})
        # Who answers is not known yet: that is what the fingerprint is for.
        data = peer._open_answer(peer._post(text), text, pairing=True)
        peer.write({"remote_uuid": data["sender"], "remote_key": data["payload"]["public_key"], "state": "pairing"})
        peer._set_fingerprint()
        return True

    def _accept_pairing(self, sender, data, document, signature):
        """A system presents a code, which opens the door to one key only.

        :return: the connection, if the code was one of this system.
        """
        payload = data["payload"]
        if data["type"] != "pair" or set(payload) != {"code", "public_key"} or data["recipient"] is not None:
            raise EnvelopeError("not a pairing")
        code, key = payload["code"], payload["public_key"]
        if not isinstance(code, str) or len(code) > 60 or not isinstance(key, str):
            raise EnvelopeError("not a pairing")
        peer = self.sudo().search([("code_hash", "=", envelope.hash_code(code)), ("state", "=", "waiting"), ("role", "=", "subordinate")])
        if not peer or not peer.code_expires or peer.code_expires < fields.Datetime.now():
            raise EnvelopeError("code unknown or expired")
        if not self._verify(document, signature, key):  # whoever presents a key has it
            raise EnvelopeError("signature of the pairing")
        if self.sudo().search_count([("remote_uuid", "=", sender)], limit=1):
            raise EnvelopeError("identifier already in use")
        peer.write({"code_hash": False, "code_expires": False, "remote_uuid": sender, "remote_key": key, "state": "pairing"})
        peer._set_fingerprint()
        peer.company_body_id._notify_role("secretary", _("Another system has presented its code: compare the fingerprint by phone."))
        return peer

    def action_confirm_fingerprint(self):
        """The secretary has read the numbers to the other one, and they match."""
        self.check_access("write")
        self._check_can_manage()
        self._check_other_system()
        for peer in self.sudo():
            if peer.state != "pairing":
                raise UserError(_("There is no fingerprint to compare now."))
            peer.local_confirmed = True
            peer._refresh_state()
            peer._trigger_soon()
        return True

    def _refresh_state(self):
        for peer in self:
            if peer.state == "pairing" and peer.local_confirmed and peer.remote_confirmed:
                peer.state = "confirmed"
                peer._after_connected()

    def _after_connected(self):
        """Hook: both systems trust each other from now on."""
        self.company_body_id._notify_role("secretary", _("The connection with the other system works."))

    def action_suspend(self):
        """Cut the connection at once. It needs a new pairing to work again."""
        self.check_access("write")
        self._check_can_manage()
        if self.filtered(lambda p: p.state in ("draft", "revoked")):
            raise UserError(_("The connection is not open."))
        self.sudo()._cut("suspended")
        return True

    def action_revoke(self):
        """Close it for good."""
        self.check_access("write")
        self._check_can_manage()
        for peer in self.sudo():
            peer._cut("revoked")
            peer._pending("out")._abandon(_("The connection has been closed."))
            key, peer.key_id = peer.key_id, False
            key.unlink()  # nothing will be signed with it again
        return True

    def _cut(self, state):
        """The other key stays, only to log who tries: it opens nothing."""
        self.write({"state": state, "code_hash": False, "code_expires": False, "local_confirmed": False, "remote_confirmed": False})

    # Signing ---------------------------------------------------------------------

    def _sign_letter(self, document):
        """The letter that travels: who sends it, the text and its signature."""
        self.ensure_one()
        key = self.sudo().key_id
        signature = key._sign(envelope.CONTEXT + document.encode(), formatting="base64").decode()
        return {"sender": self.sudo().local_uuid, "document": document, "signature": signature}

    @api.model
    def _verify(self, document, signature, key):
        """Whether whoever has ``key`` signed exactly this text."""
        try:
            der = base64.b64decode(key, validate=True)
            # An Ed25519 key and nothing else: the prefix says what it is.
            if len(der) != 44 or not der.startswith(bytes.fromhex("302a300506032b6570032100")):
                return False
            pem = b"-----BEGIN PUBLIC KEY-----\n" + base64.b64encode(der) + b"\n-----END PUBLIC KEY-----\n"
            return self.env["certificate.key"].sudo()._verify_with_key(envelope.CONTEXT + document.encode(), signature, base64.b64encode(pem))
        except (ValueError, TypeError, UserError):
            return False

    # What arrives (superior body) --------------------------------------------------

    @api.model
    def _answer_letter(self, raw):
        """Read a letter that has come through the public address.

        Everything that is not right raises ``EnvelopeError``, which the
        controller answers always in the same way.

        :return: the letter with the signed answer.
        """
        sender, document, signature = envelope.split(envelope.load(raw))
        peer = self.sudo().search([("remote_uuid", "=", sender), ("role", "=", "subordinate")], order="id desc", limit=1)
        if not peer:
            if len(document) > envelope.MAX_PAIRING:
                raise EnvelopeError("unknown sender")
            data = envelope.open_document(document)
            if data["sender"] != sender:
                raise EnvelopeError("another sender")
            peer = self._accept_pairing(sender, data, document, signature)
            return peer._sign_answer(data, {"public_key": peer._get_public_key()})
        if not self._verify(document, signature, peer.remote_key):
            raise peer._refuse(_("The signature is not valid."), "signature")
        if peer.state not in OPEN_STATES:
            raise peer._refuse(_("The connection is not open."), "connection not open")
        try:
            data = envelope.open_document(document)
        except EnvelopeError as error:
            raise peer._refuse(_("The envelope is not valid or its time has passed."), str(error)) from error
        if data["sender"] != sender or data["recipient"] != peer.local_uuid or data["reply_to"]:
            raise peer._refuse(_("The document is for another system."), "recipient")
        # One at a time: two copies of a document cannot enter together.
        if not peer.try_lock_for_update():
            raise ConnectionError("busy")
        if not self.env["fraternity.exchange.nonce"].sudo()._use(peer, data["nonce"]):
            raise peer._refuse(_("The document has been sent twice by somebody else."), "replay")
        peer.write({"last_contact": fields.Datetime.now(), "last_error": False})
        return peer._sign_answer(data, peer._process(data, base64.b64encode(signature).decode()))

    def _refuse(self, reason, log):
        """Keep it, and return the error to raise."""
        self.ensure_one()
        self.env["fraternity.exchange.message"]._log_rejection(self, reason)
        error = EnvelopeError(log)
        error.keep = True  # the note above must stay
        return error

    def _sign_answer(self, data, payload):
        self.ensure_one()
        text = envelope.build(self.local_uuid, self.remote_uuid, "answer", payload, reply_to=data["uuid"], nonce=data["nonce"])
        return self._sign_letter(text)

    def _process(self, data, signature):
        self.ensure_one()
        if data["type"] == "poll":
            return self._process_poll(data["payload"])
        if self.state != "confirmed":
            raise self._refuse(_("The fingerprint has not been compared yet."), "not confirmed")
        return {"answer": self.env["fraternity.exchange.message"]._receive(self, data, signature)}

    def _process_poll(self, payload):
        """The body below asks what there is for it, and says what it received."""
        try:
            self.env["fraternity.exchange.registry"]._validate_fields(self._get_poll_fields(), payload, "poll")
        except ValidationError as error:
            raise self._refuse(_("The envelope is not valid or its time has passed."), str(error)) from error
        if payload["confirmed"] and not self.remote_confirmed:
            self.remote_confirmed = True
            self._refresh_state()
        if self.state != "confirmed":
            return {"confirmed": self.local_confirmed, "letters": [], "more": False}
        messages = self._pending("out")
        for answer in payload["answers"]:
            for message in messages.filtered(lambda m, answer=answer: m.uuid == answer["uuid"]):
                message._register_answer(answer)
        if not self._pending("out"):
            self._collect()
        letters, size, waiting = [], 0, self._pending("out")
        for message in waiting:
            size += len(message.content)
            if letters and (len(letters) >= MAX_BATCH or size > envelope.MAX_CONTENT):
                break
            letters.append(self._sign_letter(message._build_document()))
            message.write({"state": "sent", "attempts": message.attempts + 1})
        return {"confirmed": True, "letters": letters, "more": len(letters) < len(waiting)}

    @api.model
    def _get_answer_fields(self):
        return {
            "uuid": {"type": "uuid", "label": "", "required": True},
            "state": {"type": "code", "label": "", "required": True, "choices": ["acknowledged", "rejected"]},
            "sha256": {"type": "code", "label": "", "required": True},
            "error": {"type": "text", "label": "", "max": 2000},
        }

    @api.model
    def _get_poll_fields(self):
        return {
            "confirmed": {"type": "bool", "label": "", "required": True},
            "answers": {"type": "list", "label": "", "required": True, "max": 100, "fields": self._get_answer_fields()},
        }

    def _dispatch(self, kind, payload):
        """Give a document to the model that reads it."""
        self.ensure_one()
        Registry = self.env["fraternity.exchange.registry"].with_company(self.company_id)
        declared = Registry._get_types().get(kind)
        if not declared or declared["direction"] != ("up" if self.role == "subordinate" else "down"):
            raise UserError(_("This kind of document is not accepted."))
        self._check_other_system()
        Registry._validate(kind, payload)
        getattr(Registry.env[declared["model"]].sudo(), declared["reader"])(payload, self.body_id)

    # What leaves (body below) --------------------------------------------------------

    def _post(self, document):
        """Send a letter to the address of the connection, and to no other.

        :return: the letter of the answer, not verified yet.
        """
        self.ensure_one()
        local = self._allows_local()
        try:
            base = envelope.check_url(self.url, local)
            envelope.check_host(base, local)
            with envelope.open_session() as session, session.post(
                base + envelope.PATH,
                data=envelope.canonical(self._sign_letter(document)).encode(),
                headers={"Content-Type": "application/json", "User-Agent": "fraternity-exchange/1"},
                timeout=(10, 60),
                allow_redirects=False,
                stream=True,
            ) as response:
                if response.status_code != 200:
                    raise EnvelopeError(f"status {response.status_code}")
                raw = b""
                for chunk in response.iter_content(65536):
                    raw += chunk
                    if len(raw) > envelope.MAX_ANSWER:
                        raise EnvelopeError("answer too big")
            answer = envelope.load(raw)
            envelope.split(answer)
            return answer
        except requests.RequestException as error:
            _logger.info("Exchange: peer %s cannot be reached: %s", self.id, type(error).__name__)
            raise UserError(_("The other system cannot be reached now. It will be tried again.")) from error
        except EnvelopeError as error:
            _logger.warning("Exchange: peer %s did not accept or answer well: %s", self.id, error)
            raise UserError(
                _("The other system did not accept the document. Check the address, the clocks of both systems, and whether the connection is suspended there.")
            ) from error

    def _open_answer(self, answer, document, pairing=False):
        """The envelope of the answer to ``document``, verified.

        :param pairing: the answer brings the key with which it is signed.
        """
        try:
            sent = envelope.load(document)
            sender, text, signature = envelope.split(answer)
            key = envelope.load(text)["payload"]["public_key"] if pairing else self.remote_key
            if not self._verify(text, signature, key):
                raise EnvelopeError("signature")
            data = envelope.open_document(text)
            expected = {
                "sender": sender if pairing else self.remote_uuid,
                "recipient": self.local_uuid,
                "type": "answer",
                "reply_to": sent["uuid"],
                "nonce": sent["nonce"],
            }
            if any(data[name] != value for name, value in expected.items()) or data["sender"] != sender:
                raise EnvelopeError("not the answer to this")
            return data
        except (EnvelopeError, KeyError, TypeError) as error:
            _logger.warning("Exchange: peer %s gave an answer that is not valid: %s", self.id, error)
            raise UserError(_("The answer does not come from the system that was recognised.")) from error

    def _send(self, message):
        """Deliver a document and keep its acknowledgement."""
        document = message._build_document()
        data = self._open_answer(self._post(document), document)
        answer = data["payload"].get("answer")
        try:
            self.env["fraternity.exchange.registry"]._validate_fields(self._get_answer_fields(), answer, "answer")
        except ValidationError as error:
            raise UserError(_("The answer does not come from the system that was recognised.")) from error
        if answer["uuid"] != message.uuid:
            raise UserError(_("The answer does not come from the system that was recognised."))
        message._register_answer(answer)

    def _poll(self):
        """Say that we are here, and take what waits for this body.

        What is taken now is acknowledged in the next call, once it is saved:
        the other system erases what it knows that has arrived.

        :return: True if another call is needed soon.
        """
        Message = self.env["fraternity.exchange.message"].sudo()
        received = Message.search([("peer_id", "=", self.id), ("direction", "=", "in"), ("type", "!=", "refused"), ("answered", "=", False)], limit=100)
        document = envelope.build(
            self.local_uuid, self.remote_uuid, "poll", {"confirmed": self.local_confirmed, "answers": [m._get_answer() for m in received]}
        )
        payload = self._open_answer(self._post(document), document)["payload"]
        if set(payload) != {"confirmed", "letters", "more"} or not isinstance(payload["letters"], list):
            raise UserError(_("The answer does not come from the system that was recognised."))
        received.answered = True
        before = self.state
        if payload["confirmed"] is True and not self.remote_confirmed:
            self.remote_confirmed = True
            self._refresh_state()
        if self.state != "confirmed":
            return False
        for letter in payload["letters"]:
            self._take_letter(letter)
        return bool(payload["letters"]) or before != "confirmed"

    def _take_letter(self, letter):
        try:
            sender, document, signature = envelope.split(letter)
            if sender != self.remote_uuid or not self._verify(document, signature, self.remote_key):
                raise EnvelopeError("signature")
            data = envelope.open_document(document)
            if data["sender"] != sender or data["recipient"] != self.local_uuid or data["reply_to"]:
                raise EnvelopeError("recipient")
            if not self.env["fraternity.exchange.nonce"].sudo()._use(self, data["nonce"]):
                raise EnvelopeError("replay")
        except EnvelopeError as error:
            _logger.warning("Exchange: peer %s sent a letter that is not valid: %s", self.id, error)
            self.env["fraternity.exchange.message"]._log_rejection(self, _("The signature is not valid."))
            return
        self.env["fraternity.exchange.message"]._receive(self, data, letter["signature"])

    def _synchronise(self, force=False):
        """Send what waits, in order, and take what there is for this body.

        If something fails here it is safe to repeat all of it: the other
        system gives the same acknowledgement and changes nothing.
        """
        for peer in self.sudo():
            if peer.role != "superior" or peer.state not in OPEN_STATES or not peer.local_confirmed:
                continue
            if not peer.try_lock_for_update():
                continue
            peer = peer.with_company(peer.company_id)
            now = fields.Datetime.now()
            try:
                if peer.state == "confirmed":
                    peer._collect()
                    for message in peer._pending("out"):
                        if message.next_attempt > now and not force:
                            break  # in order: a correction does not arrive before the original
                        try:
                            peer._send(message)
                        except UserError as error:
                            message._register_failure(str(error))
                            raise
                if peer._poll():
                    peer._trigger_soon()
                peer.write({"last_contact": now, "last_error": False})
            except UserError as error:
                peer.last_error = str(error)

    def _collect(self):
        """Hook: queue what is new since the last time."""
        Library = self.env["fraternity.exchange.library"]
        for peer in self:
            if peer.role == "superior":
                self.env["fraternity.peer.snapshot"]._collect(peer)
                Library._collect_receipts(peer)
            else:
                Library._collect_publications(peer)
                self.env["fraternity.peer.invoice"]._collect(peer)
                self.env["fraternity.return"]._collect_register(peer)

    def _trigger_soon(self):
        self.env.ref("fraternity_exchange.ir_cron_exchange").sudo()._trigger()

    def action_synchronise(self):
        self.ensure_one()
        self.check_access("read")
        self._check_can_manage()
        self._synchronise(force=True)
        return {"type": "ir.actions.client", "tag": "soft_reload"}

    @api.model
    def _cron_synchronise(self):
        self.search([("role", "=", "superior"), ("state", "in", OPEN_STATES)])._synchronise()

    def action_open_messages(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Documents"),
            "res_model": "fraternity.exchange.message",
            "view_mode": "list,form",
            "domain": [("peer_id", "=", self.id)],
        }

    def action_open_snapshot(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Consultation Copy"),
            "res_model": "fraternity.peer.snapshot",
            "view_mode": "list,form",
            "domain": [("peer_id", "=", self.id)],
        }

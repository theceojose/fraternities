import base64
import json
import uuid

from cryptography.hazmat.primitives.asymmetric import ed25519
from dateutil.relativedelta import relativedelta

from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import HttpCase, tagged
from odoo.tools import mute_logger

from .. import envelope
from ..controllers.main import MAX_REFUSED, limiter
from .common import ExchangeCommon, FakeSystem, rsa_public_key

REFUSED = b'{"error": "refused"}'
LOGGERS = ("odoo.addons.fraternity_exchange.controllers.main", "odoo.addons.fraternity_exchange.models.fraternity_exchange_message", "odoo.http")


@tagged("post_install", "-at_install")
class TestRoute(ExchangeCommon, HttpCase):
    def setUp(self):
        super().setUp()
        limiter.clear()
        self.addCleanup(limiter.clear)

    @mute_logger(*LOGGERS)
    def _send(self, letter, **options):
        data = letter if isinstance(letter, (bytes, str)) else json.dumps(letter)
        response = self.url_open(envelope.PATH, method="POST", data=data, headers={"Content-Type": "application/json", **options.pop("headers", {})}, **options)
        self.env.invalidate_all()
        return response

    def _assert_refused(self, letter, reason=""):
        response = self._send(letter)
        self.assertEqual((response.status_code, response.content), (403, REFUSED), reason)

    def _deliver(self, other, kind, payload, **options):
        """Send a document and read its signed acknowledgement."""
        response = self._send(other.letter(kind, payload, **options))
        self.assertEqual(response.status_code, 200)
        return other.open(response.json())["payload"]["answer"]

    # Pairing -------------------------------------------------------------------------

    def _new_code(self, peer):
        return self._as(peer, self.user_grand).action_new_code()["params"]["title"].split(": ")[1]

    def _pair_letter(self, other, code, **values):
        document = envelope.build(other.uuid, None, "pair", {"code": code, "public_key": other.public_key(), **values})
        return other.sign(document)

    def test_pairing(self):
        peer = self._as(self.env["fraternity.peer"], self.user_grand).create({"role": "subordinate", "body_id": self.lodge_c.id})
        self.assertEqual(peer.company_id, self.grand.company_id)
        code, other = self._new_code(peer), FakeSystem()
        self.assertEqual(peer.state, "waiting")
        self.assertNotIn(code.replace("-", ""), str(self.env["fraternity.peer"].browse(peer.id).read()).upper())
        self._assert_refused(self._pair_letter(other, "AAAAA-BBBBB-CCCCC-DDDDD"))
        self._assert_refused(self._pair_letter(other, code, public_key=FakeSystem().public_key()), "it has not the key it presents")
        self._assert_refused(self._pair_letter(other, code, public_key=rsa_public_key()), "another kind of key")
        self._assert_refused(self._pair_letter(other, code, more=1))
        self._assert_refused(self._pair_letter(other, None))
        self.assertEqual(peer.state, "waiting")
        response = self._send(self._pair_letter(other, code))
        self.assertEqual(response.status_code, 200)
        data = other.open(response.json())
        other.other, other.other_key = data["sender"], ed25519.Ed25519PublicKey.from_public_bytes(base64.b64decode(data["payload"]["public_key"])[12:])
        self.assertEqual(peer.state, "pairing")
        expected = envelope.fingerprint((other.uuid, other.public_key()), (data["sender"], data["payload"]["public_key"]))
        self.assertEqual(peer.fingerprint, expected)
        self._assert_refused(self._pair_letter(FakeSystem(), code), "the code works once")
        # Nothing is accepted yet.
        self._assert_refused(other.letter("request", self._request_payload()))
        self.assertFalse(self.env["fraternity.request"].search([("body_id", "=", self.lodge_c.id)]))
        poll = other.open(self._send(other.letter("poll", {"confirmed": True, "answers": []})).json())["payload"]
        self.assertEqual(poll, {"confirmed": False, "letters": [], "more": False})
        self.assertEqual((peer.state, peer.remote_confirmed), ("pairing", True))
        peer.action_confirm_fingerprint()
        self.assertEqual(peer.state, "confirmed")
        self.assertEqual(self._deliver(other, "request", self._request_payload())["state"], "acknowledged")

    def test_an_expired_code(self):
        peer = self.env["fraternity.peer"].create({"role": "subordinate", "body_id": self.lodge_c.id})
        code = self._new_code(peer)
        peer.code_expires = fields.Datetime.now() - relativedelta(minutes=1)
        self._assert_refused(self._pair_letter(FakeSystem(), code))

    def test_a_new_code_cancels_the_old_connection(self):
        peer, other = self._open_peer()
        with self.assertRaises(UserError):
            self._new_code(peer)
        self._as(peer, self.user_grand).action_suspend()
        self._assert_refused(other.letter("request", self._request_payload()))
        self.assertEqual((peer.message_ids.type, peer.message_ids.state), ("refused", "rejected"), "and it is recorded")
        code = self._new_code(peer)
        self._assert_refused(other.letter("request", self._request_payload()))
        response = self._send(self._pair_letter(FakeSystem(), code))
        self.assertEqual(response.status_code, 200)

    # Letters ------------------------------------------------------------------------------

    def test_a_document_enters_once(self):
        peer, other = self._open_peer()
        payload, identifier = self._request_payload(), str(uuid.uuid4())
        first = self._deliver(other, "request", payload, identifier=identifier)
        self.assertEqual((first["state"], first["sha256"]), ("acknowledged", envelope.digest(envelope.canonical(payload))))
        request = self.env["fraternity.request"].search([("uuid", "=", payload["uuid"])])
        self.assertEqual((request.body_id, request.state, request.superior_body_id), (self.lodge_c, "sent", self.grand))
        self.assertEqual(self._deliver(other, "request", payload, identifier=identifier), first, "the same acknowledgement")
        self.assertEqual(self.env["fraternity.request"].search_count([("body_id", "=", self.lodge_c.id)]), 1)
        self.assertEqual(self._deliver(other, "request", payload)["state"], "acknowledged", "the same request in another document")
        self.assertEqual(self.env["fraternity.request"].search_count([("body_id", "=", self.lodge_c.id)]), 1)
        changed = self._deliver(other, "request", {**payload, "subject_name": "Another"}, identifier=identifier)
        self.assertEqual(changed["state"], "rejected")
        self.assertEqual(request.subject_name, "Gema Sur Paz")

    def test_letters_that_are_refused(self):
        peer, other = self._open_peer()
        good = other.letter("request", self._request_payload())
        thief = FakeSystem()
        cases = {
            "forged": other.letter("request", self._request_payload(), key=thief.key),
            "changed": {**good, "document": good["document"].replace("Gema", "Gala")},
            "unknown sender": {**good, "sender": thief.uuid},
            "recipient": other.letter("request", self._request_payload(), change={"recipient": thief.uuid}),
            "no recipient": other.letter("request", self._request_payload(), change={"recipient": None}),
            "sender inside": other.letter("request", self._request_payload(), change={"sender": thief.uuid}),
            "old": other.letter("request", self._request_payload(), change={"date": "2020-01-01T00:00:00Z"}),
            "future": other.letter("request", self._request_payload(), change={"date": "2090-01-01T00:00:00Z"}),
            "an answer": other.letter("request", self._request_payload(), reply_to=str(uuid.uuid4())),
            "not canonical": other.sign(good["document"].replace(":", ": ", 1)),
        }
        for reason, letter in cases.items():
            self._assert_refused(letter, reason)
        self.assertFalse(self.env["fraternity.request"].search([("body_id", "=", self.lodge_c.id)]))
        self.assertEqual(len(peer.message_ids.filtered(lambda m: m.state == "rejected")), len(cases) - 1, "all but the unknown one are recorded")
        self.assertEqual(self._send(good).status_code, 200)
        self._assert_refused(good, "the same letter twice")

    def test_the_context_of_the_signature(self):
        """A signature of the same key for something else opens nothing."""
        _peer, other = self._open_peer()
        letter = other.letter("request", self._request_payload())
        bare = base64.b64encode(other.key.sign(letter["document"].encode())).decode()
        self._assert_refused({**letter, "signature": bare})

    def test_documents_that_are_rejected(self):
        peer, other = self._open_peer()
        request = self._request_payload()
        for kind, payload in (
            ("request", {**request, "vote": "yes"}),
            ("request", {**request, "kind": "everything"}),
            ("request", {**request, "state": "granted"}),
            ("request", {**request, "body_id": self.lodge_a.id}),
            ("request", {}),
            ("request.answer", {"uuid": request["uuid"], "state": "granted", "date": "2026-01-01"}),
            ("register", {"members": []}),
            ("res.users", {"login": "x"}),
            ("invoice", {}),
            ("file.answer", {"uuid": str(uuid.uuid4()), "state": "answered", "file": "AAAA"}),
        ):
            answer = self._deliver(other, kind, payload)
            self.assertEqual(answer["state"], "rejected", kind)
            self.assertTrue(answer["error"])
        self.assertFalse(self.env["fraternity.request"].search([("body_id", "=", self.lodge_c.id)]))
        self.assertEqual(len(peer.message_ids.filtered(lambda m: m.state == "rejected")), 10)

    def test_a_lodge_does_not_speak_for_another(self):
        """The body comes from the key. What it says of others changes nothing."""
        _peer, other = self._open_peer()
        foreign = self.env["fraternity.request"].create({"body_id": self.lodge_a.id, "kind": "other", "reason": "Ours"})
        foreign.action_send()
        self._deliver(other, "request.cancel", {"uuid": foreign.uuid})
        self.assertEqual(foreign.state, "sent")
        answer = self._deliver(other, "request", self._request_payload(uuid=foreign.uuid))
        self.assertEqual(answer["state"], "rejected")
        member = self.master_a
        membership = self._membership(member, self.lodge_a)
        person = {**self._person("1001", member.name), "membership_uuid": membership.uuid, "member_uuid": member.uuid}
        self._deliver(other, "return", self._return_payload(movement=[self._movement_line(person, "resignation", str(self.day))]))
        record = self.env["fraternity.return"].search([("body_id", "=", self.lodge_c.id)])
        record._check_register()
        self.assertIn("identifier is already in use", record.line_ids.error)
        self.assertEqual(membership.state, "active")

    def test_poll_delivers_and_repeats_until_acknowledged(self):
        peer, other = self._open_peer()
        payload = self._request_payload()
        self._deliver(other, "request", payload)
        request = self.env["fraternity.request"].search([("uuid", "=", payload["uuid"])])
        request._grant("GL-5", {"number": "7001"})
        message = peer.message_ids.filtered(lambda m: m.type == "request.answer")
        self.assertEqual(message.state, "pending")

        def poll(*answers):
            return other.open(self._send(other.letter("poll", {"confirmed": True, "answers": list(answers)})).json())["payload"]["letters"]

        letters = [other.open(letter) for letter in poll()]
        self.assertEqual([letter["type"] for letter in letters], ["request.answer"])
        self.assertEqual((letters[0]["payload"]["number"], letters[0]["payload"]["reference"]), ("7001", "GL-5"))
        self.assertEqual(message.state, "sent", "delivered is not acknowledged")
        self.assertEqual(len(poll()), 1, "until it is acknowledged it comes again")
        answer = {"uuid": letters[0]["uuid"], "state": "acknowledged", "sha256": message.sha256, "error": None}
        self.assertEqual(poll(answer), [])
        self.assertEqual((message.state, message.sudo().content), ("acknowledged", False))
        for payload in ({"confirmed": True}, {"confirmed": "yes", "answers": []}, {"confirmed": True, "answers": [{**answer, "state": "maybe"}]}):
            self._assert_refused(other.letter("poll", payload))

    # The door --------------------------------------------------------------------------------

    def test_without_https_nothing_is_read(self):
        _peer, other = self._open_peer()
        self.env["ir.config_parameter"].set_param("fraternity_exchange.allow_local_http", False)
        self._assert_refused(other.letter("request", self._request_payload()))

    def test_a_header_does_not_make_it_https(self):
        _peer, other = self._open_peer()
        self.env["ir.config_parameter"].set_param("fraternity_exchange.allow_local_http", False)
        for headers in ({"X-Forwarded-Proto": "https"}, {"Forwarded": "proto=https"}, {"X-Forwarded-For": "127.0.0.1", "X-Forwarded-Host": "x"}):
            response = self._send(other.letter("request", self._request_payload()), headers=headers)
            self.assertEqual((response.status_code, response.content), (403, REFUSED))

    def test_strange_letters(self):
        """What a parser takes in different ways."""
        peer, other = self._open_peer()
        good = other.letter("request", self._request_payload())
        text = good["document"]
        strange = {
            "half of a character": json.dumps({**good, "document": "\ud800"}),
            "half of a character inside": json.dumps(other.sign(text.replace("Gema", "\\ud800"))),
            "an enormous number": json.dumps(other.sign(text.replace('"revision":1', '"revision":' + "9" * 5000))),
            "infinite": json.dumps(other.sign(text.replace('"revision":1', '"revision":1e999'))),
            "a repeated name": json.dumps(other.sign(text.replace('"revision":1', '"revision":1,"revision":2'))),
            "a list as a letter": json.dumps([good]),
            "a repeated name outside": '{"sender":"x",' + json.dumps(good)[1:-1] + ',"document":"{}"}',
            "a signature in two lines": json.dumps({**good, "signature": good["signature"][:44] + "\n" + good["signature"][44:]}),
            "a signature with spaces": json.dumps({**good, "signature": good["signature"][:-2] + "  "}),
            "UTF-16": json.dumps(good).encode("utf-16"),
        }
        for reason, letter in strange.items():
            limiter.clear()
            self._assert_refused(letter, reason)
        self.assertFalse(self.env["fraternity.request"].search([("body_id", "=", self.lodge_c.id)]))
        # A zero that is well written, for a document that is valid in all the rest.
        limiter.clear()
        answer = self._deliver(other, "request", self._request_payload(subject_name="a\x00b"))
        self.assertEqual(answer["state"], "rejected")
        self.assertEqual(peer.state, "confirmed")

    def test_only_json_by_post(self):
        self.assertIn(self.url_open(envelope.PATH).status_code, (404, 405))
        _peer, other = self._open_peer()
        letter = json.dumps(other.letter("request", self._request_payload()))
        self.assertEqual(self._send(letter, headers={"Content-Type": "text/plain"}).status_code, 403)
        self.assertEqual(self._send("").status_code, 403)
        response = self._send(letter)
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("session_id", response.cookies)

    def test_too_big(self):
        response = self._send(b"1" * (envelope.MAX_BYTES + 1))
        self.assertEqual(response.status_code, 413)

    def test_whoever_insists_waits(self):
        for _attempt in range(MAX_REFUSED):
            self._assert_refused(b"{}")
        self.assertEqual(self._send(b"{}").status_code, 429)

    def test_the_answers_are_the_same_for_all(self):
        peer, other = self._open_peer()
        known = self._send(other.letter("request", self._request_payload(), key=FakeSystem().key))
        unknown = self._send(FakeSystem().sign("{}"))
        peer.state = "revoked"
        closed = self._send(other.letter("request", self._request_payload()))
        self.assertEqual({(r.status_code, r.content) for r in (known, unknown, closed)}, {(403, REFUSED)})

    def test_nobody_reads_the_private_keys(self):
        peer, _other = self._open_peer()
        admin = self.env.ref("base.user_admin")
        key = peer.key_id
        self.assertTrue(key.pem_key)
        for field in ("content", "pem_key"):
            with self.assertRaises(AccessError):
                key.with_user(admin).with_context(allowed_company_ids=(admin.company_ids | key.company_id).ids).read([field])
        files = self.env["ir.attachment"].sudo().search([("res_model", "=", key._name), ("res_id", "=", key.id), ("res_field", "!=", False)])
        self.assertTrue(files)
        for file in files:
            with self.assertRaises(AccessError):
                file.with_user(admin).with_context(allowed_company_ids=(admin.company_ids | key.company_id).ids).read(["raw"])
        for user in (admin, self.user_grand):
            for field in ("key_id", "code_hash", "remote_key", "local_uuid", "remote_uuid"):
                with self.assertRaises(AccessError):
                    self._as(peer, user).read([field])

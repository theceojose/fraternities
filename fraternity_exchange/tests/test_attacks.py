import base64
import json
import uuid
from unittest.mock import patch

from dateutil.relativedelta import relativedelta

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import HttpCase, tagged
from odoo.tools import mute_logger

from odoo.addons.base.tests.test_ir_cron import CronMixinCase

from .. import envelope
from ..controllers.main import limiter
from .common import ExchangeCommon, FakeSystem

MESSAGE = "odoo.addons.fraternity_exchange.models.fraternity_exchange_message"
REGISTER = "odoo.addons.fraternity_exchange.models.fraternity_return_register"


@tagged("post_install", "-at_install")
class TestHostileLodge(ExchangeCommon):
    """What a lodge with its own Odoo writes in its returns, to get more than its own."""

    def setUp(self):
        super().setUp()
        self.peer, self.other = self._open_peer()
        self.gema = self._person("8001", "Gema Sur Paz")

    def _receive(self, *lines, kind="movements", **values):
        names = {"movement": [], "degree": [], "officer": [], "count": [], "member": []}
        for name, line in lines:
            names[name].append(line)
        payload = self._return_payload(kind, **{**names, **values})
        self.env["fraternity.exchange.registry"]._validate("return", payload)
        record = self.env["fraternity.return"]._from_payload(payload, self.lodge_c)
        record._check_register()
        return record

    def _load(self, *people):
        lines = [("movement", self._movement_line(person)) for person in people or [self.gema]]
        lines.append(("degree", self._degree_line((people or [self.gema])[0], self.degree_1)))
        record = self._receive(*lines)
        self.assertFalse(record.line_ids.filtered("error"), record.line_ids.mapped("error"))
        record._accept()
        # As if some days had passed since then.
        record.sent_date -= relativedelta(days=30)
        return record

    def _find(self, person):
        return self.env["fraternity.membership"].with_context(active_test=False).search([("uuid", "=", person["membership_uuid"])])

    def _request(self, kind, **values):
        request = self.env["fraternity.request"]._from_payload(self._request_payload(kind=kind, **values), self.lodge_c)
        return request

    def test_the_degree_of_another_lodge_is_not_cancelled(self):
        """Diego is of lodge A, and joins this one too."""
        person = self._person("1004", "Diego Norte Gil")
        self._receive(("movement", self._movement_line(person, membership_kind="secondary")))._accept()
        award = self.novice_a.award_ids
        self.assertEqual((award.body_id, award.state), (self.lodge_a, "done"))
        record = self._receive(("degree", self._degree_line(person, self.degree_1, cancelled=True)))
        self.assertIn("another body", record.line_ids.error or "")
        with self.assertRaises(ValidationError):
            record._accept()
        self.assertEqual(award.state, "done")

    def test_a_person_of_another_lodge_with_another_name(self):
        """Whoever reviews would read one name and join another person."""
        person = {**self._person(None, "Nobody Sur Mar"), "member_uuid": self.master_a.uuid}
        record = self._receive(("movement", self._movement_line(person, membership_kind="secondary")))
        self.assertIn("another person", record.line_ids.error or "")
        self.assertEqual(len(self.master_a.membership_ids), 1)

    def test_an_authorization_serves_for_its_person_and_its_movement(self):
        hugo = self._person("8002", "Hugo Sur Rey")
        self._load(self.gema, hugo)
        self._request("movement", subject_uuid=self.gema["member_uuid"], movement_type=self.type_authorized.code)._grant("GL-9")
        for person, code, problem in (
            (hugo, self.type_authorized.code, True),
            (self.gema, self.type_authorized.code, False),
        ):
            line = self._movement_line(person, code, str(self.day), authorization="GL-9")
            record = self._receive(("movement", line))
            self.assertEqual("asked for" in (record.line_ids.error or ""), problem, record.line_ids.error)
        other = self.type_authorized.copy({"code": "relight_twice", "name": "Another"})
        record = self._receive(("movement", self._movement_line(self.gema, other.code, str(self.day), authorization="GL-9")))
        self.assertIn("asked for", record.line_ids.error or "")

    def test_a_number_given_to_somebody_else(self):
        self._request("registration")._grant("GL-1", {"number": "8001"})
        line = self._movement_line({**self.gema, "member_name": "Pablo Otro Mar"}, self.type_admission.code, str(self.day))
        record = self._receive(("movement", line))
        self.assertIn("was not given", record.line_ids.error or "")

    def test_a_dispensation_serves_for_its_person_and_its_degree(self):
        hugo = self._person("8002", "Hugo Sur Rey")
        self._load(self.gema, hugo)
        request = self._request("dispensation", subject_uuid=hugo["member_uuid"], degree=self.env["fraternity.exchange.document"]._exchange_key(self.degree_2))
        request._grant("D-1")
        self._find(self.gema).member_id.award_ids.date = self.day
        line = self._degree_line(self.gema, self.degree_2, day=str(self.day), initial_load=False, dispensation="D-1")
        record = self._receive(("degree", line))
        self.assertTrue(record.line_ids.error)

    def test_a_new_fact_is_not_declared_as_an_old_one(self):
        """What comes "from an earlier register" waits for nothing and asks for nothing."""
        self._load()
        self._find(self.gema).member_id.award_ids.date = self.day
        today = str(self.today)
        nina = self._person("8003", "Nina Sur Sol")
        record = self._receive(
            ("degree", self._degree_line(self.gema, self.degree_2, day=today, initial_load=True)),
            ("movement", self._movement_line(nina, "initial", today)),
        )
        self.assertEqual(len(record.line_ids.filtered("error")), 2, record.line_ids.mapped("error"))
        # Something forgotten in the first load can still be declared, with its date.
        record = self._receive(("movement", self._movement_line(nina)), ("degree", self._degree_line(self.gema, self.degree_2)))
        self.assertFalse(record.line_ids.filtered("error"), record.line_ids.mapped("error"))
        self.assertIn("earlier register", record.line_ids[1].description)

    def test_whoever_has_left_receives_no_degree(self):
        self._load()
        self._receive(("movement", self._movement_line(self.gema, "resignation", str(self.day))))._accept()
        record = self._receive(("degree", self._degree_line(self.gema, self.degree_2)))
        self.assertIn("not a member", record.line_ids.error or "")

    @mute_logger(REGISTER)
    def test_a_strange_line_does_not_stop_the_rest(self):
        """An error that nobody expects is of its line, and not of the job that checks everything."""
        Return = type(self.env["fraternity.return"])
        with patch.object(Return, "_apply_degree", side_effect=OverflowError("date value out of range")):
            record = self._receive(("movement", self._movement_line(self.gema)), ("degree", self._degree_line(self.gema, self.degree_1)))
        self.assertFalse(record.check_pending)
        self.assertEqual([bool(line.error) for line in record.line_ids], [False, True])
        self.assertNotIn("out of range", record.line_ids[1].error)

    def test_dates_at_the_end_of_time(self):
        self._load()
        for code in ("leave", "suspension"):
            line = self._movement_line(self.gema, code, str(self.day), date_end="9999-12-31")
            self.assertFalse(self._receive(("movement", line)).check_pending)

    def test_the_result_of_the_check_is_not_typed(self):
        """A lodge of this same system: it would approve itself before the review."""
        for model, values in (
            ("fraternity.return", {"register_note": "Everything is right"}),
            ("fraternity.return", {"check_pending": True}),
            ("fraternity.return", {"from_outside": True}),
            ("fraternity.request", {"from_outside": True}),
        ):
            with self.assertRaises(AccessError, msg=str(values)):
                self._rpc(self.user_secretary_a, model, "create", {"body_id": self.lodge_a.id, **values})
            context = {f"default_{name}": value for name, value in values.items()}
            new = self._rpc(self.user_secretary_a, model, "create", [{"body_id": self.lodge_a.id}], context=context)
            record = self.env[model].browse(new)
            self.assertFalse(any(record[name] for name in values), str(values))
            with self.assertRaises(AccessError):
                self._rpc(self.user_secretary_a, model, "write", record.ids, values)

    def test_a_notice_that_was_sent_does_not_change(self):
        Notice = self.env["fraternity.peer.invoice"]
        line = {"name": "Members", "quantity": 1, "price": 8.0}
        sent, draft = (Notice.create({"peer_id": self.peer.id, "name": name, "line_ids": [(0, 0, line)]}) for name in ("CAP/1", "CAP/2"))
        sent.action_send()
        purser = self._create_officer_user("purser.grand", self.grand, "treasurer")
        for method, args in (
            ("create", [{**line, "invoice_id": sent.id}]),
            ("write", [draft.line_ids.ids, {"invoice_id": sent.id}]),
            ("write", [sent.line_ids.ids, {"quantity": 5}]),
            ("unlink", [sent.line_ids.ids]),
        ):
            with self.assertRaises(UserError, msg=f"{method} {args}"):
                self._rpc(purser, "fraternity.peer.invoice.line", method, *args)
        self.assertEqual(sent.amount, 8.0)

    def test_the_hidden_fields_are_no_filter_either(self):
        """Neither the order, nor the groups: each answer would tell a letter of the secret."""
        user, name = self.user_grand, "fraternity.peer"
        for field in ("code_hash", "local_uuid", "remote_uuid", "remote_key", "key_id"):
            for call in (
                lambda field=field: self._rpc(user, name, "search", [(field, "!=", False)]),
                lambda field=field: self._rpc(user, name, "search", [], order=field),
                lambda field=field: self._rpc(user, name, "read_group", [], [], [field]),
                lambda field=field: self._rpc(user, name, "copy", self.peer.ids, {field: "x"}),
            ):
                with self.assertRaises(AccessError, msg=field):
                    call()
        for field in ("content", "subject", "res_model"):
            with self.assertRaises(AccessError):
                self._rpc(user, "fraternity.exchange.message", "search", [(field, "ilike", "a")])
        with self.assertRaises(AccessError):
            self._rpc(user, name, "search", [("key_id.pem_key", "!=", False)])

    def test_a_supervisor_does_not_open_the_files(self):
        """The reason was written by the officer who asked, and not by the supervision."""
        record = self.env["fraternity.peer.file"].create(
            {"peer_id": self.peer.id, "about": "Minutes 3", "reason": "A complaint", "file": base64.b64encode(b"reserved")}
        )
        self.assertTrue(self._rpc(self.user_grand, record._name, "read", record.ids, ["file"]))
        self.assertTrue(self._rpc(self.user_supervisor, record._name, "read", record.ids, ["about"]))
        with self.assertRaises(AccessError):
            self._rpc(self.user_supervisor, record._name, "read", record.ids, ["file"])
        files = self.env["ir.attachment"].search([("res_model", "=", record._name), ("res_id", "=", record.id), ("res_field", "=", "file")])
        self.assertTrue(files)
        with self.assertRaises(AccessError):
            self._rpc(self.user_supervisor, "ir.attachment", "read", files.ids, ["datas"])


@tagged("post_install", "-at_install")
class TestTwoSystems(ExchangeCommon):
    """A body works in one system, and nobody plays the other one."""

    def _connect(self, peer, user):
        other = FakeSystem()

        def post(peer, document):
            letter = peer._sign_letter(document)
            other.other = letter["sender"]
            return other.answer(letter, {"public_key": other.public_key()})

        self.patch(type(peer), "_post", post)
        self._as(peer, user)._connect("AAAAA")
        return other

    def test_a_lodge_does_not_answer_itself(self):
        """With a server of its own it would play its superior body, and grant what it asks for."""
        self._install(self._create_member("Hugo Alto Faro", self.grand, "9001", (self.degree_1, self.degree_2, self.degree_3), kind="direct"), self.grand, self.office_secretary)
        peer = self._as(self.env["fraternity.peer"], self.user_secretary_a).create({"role": "superior", "body_id": self.lodge_a.id, "url": "http://localhost:1"})
        # While nobody works in the superior body, it is in another system.
        self._connect(peer, self.user_secretary_a)
        self.assertEqual(peer.sudo().state, "pairing")
        self._open_access(self.grand, self.office_secretary, "great.scribe@office.example.com")
        with self.assertRaises(UserError):
            peer.action_confirm_fingerprint()
        peer.sudo().write({"state": "confirmed", "local_confirmed": True, "remote_confirmed": True})
        request = self.env["fraternity.request"].create({"body_id": self.lodge_a.id, "kind": "other", "reason": "The hall"})
        request.action_send()
        answer = {"uuid": request.uuid, "state": "granted", "reference": "GL-1", "date": str(self.today), "note": None, "number": None}
        with self.assertRaises(UserError):
            peer.sudo()._dispatch("request.answer", answer)
        peer.sudo().state = "suspended"
        with self.assertRaises(UserError):
            self._connect(peer, self.user_secretary_a)

    def test_the_grand_lodge_does_not_write_in_a_lodge_of_the_system(self):
        """Its return would enter in the register of the lodge, which has its own secretary here."""
        peer = self._as(self.env["fraternity.peer"], self.user_grand).create({"role": "subordinate", "body_id": self.lodge_a.id})
        with self.assertRaises(UserError):
            peer.action_new_code()
        peer.sudo().state = "confirmed"
        with self.assertRaises(UserError):
            peer.sudo()._dispatch("return", self._return_payload("officers"))
        content = json.dumps({"type": "return", "payload": self._return_payload()}).encode()
        wizard = self._as(self.env["fraternity.return.import.wizard"], self.user_grand).create(
            {"body_id": self.lodge_a.id, "file": base64.b64encode(content), "file_name": "a.json"}
        )
        peer.sudo().state = "draft"
        with self.assertRaisesRegex(UserError, "works in this system"):
            wizard.action_import()

    def test_closing_forgets_what_had_not_left(self):
        peer, _other = self._open_peer("superior", self.lodge_a)
        request = self.env["fraternity.request"].create({"body_id": self.lodge_a.id, "kind": "other", "reason": "The hall"})
        request.action_send()
        record = self._send_return("officers")
        self.assertEqual((request.state, record.state), ("queued", "queued"))
        self._as(peer, self.user_secretary_a).action_revoke()
        messages = peer.message_ids
        self.assertFalse(any(messages.sudo().mapped("content")), "personal data does not wait for ever")
        self.assertEqual(set(messages.mapped("state")), {"failed"})
        self.assertEqual((request.state, record.state), ("draft", "returned"), "they can be sent again")


@tagged("post_install", "-at_install")
class TestCrash(ExchangeCommon, CronMixinCase):
    """What happens if a system stops in the middle."""

    def setUp(self):
        super().setUp()
        self.peer, self.other = self._open_peer("superior", self.lodge_a)
        self.patch(type(self.env["fraternity.peer.snapshot"]), "_collect", lambda model, peer, **k: None)

    def test_nothing_is_acknowledged_before_it_is_saved(self):
        """The other system erases what is acknowledged: if this one stopped then, it would be lost."""
        letters, acknowledged = [self.other.letter("register", {"members": []})], []

        def post(peer, document):
            data = json.loads(document)
            acknowledged.extend(data["payload"]["answers"])
            waiting = [] if acknowledged else letters
            return self.other.answer(peer._sign_letter(document), {"confirmed": True, "letters": waiting, "more": False})

        self.patch(type(self.peer), "_post", post)
        with self.capture_triggers("fraternity_exchange.ir_cron_exchange") as triggers:
            self.peer._synchronise()
        self.assertEqual(self.peer.message_ids.filtered(lambda m: m.direction == "in").state, "acknowledged")
        self.assertFalse(acknowledged, "in the same transaction nobody knows yet whether it will be saved")
        self.assertTrue(triggers.records, "but it is said soon")
        self.peer._synchronise()
        self.assertEqual(len(acknowledged), 1)

    @mute_logger(MESSAGE)
    def test_an_error_that_nobody_expects_leaves_nothing_behind(self):
        """Otherwise the same document would come for ever and stop those behind it."""
        Registry = type(self.env["fraternity.return"])

        def broken(model, payload, body):
            self.lodge_a.sudo().meeting_place = "Half of it"
            raise ValueError("private detail")

        self.patch(Registry, "_from_register", broken)
        place = self.lodge_a.meeting_place
        data = json.loads(self.other.letter("register", {"members": []})["document"])
        answer = self.Message._receive(self.peer, data, "x")
        self.assertEqual(answer["state"], "rejected")
        self.assertNotIn("private", answer["error"])
        self.env.invalidate_all()
        self.assertEqual(self.lodge_a.meeting_place, place)

    def test_the_connection_is_checked_when_it_is_made(self):
        """The name led to a public address when it was checked, and now it does not."""
        from urllib3.connection import HTTPSConnection  # noqa: PLC0415

        class Socket:
            closed = False

            def getpeername(self):
                return ("169.254.169.254", 443)

            def close(self):
                Socket.closed = True

        pool = envelope.open_session().get_adapter("https://odoo.example.com").poolmanager.connection_from_url("https://odoo.example.com")
        with patch.object(HTTPSConnection, "_new_conn", lambda connection: Socket()), self.assertRaises(envelope.EnvelopeError):
            pool.urlopen("POST", "/", body="{}", retries=False)
        self.assertTrue(Socket.closed)
        for address in ("64:ff9b::7f00:1", "fec0::1", "ff0e::1", "::7f00:1", "224.0.0.1", "::ffff:127.0.0.1", "2002:7f00:1::"):
            self.assertFalse(envelope.is_public(address), address)
        for address in ("93.184.216.34", "2606:2800:220:1::1", "64:ff9b::5db8:d822"):
            self.assertTrue(envelope.is_public(address), address)


@tagged("post_install", "-at_install")
class TestHostileLetters(ExchangeCommon, HttpCase):
    def setUp(self):
        super().setUp()
        limiter.clear()
        self.addCleanup(limiter.clear)

    def _send(self, letter):
        response = self.url_open(envelope.PATH, method="POST", data=json.dumps(letter), headers={"Content-Type": "application/json"})
        self.env.invalidate_all()
        return response

    @mute_logger("odoo.http", "odoo.addons.fraternity_exchange.controllers.main")
    def test_names_that_would_break_the_answer_or_the_log(self):
        """A zero or a new line in the name of a field that nobody asked for."""
        _peer, other = self._open_peer()
        for name in ("a\x00b", "x\n2026-01-01 00:00:00,000 1 INFO db everything is right", "x\u2028y"):
            with self.assertLogs(MESSAGE, "INFO") as logs:
                response = self._send(other.letter("request", {**self._request_payload(), name: 1}))
            self.assertEqual(response.status_code, 200, repr(name))
            self.assertEqual(other.open(response.json())["payload"]["answer"]["state"], "rejected")
            self.assertEqual(len("".join(record.getMessage() for record in logs.records).splitlines()), len(logs.records), "one line each")

    def test_values_in_two_lines(self):
        validate = self.env["fraternity.exchange.registry"]._validate
        validate("request", self._request_payload())
        for values in ({"nationality": "ES\n"}, {"subject_name": "Gema\rSur"}, {"subject_name": "Gema\n"}, {"reference": "S/1\u2028"}, {"subject_name": "Gema\x85Sur"}):
            with self.assertRaises(UserError, msg=str(values)):
                validate("request", self._request_payload(**values))

    @mute_logger("odoo.http", "odoo.addons.fraternity_exchange.controllers.main")
    def test_somebody_unknown_is_not_read_for_long(self):
        stranger = FakeSystem()
        letter = stranger.letter("pair", {"code": "A" * 20, "public_key": stranger.public_key(), "more": ["x" * 100] * 1000})
        with patch.object(envelope, "canonical", side_effect=AssertionError("it was read")):
            self.assertEqual(self._send(letter).status_code, 403)

    @mute_logger("odoo.http", "odoo.addons.fraternity_exchange.controllers.main")
    def test_an_error_of_this_system_says_nothing(self):
        _peer, other = self._open_peer()
        with patch.object(type(self.env["fraternity.peer"]), "_collect", side_effect=ValidationError("Private words")):
            response = self._send(other.letter("poll", {"confirmed": True, "answers": []}))
        self.assertEqual((response.status_code, response.content), (403, b'{"error": "refused"}'))

    def test_a_publication_that_does_not_fit_stops_nobody(self):
        if "fraternity.document" not in self.env:
            self.skipTest("The library is not installed")
        category = self.env["fraternity.document.category"].search([], limit=1)
        degrees = (self.degree_1, self.degree_2, self.degree_3)
        self._install(self._create_member("Hugo Alto Faro", self.grand, "9001", degrees, kind="direct"), self.grand, self.office_secretary)
        scribe = self._open_access(self.grand, self.office_secretary, "great.scribe@office.example.com").user_id
        for name in ("Very long " * 40, "Short"):
            self.env["fraternity.document"].create(
                {"name": name, "body_id": self.grand.id, "category_id": category.id, "audience": "below", "summary": "Read it"}
            ).action_publish()
        peer, other = self._open_peer()
        for _time in range(2):
            response = self._send(other.letter("poll", {"confirmed": True, "answers": []}))
            self.assertEqual(response.status_code, 200)
        states = peer.message_ids.filtered(lambda m: m.type == "publication").sorted("id").mapped("state")
        self.assertEqual(states, ["failed", "sent"])
        self.assertEqual(len(self.grand.activity_ids.filtered(lambda a: a.user_id == scribe)), 1, "and the secretary knows it, once")


@tagged("post_install", "-at_install")
class TestIdentifiers(ExchangeCommon):
    def test_nobody_chooses_an_identifier(self):
        """The one of a record of another body would collide with it in the exchange."""
        chosen = str(uuid.uuid4())
        user = self.user_secretary_a
        with self.assertRaises(AccessError):
            self._rpc(user, "fraternity.request", "create", {"body_id": self.lodge_a.id, "uuid": chosen})
        new = self._rpc(user, "fraternity.request", "create", [{"body_id": self.lodge_a.id}, {"body_id": self.lodge_a.id}], context={"default_uuid": chosen})
        uuids = self.env["fraternity.request"].browse(new).mapped("uuid")
        self.assertEqual(len(set(uuids)), 2)
        self.assertNotIn(chosen, uuids)

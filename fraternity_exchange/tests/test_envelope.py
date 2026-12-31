import json
import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

from odoo.tests import BaseCase, tagged

from .. import envelope
from ..envelope import EnvelopeError


@tagged("post_install", "-at_install")
class TestEnvelope(BaseCase):
    def _document(self, **values):
        data = json.loads(envelope.build(str(uuid.uuid4()), str(uuid.uuid4()), "return", {"a": 1}))
        return envelope.canonical({**data, **values})

    def test_a_document_is_read_as_it_was_written(self):
        document = self._document()
        self.assertEqual(envelope.open_document(document)["payload"], {"a": 1})

    def test_values_that_are_refused(self):
        late = (datetime.now(UTC) - timedelta(seconds=envelope.WINDOW + 5)).strftime("%Y-%m-%dT%H:%M:%SZ")
        for values in (
            {"version": 2}, {"version": True}, {"version": 1.0}, {"sender": "x"}, {"sender": None}, {"recipient": 3}, {"type": "Return"}, {"type": "a b"},
            {"type": None}, {"uuid": str(uuid.uuid4()).upper()}, {"revision": 0}, {"revision": True}, {"revision": "1"}, {"nonce": "1"}, {"nonce": None},
            {"reply_to": "x"}, {"payload": []}, {"payload": None}, {"date": late}, {"date": "now"}, {"date": 5}, {"extra": 1},
        ):
            with self.assertRaises(EnvelopeError, msg=str(values)):
                envelope.open_document(self._document(**values))

    def test_only_one_text_for_each_document(self):
        document = self._document()
        for other in (
            document.replace('"payload":', '"payload": '),
            document.replace('{"a":1}', '{"a":1,"a":1}'),
            document.replace('{"a":1}', '{"a":1.0e0}'),
            document.replace('{"a":1}', '{"a":NaN}'),
            document.replace('{"a":1}', '{"a":Infinity}'),
            document.replace('{"a":1}', '{"\\u0061":1}'),
            document + " ",
            document.replace('{"a":1}', "[" * 100000 + "]" * 100000),
        ):
            with self.assertRaises(EnvelopeError):
                envelope.open_document(other)

    def test_letters_that_are_refused(self):
        good = {"sender": str(uuid.uuid4()), "document": "{}", "signature": "A" * 86 + "=="}
        envelope.split(good)
        for values in ({"sender": 1}, {"document": {}}, {"signature": "A"}, {"signature": "!" * 88}, {"signature": None}, {"more": 1}):
            with self.assertRaises(EnvelopeError, msg=str(values)):
                envelope.split({**good, **values})
        for data in ([], None, "x", {}):
            with self.assertRaises(EnvelopeError):
                envelope.split(data)
        for raw in (b"", b"\xff\xfe", b"[" * 200000, b"nope"):
            with self.assertRaises(EnvelopeError):
                envelope.load(raw)

    def test_code_and_fingerprint(self):
        code = envelope.new_code()
        self.assertNotEqual(code, envelope.new_code())
        self.assertEqual(envelope.hash_code(code), envelope.hash_code(f" {code.lower().replace('-', ' ')} "))
        one, other = ("a", "key a"), ("b", "key b")
        self.assertEqual(envelope.fingerprint(one, other), envelope.fingerprint(other, one))
        self.assertNotEqual(envelope.fingerprint(one, other), envelope.fingerprint(one, ("b", "key c")))
        self.assertRegex(envelope.fingerprint(one, other), r"^(\d{5} ){5}\d{5}$")

    def test_addresses(self):
        self.assertEqual(envelope.check_url(" https://odoo.example.com/ "), "https://odoo.example.com")
        self.assertEqual(envelope.check_url("https://odoo.example.com:8443"), "https://odoo.example.com:8443")
        for url in (
            "http://odoo.example.com", "http://localhost:8069", "https://", "", None, "ftp://odoo.example.com", "file:///etc/passwd", "https://user:x@odoo.example.com",
            "https://odoo.example.com/web", "https://odoo.example.com?x=1", "https://odoo.example.com#x", "https://odoo.example.com:99999", "javascript:alert(1)",
        ):
            with self.assertRaises(EnvelopeError, msg=str(url)):
                envelope.check_url(url)
        self.assertEqual(envelope.check_url("http://localhost:8069", True), "http://localhost:8069")
        with self.assertRaises(EnvelopeError):
            envelope.check_url("http://odoo.example.com", True)

    def test_internal_addresses(self):
        def resolve(address):
            return patch.object(envelope.socket, "getaddrinfo", lambda *a, **k: [(None, None, None, "", (address, 443))])

        for address in ("127.0.0.1", "10.0.0.5", "192.168.1.1", "169.254.169.254", "172.16.0.1", "100.64.0.1", "0.0.0.0", "::1", "fd00::1", "fe80::1%eth0", "::ffff:10.0.0.5"):
            with resolve(address), self.assertRaises(EnvelopeError, msg=address):
                envelope.check_host("https://odoo.example.com")
        with resolve("93.184.216.34"):
            envelope.check_host("https://odoo.example.com")

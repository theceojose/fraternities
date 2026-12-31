import base64
import json
import uuid

from cryptography.hazmat.primitives.asymmetric import ed25519, rsa
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from odoo.addons.fraternity.tests.common import CANARY, register_canary
from odoo.addons.fraternity_return.tests.common import ReturnCommon

from .. import envelope


class FakeSystem:
    """The other system, written apart from the code that it tests."""

    def __init__(self):
        self.key = ed25519.Ed25519PrivateKey.generate()
        self.uuid = str(uuid.uuid4())
        self.other = None  # identifier and key of the system that is tested
        self.other_key = None

    def public_key(self, key=None):
        return base64.b64encode((key or self.key).public_key().public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)).decode()

    def sign(self, document, key=None, sender=None):
        signature = (key or self.key).sign(b"fraternity-exchange-v1\n" + document.encode())
        return {"sender": sender or self.uuid, "document": document, "signature": base64.b64encode(signature).decode()}

    def letter(self, kind, payload, change=None, key=None, **options):
        document = envelope.build(self.uuid, self.other, kind, payload, **options)
        if change:
            document = envelope.canonical({**json.loads(document), **change})
        return self.sign(document, key)

    def open(self, letter):
        """Payload of a letter of the system that is tested, once verified."""
        data = json.loads(letter["document"])
        key = self.other_key or ed25519.Ed25519PublicKey.from_public_bytes(base64.b64decode(data["payload"]["public_key"])[12:])
        key.verify(base64.b64decode(letter["signature"]), b"fraternity-exchange-v1\n" + letter["document"].encode())
        return data

    def answer(self, letter, payload):
        """What a superior body would answer to ``letter``."""
        data = json.loads(letter["document"])
        return self.letter("answer", payload, reply_to=data["uuid"], nonce=data["nonce"])


def rsa_public_key():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return base64.b64encode(key.public_key().public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)).decode()


class ExchangeCommon(ReturnCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].set_param("fraternity_exchange.allow_local_http", "True")
        # A lodge whose register is in another system: here it has no members.
        cls.lodge_c = cls._create_body("Lamp of the South", "56", cls.type_lodge, cls.grand)
        cls.Message = cls.env["fraternity.exchange.message"]

    def _open_peer(self, role="subordinate", body=None):
        """A connection already confirmed with a fake system."""
        other = FakeSystem()
        peer = self.env["fraternity.peer"].create({"role": role, "body_id": (body or self.lodge_c).id, "url": "http://localhost:1"})
        peer._reset_keys()
        other.other = peer.local_uuid
        other.other_key = ed25519.Ed25519PublicKey.from_public_bytes(base64.b64decode(peer._get_public_key())[12:])
        peer.write(
            {
                "remote_uuid": other.uuid,
                "remote_key": other.public_key(),
                "state": "confirmed",
                "local_confirmed": True,
                "remote_confirmed": True,
            }
        )
        peer._set_fingerprint()
        return peer, other

    # Documents that a lodge would send ------------------------------------------

    def _person(self, number, name, **values):
        return {
            "membership_uuid": str(uuid.uuid4()),
            "member_uuid": str(uuid.uuid4()),
            "member_number": number,
            "member_name": name,
            **values,
        }

    def _movement_line(self, person, code="initial", day="2020-01-15", **values):
        return {
            "uuid": str(uuid.uuid4()),
            **person,
            "membership_kind": "principal",
            "type": code,
            "date": day,
            "date_end": None,
            "authorization": None,
            "reverses": None,
            **values,
        }

    def _degree_line(self, person, degree, day="2020-02-15", **values):
        return {
            "uuid": str(uuid.uuid4()),
            **person,
            "degree": self.env["fraternity.exchange.document"]._exchange_key(degree),
            "date": day,
            "dispensation": None,
            "initial_load": True,
            "cancelled": False,
            **values,
        }

    def _return_payload(self, kind="movements", **values):
        return {
            "uuid": str(uuid.uuid4()),
            "series": str(uuid.uuid4()),
            "revision": 1,
            "rectifies": None,
            "reference": "R/2026/0001",
            "type": kind,
            "date_from": "2010-01-01",
            "date_to": str(self.today),
            "note": None,
            "approved_by": "Keeper",
            "approved_date": "2026-01-02 10:00:00",
            "movement": [],
            "degree": [],
            "officer": [],
            "count": [],
            "member": [],
            **values,
        }

    def _request_payload(self, **values):
        return {
            "uuid": str(uuid.uuid4()),
            "reference": "S/2026/0001",
            "kind": "registration",
            "subject_uuid": str(uuid.uuid4()),
            "subject_name": "Gema Sur Paz",
            "subject_number": None,
            "birth_date": "1990-01-01",
            "nationality": "ES",
            "degree": None,
            "movement_type": None,
            "date": str(self.today),
            "details": None,
            "reason": None,
            "deadline": str(self.today),
            "sent_date": "2026-01-02 10:00:00",
            **values,
        }


@register_canary
def _create_exchange_records(case):
    """The connection of lodge B, on its side and on that of the Grand Lodge."""
    env, body = case.env, case.lodge_b
    env["ir.config_parameter"].sudo().set_param("fraternity_exchange.allow_local_http", "True")
    peers = env["fraternity.peer"].create(
        [
            {"role": "superior", "body_id": body.id, "url": "http://localhost:1"},
            {"role": "subordinate", "body_id": body.id},
        ]
    )
    peers._reset_keys()
    peers.write({"last_error": f"{CANARY} failure", "state": "confirmed"})
    for peer in peers:
        env["fraternity.exchange.message"].create(
            {
                "peer_id": peer.id,
                "direction": "in",
                "uuid": str(uuid.uuid4()),
                "type": "refused",
                "state": "rejected",
                "error": f"{CANARY} error",
                "content": f"{CANARY} content",
            }
        )
        env["fraternity.peer.file"].create(
            {"peer_id": peer.id, "kind": "minutes", "about": f"{CANARY} minutes", "reason": f"{CANARY} reason", "file": base64.b64encode(CANARY.encode())}
        )
        env["fraternity.peer.invoice"].create(
            {"peer_id": peer.id, "name": f"{CANARY} invoice", "note": CANARY, "line_ids": [(0, 0, {"name": f"{CANARY} category", "quantity": 1, "price": 1})]}
        )
    env["fraternity.peer.snapshot"].create({"peer_id": peers[1].id, "membership_uuid": str(uuid.uuid4()), "name": f"{CANARY} copy", "email": f"{CANARY}@example.com"})

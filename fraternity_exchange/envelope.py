"""The signed envelope of a document, and nothing that touches the database.

What is signed is the exact text that travels, with the sender, the recipient,
the kind, the identifier, the revision, the moment and a number used once. It
is checked before anything is looked for in Odoo.
"""

import base64
import hashlib
import ipaddress
import json
import re
import secrets
import socket
import uuid
from datetime import UTC, datetime
from urllib.parse import urlsplit

import requests
from requests.adapters import HTTPAdapter
from urllib3.connection import HTTPSConnection
from urllib3.connectionpool import HTTPSConnectionPool

VERSION = 1
PATH = "/fraternity/exchange/v1"
# The same key never signs anything that could be taken for something else.
CONTEXT = b"fraternity-exchange-v1\n"
WINDOW = 600  # seconds that the clocks of both systems may differ
MAX_BYTES = 12 * 1024 * 1024  # of a request
MAX_ANSWER = 32 * 1024 * 1024
MAX_CONTENT = 10 * 1024 * 1024  # of a document
MAX_FILE = 7 * 1024 * 1024  # of a file, before base64
MAX_PAIRING = 4096  # characters of the document of a system that is not known yet

FIELDS = {"version", "sender", "recipient", "type", "uuid", "revision", "date", "nonce", "reply_to", "payload"}
KIND = re.compile(r"[a-z][a-z._]{1,40}")
NONCE = re.compile(r"[0-9a-f]{32}")
# Without letters and digits that are mistaken for others on the phone.
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


class EnvelopeError(Exception):
    """The envelope is not accepted. The reason goes to the log, never outside."""


def canonical(data):
    """The only text that a document may have."""
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def _refuse(_value):
    raise EnvelopeError("a number that is not a number")


def load(raw):
    """Read what has arrived, as bytes or as text."""
    try:
        return json.loads(raw.decode("utf-8") if isinstance(raw, bytes) else raw, parse_constant=_refuse)
    except (ValueError, RecursionError) as error:
        raise EnvelopeError("not JSON") from error


def is_uuid(value):
    try:
        return isinstance(value, str) and str(uuid.UUID(value)) == value
    except ValueError:
        return False


def split(data):
    """Who says he sends a letter, its text and its signature.

    Nothing of what it says is believed yet.
    """
    if not isinstance(data, dict) or set(data) != {"sender", "document", "signature"}:
        raise EnvelopeError("not a letter")
    sender, document, signature = data["sender"], data["document"], data["signature"]
    if not is_uuid(sender) or not isinstance(document, str) or not isinstance(signature, str) or len(signature) != 88:
        raise EnvelopeError("not a letter")
    try:
        signature = base64.b64decode(signature, validate=True)
    except ValueError as error:
        raise EnvelopeError("signature that is not base64") from error
    return sender, document, signature


def open_document(document):
    """Read the envelope of a text whose signature has been verified."""
    data = load(document)
    if not isinstance(data, dict) or set(data) != FIELDS:
        raise EnvelopeError("fields of the envelope")
    try:
        # One text for each document: no repeated names, no strange numbers.
        same = canonical(data) == document
    except (ValueError, RecursionError):
        same = False
    if not same:
        raise EnvelopeError("not in its canonical form")
    checks = (
        data["version"] == VERSION and type(data["version"]) is int,
        is_uuid(data["sender"]),
        data["recipient"] is None or is_uuid(data["recipient"]),
        isinstance(data["type"], str) and bool(KIND.fullmatch(data["type"])),
        is_uuid(data["uuid"]),
        type(data["revision"]) is int and 0 < data["revision"] < 10**6,
        isinstance(data["nonce"], str) and bool(NONCE.fullmatch(data["nonce"])),
        data["reply_to"] is None or is_uuid(data["reply_to"]),
        isinstance(data["payload"], dict),
    )
    if not all(checks):
        raise EnvelopeError("values of the envelope")
    try:
        moment = datetime.strptime(data["date"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    except (TypeError, ValueError) as error:
        raise EnvelopeError("date of the envelope") from error
    if abs((datetime.now(UTC) - moment).total_seconds()) > WINDOW:
        raise EnvelopeError("out of time: check the clocks")
    return data


def build(sender, recipient, kind, payload, identifier=None, revision=1, reply_to=None, nonce=None):
    """Text to sign."""
    return canonical(
        {
            "version": VERSION,
            "sender": sender,
            "recipient": recipient,
            "type": kind,
            "uuid": identifier or str(uuid.uuid4()),
            "revision": revision,
            "date": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "nonce": nonce or secrets.token_hex(16),
            "reply_to": reply_to,
            "payload": payload,
        }
    )


# Pairing ---------------------------------------------------------------------


def new_code():
    """One-time code of 100 bits, in groups that can be read on the phone."""
    code = "".join(secrets.choice(CODE_ALPHABET) for _index in range(20))
    return "-".join(code[index : index + 5] for index in range(0, 20, 5))


def hash_code(code):
    clean = re.sub(r"[^A-Z0-9]", "", (code or "").upper())
    return hashlib.sha256(CONTEXT + b"code\n" + clean.encode()).hexdigest()


def fingerprint(*parties):
    """Six groups of five digits that depend on both keys and both systems.

    Whoever were in the middle would have a different key on each side, and so
    the secretaries would read different numbers.
    """
    text = "\n".join(sorted(f"{identifier}:{key}" for identifier, key in parties))
    number = int.from_bytes(hashlib.sha512(CONTEXT + b"fingerprint\n" + text.encode()).digest(), "big") % 10**30
    digits = f"{number:030d}"
    return " ".join(digits[index : index + 5] for index in range(0, 30, 5))


# Address -----------------------------------------------------------------------

EMBEDDED_IPV4 = ipaddress.ip_network("64:ff9b::/96")


def check_url(url, allow_local=False):
    """Address of the other system, or the reason why it is not accepted.

    :param allow_local: only for tests: http and this same machine.
    :return: the address without the path.
    """
    parts = urlsplit((url or "").strip())
    try:
        port = parts.port
    except ValueError as error:
        raise EnvelopeError("port") from error
    host = parts.hostname
    if not host or parts.username or parts.password or parts.query or parts.fragment or parts.path not in ("", "/"):
        raise EnvelopeError("address")
    local = allow_local and host in ("localhost", "127.0.0.1")
    if parts.scheme != "https" and not (parts.scheme == "http" and local):
        raise EnvelopeError("not https")
    return f"{parts.scheme}://{f'[{host}]' if ':' in host else host}{f':{port}' if port else ''}"


def check_host(url, allow_local=False):
    """Refuse a name that leads to an internal address."""
    parts = urlsplit(url)
    if allow_local and parts.hostname in ("localhost", "127.0.0.1"):
        return
    try:
        found = {info[4][0] for info in socket.getaddrinfo(parts.hostname, parts.port or 443, type=socket.SOCK_STREAM)}
    except (OSError, UnicodeError) as error:
        raise EnvelopeError("unknown host") from error
    if not found or not all(map(is_public, found)):
        raise EnvelopeError("internal address")


def is_public(address):
    """Whether an IP address is of the internet, and not of a private network."""
    address = ipaddress.ip_address(address.split("%")[0])
    if address.version == 6 and address in EMBEDDED_IPV4:
        address = ipaddress.ip_address(address.packed[-4:])  # what a NAT64 gateway calls
    if address.version == 6 and (address.is_site_local or address.is_reserved):
        return False
    return address.is_global and not address.is_multicast


class PublicConnection(HTTPSConnection):
    """Looks at the address once connected, and before saying anything.

    The name is resolved again for the connection, so a server of names could
    give a public address to ``check_host`` and an internal one here.
    """

    def _new_conn(self):
        connection = super()._new_conn()
        if not is_public(connection.getpeername()[0]):
            connection.close()
            raise EnvelopeError("internal address")
        return connection


class PublicPool(HTTPSConnectionPool):
    ConnectionCls = PublicConnection


class PublicAdapter(HTTPAdapter):
    """With a proxy in the settings of the system, the proxy decides."""

    def init_poolmanager(self, *args, **kwargs):
        super().init_poolmanager(*args, **kwargs)
        self.poolmanager.pool_classes_by_scheme = {"https": PublicPool}


def open_session():
    session = requests.Session()
    session.mount("https://", PublicAdapter())
    return session

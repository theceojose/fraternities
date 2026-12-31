"""What a record looks like when it travels to another system.

Nothing leaves, and nothing enters, that is not in a declared list of fields.
A field is a dictionary with ``type`` and ``label``, and optionally:

* ``required``: it cannot be empty;
* ``max``: longest text, or most lines of a list;
* ``choices``: accepted values;
* ``fields``: for a ``list``, the fields of each line.
"""

import re
import uuid

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

MAX_TEXT = 250
MAX_LINES = 5000
CODE = re.compile(r"[\w.\-:/ ]{1,120}")
CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


class ExchangeSchemaError(ValidationError):
    """The document has something that was not asked for, or lacks something."""


def field(label, kind="char", **options):
    """Shorthand to declare a field of a document."""
    return {"label": label, "type": kind, **options}


def _is_date(value):
    try:
        return isinstance(value, str) and fields.Date.to_string(fields.Date.to_date(value)) == value
    except (ValueError, TypeError):
        return False


def _is_datetime(value):
    try:
        return isinstance(value, str) and fields.Datetime.to_string(fields.Datetime.to_datetime(value)) == value
    except (ValueError, TypeError):
        return False


def _is_uuid(value):
    try:
        return isinstance(value, str) and str(uuid.UUID(value)) == value
    except ValueError:
        return False


def _is_text(value):
    return isinstance(value, str) and not CONTROL.search(value)


# bool is an int for Python, and it is not a number here.
CHECKS = {
    "char": lambda v: _is_text(v) and v.splitlines() in ([], [v]),
    "text": _is_text,
    "code": lambda v: isinstance(v, str) and bool(CODE.fullmatch(v)),
    "uuid": _is_uuid,
    "date": _is_date,
    "datetime": _is_datetime,
    "int": lambda v: isinstance(v, int) and not isinstance(v, bool) and abs(v) < 2**31,
    "float": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and abs(v) < 1e12,
    "bool": lambda v: isinstance(v, bool),
    "file": lambda v: isinstance(v, str) and bool(re.fullmatch(r"[A-Za-z0-9+/]*={0,2}", v)),
}


class FraternityExchangeRegistry(models.AbstractModel):
    """The kinds of document that the installed modules can send."""

    _name = "fraternity.exchange.registry"
    _description = "Fraternity: documents that can be exchanged"

    @api.model
    def _get_types(self):
        """Kind of document -> how to read it. Each module adds its own.

        ``model`` and ``reader`` say which method receives it; ``direction`` is
        "up" (towards the superior body) or "down"; ``fields``, the only ones
        that travel.
        """
        Request, Return = self.env["fraternity.request"], self.env["fraternity.return"]
        return {
            "request": {
                "label": _("Request"),
                "direction": "up",
                "model": "fraternity.request",
                "reader": "_from_payload",
                "fields": Request._exchange_fields(),
            },
            "request.cancel": {
                "label": _("Cancelled request"),
                "direction": "up",
                "model": "fraternity.request",
                "reader": "_from_cancellation",
                "fields": {"uuid": field(_("Identifier"), "uuid", required=True)},
            },
            "request.answer": {
                "label": _("Answer to a request"),
                "direction": "down",
                "model": "fraternity.request",
                "reader": "_from_answer",
                "fields": Request._exchange_answer_fields(),
            },
            "return": {
                "label": _("Return"),
                "direction": "up",
                "model": "fraternity.return",
                "reader": "_from_payload",
                "fields": Return._exchange_fields(),
            },
            "return.answer": {
                "label": _("Answer to a return"),
                "direction": "down",
                "model": "fraternity.return",
                "reader": "_from_answer",
                "fields": Return._exchange_answer_fields(),
            },
        }

    @api.model
    def _describe(self, direction=None):
        """Lines ``(kind, field, label)`` of all that travels, to read before connecting."""

        def walk(declared, prefix=""):
            for name, options in declared.items():
                if options["type"] == "list":
                    yield from walk(options["fields"], f"{prefix}{options['label']} · ")
                else:
                    yield name, f"{prefix}{options['label']}"

        return [
            (kind, name, label)
            for kind, options in self._get_types().items()
            if direction in (None, options["direction"])
            for name, label in walk(options["fields"])
        ]

    @api.model
    def _validate(self, kind, payload):
        """Check a document against its list of fields, before anything reads it."""
        declared = self._get_types().get(kind)
        if not declared:
            raise ExchangeSchemaError(_("This kind of document is not accepted."))
        self._validate_fields(declared["fields"], payload, kind)
        return payload

    def _validate_fields(self, declared, values, path):
        if not isinstance(values, dict):
            raise ExchangeSchemaError(_("“%s” is not a document.", path))
        unknown = [name for name in values if name not in declared]
        if unknown:
            raise ExchangeSchemaError(_("“%(path)s” has fields that were not asked for: %(names)s.", path=path, names=", ".join(ascii(str(n)[:40]) for n in unknown[:5])))
        for name, options in declared.items():
            value, where = values.get(name), f"{path}.{name}"
            if value is None:
                if options.get("required"):
                    raise ExchangeSchemaError(_("“%s” is missing.", where))
                continue
            if options["type"] == "list":
                if not isinstance(value, list) or len(value) > options.get("max", MAX_LINES):
                    raise ExchangeSchemaError(_("“%s” is not a valid list.", where))
                for index, line in enumerate(value, start=1):
                    self._validate_fields(options["fields"], line, f"{where}[{index}]")
                continue
            valid = CHECKS[options["type"]](value)
            if valid and isinstance(value, str) and options["type"] != "file":
                valid = len(value) <= options.get("max", MAX_TEXT) and (bool(value.strip()) or not options.get("required"))
            elif valid and options["type"] == "file":
                valid = len(value) <= options.get("max", 0)
            if not valid or (options.get("choices") and value not in options["choices"]):
                raise ExchangeSchemaError(_("“%s” does not have an accepted value.", where))


class FraternityExchangeDocument(models.AbstractModel):
    """A record that can be written as a document, and read from one."""

    _name = "fraternity.exchange.document"
    _description = "Fraternity: record that can be exchanged"

    _exchange_type = None

    @api.model
    def _exchange_fields(self):
        """Declared fields of the document: the only ones that travel."""
        raise NotImplementedError

    def _to_payload(self):
        """The record as a dictionary with the declared fields."""
        raise NotImplementedError

    @api.model
    def _from_payload(self, payload, body):
        """Create or update the record of ``body`` that a valid document describes.

        ``body`` comes from who signed the document, never from its content.
        """
        raise NotImplementedError

    # Records of the catalogue are named by a key that both systems share.

    @api.model
    def _exchange_key(self, record):
        """Key of a record of the catalogue of the order: a code or an external id."""
        record = record.sudo()
        if not record:
            return None
        if "code" in record._fields:
            return record.code
        xmlid = record.get_external_id().get(record.id) or ""
        if xmlid and not xmlid.startswith(("__export__.", "__import__.")):
            return xmlid
        # A degree added by hand: its place in its track.
        return f"track-{self._exchange_track_rank(record)}:{record.sequence}"

    @api.model
    def _exchange_track_rank(self, degree):
        tracks = self.env["fraternity.track"].sudo().search([("order_id", "=", degree.order_id.id)])
        return tracks.ids.index(degree.track_id.id) + 1

    @api.model
    def _exchange_find(self, model, key, order):
        """Record of the catalogue of ``order`` with that key, or none."""
        Model = self.env[model].sudo().with_context(active_test=False)
        if not key:
            return Model
        if "code" in Model._fields:
            found = Model.search([("code", "=", key), ("order_id", "in", [order.id, False])])
            return found.sorted(lambda r: not r.order_id)[:1]
        return Model.search([("order_id", "=", order.id)]).filtered(lambda r: self._exchange_key(r) == key)[:1]

    @api.model
    def _exchange_date(self, value):
        return fields.Date.to_string(value) if value else None

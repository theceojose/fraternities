import base64

from odoo import _, api, models
from odoo.exceptions import ValidationError
from odoo.fields import Domain

from odoo.addons.fraternity_return.models.exchange_document import field

from ..envelope import MAX_FILE, canonical, digest


class FraternityExchangeLibrary(models.AbstractModel):
    """Publications of the superior body, and who has read them.

    The library is optional: without it these kinds of document do not exist.
    """

    _name = "fraternity.exchange.library"
    _description = "Exchange of Publications"

    @api.model
    def _is_available(self):
        return "fraternity.document" in self.env

    @api.model
    def _get_types(self):
        if not self._is_available():
            return {}
        return {
            "publication": {
                "label": _("Publication"),
                "direction": "down",
                "model": self._name,
                "reader": "_from_publication",
                "fields": {
                    "uuid": field(_("Identifier"), "uuid", required=True),
                    "state": field(_("State"), "code", required=True, choices=["published", "withdrawn"]),
                    "series": field(_("Identifier of the document"), "uuid", required=True),
                    "version": field(_("Version"), "int", required=True),
                    "title": field(_("Title"), required=True),
                    "summary": field(_("Summary"), "text", max=20000),
                    "category": field(_("Category"), "code"),
                    "degree": field(_("Minimum degree"), "code"),
                    "officers_only": field(_("Only for officers"), "bool", required=True),
                    "needs_ack": field(_("Asks for acknowledgement"), "bool", required=True),
                    "files": field(
                        _("Files"),
                        "list",
                        required=True,
                        max=20,
                        fields={
                            "name": field(_("Name"), required=True),
                            "content": field(_("Content"), "file", required=True, max=MAX_FILE * 4 // 3 + 4),
                        },
                    ),
                },
            },
            "publication.receipts": {
                "label": _("Who has read a publication"),
                "direction": "up",
                "model": self._name,
                "reader": "_from_receipts",
                "fields": {
                    "uuid": field(_("Identifier of the publication"), "uuid", required=True),
                    "acknowledged": field(_("Acknowledged by the body"), "bool", required=True),
                    "members": field(
                        _("Members"),
                        "list",
                        required=True,
                        fields={
                            "membership_uuid": field(_("Identifier of the membership"), "uuid", required=True),
                            "state": field(_("Read or acknowledged"), "code", required=True, choices=["read", "acknowledged"]),
                        },
                    ),
                },
            },
        }

    # From the superior body -------------------------------------------------------

    @api.model
    def _collect_publications(self, peer):
        """Queue what has been published or withdrawn for the body."""
        if not self._is_available():
            return
        Document = self.env["fraternity.document"].sudo()
        documents = Document.search(
            Document._get_audience_domain(peer.body_id)
            & Domain([("company_id", "=", peer.company_id.id), ("state", "in", ("published", "withdrawn"))]),
            order="id",
        )
        Message = self.env["fraternity.exchange.message"].sudo()
        sent = set(
            Message.search([("peer_id", "=", peer.id), ("direction", "=", "out"), ("type", "=", "publication")]).mapped("subject")
        )
        for document in documents:
            subject = f"{document.uuid}:{document.state}"
            if subject in sent or (document.state == "withdrawn" and f"{document.uuid}:published" not in sent):
                continue
            Message._queue(peer, "publication", self._prepare_publication(document), document, subject=subject, revision=document.version, by_hand=False)

    @api.model
    def _prepare_publication(self, document):
        published = document.state == "published"
        return {
            "uuid": document.uuid,
            "state": document.state,
            "series": document.series,
            "version": document.version,
            "title": document.name,
            "summary": document.summary or None if published else None,
            "category": document.category_id.get_external_id().get(document.category_id.id) or None,
            "degree": self.env["fraternity.exchange.document"]._exchange_key(document.degree_id),
            "officers_only": document.officers_only,
            "needs_ack": document.needs_ack,
            "files": [{"name": a.name[:250], "content": base64.b64encode(a.raw or b"").decode()} for a in document.attachment_ids] if published else [],
        }

    @api.model
    def _from_publication(self, payload, body):
        """The document appears to the members of the body with its same degree."""
        superior = body._get_authority()[0]
        Document = self.env["fraternity.document"].sudo()
        document = Document.search([("uuid", "=", payload["uuid"])])
        if document and document.body_id != superior:
            raise ValidationError(_("The identifier is already in use."))
        if payload["state"] == "withdrawn":
            if document.state == "published":
                document.action_withdraw()
            return document
        if document:
            return document
        if Document.search_count([("series", "=", payload["series"]), ("body_id", "!=", superior.id)], limit=1):
            raise ValidationError(_("The identifier is already in use."))
        degree = self.env["fraternity.exchange.document"]._exchange_find("fraternity.degree", payload.get("degree"), body.order_id)
        if payload.get("degree") and not degree:
            # Without it, it would reach whoever must not know that it exists.
            raise ValidationError(_("The degree of the document does not exist here."))
        category = self.env.ref(payload["category"], raise_if_not_found=False) if payload.get("category") and "." in payload["category"] else None
        if category is None or category._name != "fraternity.document.category":
            category = self.env["fraternity.document.category"].sudo().search([], limit=1)
        document = Document.create(
            {
                "uuid": payload["uuid"],
                "series": payload["series"],
                "version": payload["version"],
                "name": payload["title"],
                "summary": payload.get("summary"),
                "body_id": superior.id,
                "category_id": category.id,
                "audience": "chosen",
                "target_body_ids": [(6, 0, body.ids)],
                "degree_id": degree.id,
                "officers_only": payload["officers_only"],
                "needs_ack": payload["needs_ack"],
            }
        )
        # Whatever a file is, the browser does not run it.
        document.attachment_ids = self.env["ir.attachment"].sudo().with_context(attachments_mime_plainxml=True).create(
            [{"name": line["name"], "raw": base64.b64decode(line["content"])} for line in payload["files"]]
        )
        document.action_publish()
        return document

    # From the body below -------------------------------------------------------------

    @api.model
    def _collect_receipts(self, peer):
        """Queue who has read each publication, when it changes."""
        if not self._is_available():
            return
        superior = peer.body_id._get_authority()[0]
        Message = self.env["fraternity.exchange.message"].sudo()
        for document in self.env["fraternity.document"].sudo().search([("body_id", "=", superior.id), ("state", "!=", "draft")]):
            receipts = self.env["fraternity.document.receipt"].sudo().search(
                [("document_id", "=", document.id), ("body_id", "=", peer.body_id.id), ("state", "in", ("read", "acknowledged"))], order="id"
            )
            payload = {
                "uuid": document.uuid,
                "acknowledged": any(r.state == "acknowledged" for r in receipts if not r.membership_id),
                "members": [
                    {"membership_uuid": r.membership_id.uuid, "state": r.state} for r in receipts if r.membership_id and not r.blocked
                ],
            }
            last = Message.search(
                [("peer_id", "=", peer.id), ("type", "=", "publication.receipts"), ("subject", "=", document.uuid)], order="id desc", limit=1
            )
            if last.sha256 != digest(canonical(payload)) and (last or receipts):
                Message._queue(peer, "publication.receipts", payload, document, subject=document.uuid, by_hand=False)

    @api.model
    def _from_receipts(self, payload, body):
        superior = body._get_authority()[0]
        Document = self.env["fraternity.document"].sudo()
        document = Document.search(
            Document._get_audience_domain(body) & Domain([("uuid", "=", payload["uuid"]), ("company_id", "=", superior.company_id.id)])
        )
        if not document:
            raise ValidationError(_("The publication does not exist, or it was not for this body."))
        Receipt = self.env["fraternity.document.receipt"].sudo()
        if payload["acknowledged"]:
            receipt = Receipt.search([("document_id", "=", document.id), ("body_id", "=", body.id), ("membership_id", "=", False)])
            (receipt or Receipt.create(document._prepare_receipt(body)))._advance("acknowledged")
        memberships = self.env["fraternity.membership"].sudo().search(
            [("body_id", "=", body.id), ("uuid", "in", [line["membership_uuid"] for line in payload["members"]])]
        )
        receipts = document._complete_receipts(memberships)
        by_membership = {receipt.membership_id.uuid: receipt for receipt in receipts}
        for line in payload["members"]:
            if line["membership_uuid"] in by_membership:
                by_membership[line["membership_uuid"]]._advance(line["state"])
        return document

from odoo import http
from odoo.addons.portal.controllers.portal import CustomerPortal, pager as portal_pager
from odoo.fields import Domain
from odoo.http import request


class LibraryPortal(CustomerPortal):
    """Documents for the member. A portal user has no access to the model:
    every page goes through ``_library_domain``, and what is out of it answers
    like what does not exist."""

    _documents_per_page = 30

    def _library_domain(self):
        return request.env["fraternity.document"]._get_member_domain(request.env.user)

    def _get_library_document(self, document_id):
        # sudo: limited to the documents of this member by the domain.
        domain = self._library_domain() & Domain("id", "=", document_id)
        return request.env["fraternity.document"].sudo().search(domain, limit=1)

    def _prepare_home_portal_values(self, counters):
        values = super()._prepare_home_portal_values(counters)
        if "fraternity_document_count" in counters:
            Document = request.env["fraternity.document"].sudo()  # limited by the domain
            values["fraternity_document_count"] = Document.search_count(self._library_domain())
        return values

    @http.route(
        ["/my/fraternity/documents", "/my/fraternity/documents/page/<int:page>"], type="http", auth="user", website=True
    )
    def library_documents(self, page=1, body=None, category=None, year=None, **kw):
        Document = request.env["fraternity.document"].sudo()  # limited by the domain
        allowed = self._library_domain()
        bodies = [item for [item] in Document._read_group(allowed, ["body_id"])]
        categories = [item for [item] in Document._read_group(allowed, ["category_id"])]
        years = [item.year for [item] in Document._read_group(allowed, ["published_date:year"], order="published_date:year desc") if item]

        domain = allowed
        body, category, year = (int(value) if str(value or "").isdigit() else 0 for value in (body, category, year))
        if body:
            domain &= Domain("body_id", "=", body)
        if category:
            domain &= Domain("category_id", "=", category)
        if 1900 < year < 9999:
            domain &= Domain([("published_date", ">=", f"{year}-01-01"), ("published_date", "<=", f"{year}-12-31")])
        else:
            year = 0

        documents = Document.search(domain)
        read = documents._read_by(request.env.user)
        documents = (documents - read) + (documents & read)  # unread first, each part by date
        step = self._documents_per_page
        pager = portal_pager(
            url="/my/fraternity/documents",
            url_args={key: value for key, value in (("body", body), ("category", category), ("year", year)) if value},
            total=len(documents),
            page=page,
            step=step,
        )
        return request.render(
            "fraternity_library.portal_documents",
            {
                **self._prepare_portal_layout_values(),
                "page_name": "fraternity_documents",
                "documents": documents[pager["offset"] : pager["offset"] + step],
                "read_documents": read,
                "bodies": bodies,
                "categories": categories,
                "years": years,
                "body": body,
                "category": category,
                "year": year,
                "pager": pager,
                "default_url": "/my/fraternity/documents",
            },
        )

    @http.route("/my/fraternity/documents/<int:document_id>", type="http", auth="user", website=True)
    def library_document(self, document_id, **kw):
        document = self._get_library_document(document_id)
        if not document:
            raise request.not_found()
        document._register_member(request.env.user, "read")
        return request.render(
            "fraternity_library.portal_document",
            {
                **self._prepare_portal_layout_values(),
                "page_name": "fraternity_documents",
                "document": document,
                "acknowledged": document._is_acknowledged_by(request.env.user),
            },
        )

    @http.route("/my/fraternity/documents/<int:document_id>/file/<int:attachment_id>", type="http", auth="user")
    def library_file(self, document_id, attachment_id, **kw):
        attachment = self._get_library_document(document_id).attachment_ids.filtered(lambda a: a.id == attachment_id)
        if not attachment:
            raise request.not_found()
        # Always as a download: an HTML file opened here would act as the member.
        return attachment._to_http_stream().get_response(as_attachment=True)

    @http.route(
        "/my/fraternity/documents/<int:document_id>/acknowledge", type="http", auth="user", methods=["POST"], website=True
    )
    def library_acknowledge(self, document_id, **kw):
        document = self._get_library_document(document_id)
        if not document or not document.needs_ack:
            raise request.not_found()
        document._register_member(request.env.user, "acknowledged")
        return request.redirect(f"/my/fraternity/documents/{document.id}")

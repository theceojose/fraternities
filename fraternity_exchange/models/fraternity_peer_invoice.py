import uuid

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError

from odoo.addons.fraternity_return.models.exchange_document import field

from ..envelope import MAX_FILE


class FraternityPeerInvoice(models.Model):
    """What the superior body charges to a connected one, by category.

    It has numbers and never names. In the other system it is a notice for the
    treasurer, who records the expense in his own accounts.
    """

    _name = "fraternity.peer.invoice"
    _description = "Capitation Notice"
    _order = "date desc, id desc"

    peer_id = fields.Many2one(
        "fraternity.peer", string="Connection", required=True, ondelete="cascade", index=True, domain="[('role', '=', 'subordinate')]"
    )
    company_id = fields.Many2one(related="peer_id.company_id", store=True, index=True)
    uuid = fields.Char(default=lambda self: str(uuid.uuid4()), required=True, readonly=True, copy=False, index=True)
    name = fields.Char(string="Reference", required=True)
    date = fields.Date(required=True, default=fields.Date.context_today)
    date_due = fields.Date(string="Due Date")
    currency_id = fields.Many2one("res.currency", required=True, default=lambda self: self.env.company.currency_id)
    line_ids = fields.One2many("fraternity.peer.invoice.line", "invoice_id", string="Categories", copy=True)
    amount = fields.Monetary(string="Total", compute="_compute_amount", store=True)
    note = fields.Text()
    file = fields.Binary(string="Invoice in PDF", attachment=True, copy=False)
    file_name = fields.Char(copy=False)
    source = fields.Char(readonly=True, copy=False, index=True, help="Statement of the Grand Lodge it comes from.")
    state = fields.Selection([("draft", "Draft"), ("sent", "Sent"), ("received", "Received")], required=True, default="draft", readonly=True, copy=False)

    _once = models.Constraint("UNIQUE(peer_id, uuid)", "This notice already exists.")
    _protected_fields = {"uuid", "source", "state"}

    @api.depends("line_ids.amount")
    def _compute_amount(self):
        for invoice in self:
            invoice.amount = sum(invoice.line_ids.mapped("amount"))

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su and any(self._protected_fields & vals.keys() for vals in vals_list):
            raise AccessError(_("A notice is sent with its button."))
        return super().create(self._with_protected_defaults(vals_list, self._protected_fields))

    def write(self, vals):
        if not self.env.su:
            if self._protected_fields & vals.keys():
                raise AccessError(_("A notice is sent with its button."))
            if self.filtered(lambda i: i.state != "draft"):
                raise UserError(_("A notice that has been sent is not edited."))
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_sent(self):
        if not self.env.su and self.filtered(lambda i: i.state != "draft"):
            raise UserError(_("A notice that has been sent is part of the history."))

    def action_send(self):
        self.check_access("write")
        for invoice in self.sudo():
            if invoice.state != "draft" or invoice.peer_id.role != "subordinate" or not invoice.line_ids:
                raise UserError(_("Only a draft notice with some category can be sent."))
            invoice.state = "sent"
            self.env["fraternity.exchange.message"]._queue(invoice.peer_id, "invoice", invoice._to_payload(), invoice)
        return True

    @api.model
    def _collect(self, peer):
        """The capitation that the module of the Grand Lodge has issued, if it is installed."""
        if "fraternity.capita.statement" not in self.env:
            return
        Statement = self.env["fraternity.capita.statement"].sudo()
        since = fields.Date.to_date(peer.create_date).replace(day=1)
        for statement in Statement.search([("body_id", "=", peer.body_id.id), ("state", "=", "done"), ("month", ">=", since)]):
            source = f"{statement._name},{statement.id}"
            if self.sudo().search_count([("peer_id", "=", peer.id), ("source", "=", source)], limit=1):
                continue
            self.sudo().create(
                {
                    "peer_id": peer.id,
                    "source": source,
                    "name": (statement.move_id.name if statement.move_id and statement.move_id.name != "/" else False) or fields.Date.to_string(statement.month),
                    "date": statement.month,
                    "date_due": statement.move_id.invoice_date_due if statement.move_id else False,
                    "currency_id": statement.currency_id.id,
                    "line_ids": [
                        (0, 0, {"name": line.category, "quantity": line.quantity, "price": line.price}) for line in statement.line_ids if line.quantity
                    ]
                    or [(0, 0, {"name": _("Nothing to charge"), "quantity": 0, "price": 0})],
                }
            ).action_send()
        self._collect_undone(peer)

    @api.model
    def _collect_undone(self, peer):
        """What was charged and undone goes down again with the opposite sign.

        Otherwise the lodge would add it to the notice that comes in its place.
        """
        for notice in self.sudo().search([("peer_id", "=", peer.id), ("state", "=", "sent"), ("source", "=like", "fraternity.capita.statement,%")]):
            statement = self.env["fraternity.capita.statement"].sudo().browse(int(notice.source.split(",")[1])).exists()
            source = f"undone,{notice.id}"
            if statement.state == "done" or self.sudo().search_count([("source", "=", source)], limit=1):
                continue
            self.sudo().create(
                {
                    "peer_id": peer.id,
                    "source": source,
                    "name": _("Undone: %s", notice.name),
                    "date": notice.date,
                    "currency_id": notice.currency_id.id,
                    "line_ids": [(0, 0, {"name": line.name, "quantity": -line.quantity, "price": line.price}) for line in notice.line_ids],
                }
            ).action_send()

    # Exchange ------------------------------------------------------------------

    @api.model
    def _exchange_fields(self):
        return {
            "uuid": field(_("Identifier"), "uuid", required=True),
            "reference": field(_("Reference"), required=True),
            "date": field(_("Date"), "date", required=True),
            "date_due": field(_("Due date"), "date"),
            "currency": field(_("Currency"), "code", required=True),
            "note": field(_("Note"), "text", max=4000),
            "lines": field(
                _("Categories"),
                "list",
                required=True,
                max=200,
                fields={
                    "category": field(_("Category"), required=True),
                    "quantity": field(_("Number of members"), "int", required=True),
                    "price": field(_("Amount per member"), "float", required=True),
                },
            ),
            "file_name": field(_("Name of the file")),
            "file": field(_("Invoice in PDF"), "file", max=MAX_FILE * 4 // 3 + 4),
        }

    def _to_payload(self):
        self.ensure_one()
        content = self.with_context(bin_size=False).file
        return {
            "uuid": self.uuid,
            "reference": self.name,
            "date": fields.Date.to_string(self.date),
            "date_due": fields.Date.to_string(self.date_due) if self.date_due else None,
            "currency": self.currency_id.name,
            "note": self.note or None,
            "lines": [{"category": line.name, "quantity": line.quantity, "price": line.price} for line in self.line_ids],
            "file_name": (self.file_name or _("invoice.pdf")) if content else None,
            "file": content.decode() if content else None,
        }

    @api.model
    def _from_payload(self, payload, body):
        peer = self.env["fraternity.peer"]._for_body(body, "superior")
        invoice = self.sudo().search([("peer_id", "=", peer.id), ("uuid", "=", payload["uuid"])])
        if invoice:
            return invoice
        currency = self.env["res.currency"].with_context(active_test=False).search([("name", "=", payload["currency"])], limit=1)
        if not currency:
            raise UserError(_("The currency %s does not exist here.", payload["currency"]))
        # Whatever the file is, the browser does not run it.
        invoice = self.sudo().with_context(attachments_mime_plainxml=True).create(
            {
                "peer_id": peer.id,
                "uuid": payload["uuid"],
                "name": payload["reference"],
                "date": payload["date"],
                "date_due": payload.get("date_due"),
                "currency_id": currency.id,
                "note": payload.get("note"),
                "file": payload.get("file"),
                "file_name": payload.get("file_name"),
                "state": "received",
                "line_ids": [(0, 0, {"name": line["category"], "quantity": line["quantity"], "price": line["price"]}) for line in payload["lines"]],
            }
        )
        body._notify_role("treasurer", _("The capitation of the superior body has arrived."))
        return invoice


class FraternityPeerInvoiceLine(models.Model):
    _name = "fraternity.peer.invoice.line"
    _description = "Category of a Capitation Notice"
    _order = "invoice_id, id"

    invoice_id = fields.Many2one("fraternity.peer.invoice", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="invoice_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="invoice_id.currency_id")
    name = fields.Char(string="Category", required=True)
    quantity = fields.Integer(string="Members", required=True)
    price = fields.Monetary(string="Per Member", required=True)
    amount = fields.Monetary(compute="_compute_amount", store=True)

    @api.depends("quantity", "price")
    def _compute_amount(self):
        for line in self:
            line.amount = line.quantity * line.price

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        lines._check_draft()
        return lines

    def write(self, vals):
        self._check_draft()
        result = super().write(vals)
        self._check_draft()  # neither the notice to which it goes now
        return result

    @api.ondelete(at_uninstall=False)
    def _check_draft(self):
        if not self.env.su and self.invoice_id.filtered(lambda i: i.state != "draft"):
            raise UserError(_("A notice that has been sent is not edited."))

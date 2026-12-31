from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError

DATE_FIELDS = {
    "notified": "notified_date",
    "delivered": "delivered_date",
    "read": "read_date",
    "acknowledged": "ack_date",
}
STATES = ["pending", *DATE_FIELDS]


class FraternityDocumentReceipt(models.Model):
    """What happened with a document in a body, and with each of its members.

    The receipt without a member is the answer of the body itself. A member of
    two lodges has one receipt in each: neither lodge learns about the other.
    Nobody writes here by hand, only the methods below.
    """

    _name = "fraternity.document.receipt"
    _description = "Document Receipt"
    _order = "document_id desc, body_id, member_name, id"

    document_id = fields.Many2one("fraternity.document", required=True, ondelete="cascade", index=True, readonly=True)
    body_id = fields.Many2one("fraternity.body", required=True, ondelete="cascade", index=True, readonly=True)
    company_id = fields.Many2one(related="body_id.company_id", store=True, index=True)
    membership_id = fields.Many2one("fraternity.membership", ondelete="cascade", index=True, readonly=True)
    member_name = fields.Char(related="membership_id.member_name", store=True, string="Member")
    blocked = fields.Boolean(related="membership_id.blocked", store=True)
    needs_ack = fields.Boolean(related="document_id.needs_ack")
    state = fields.Selection(
        [
            ("pending", "Not delivered"),
            ("notified", "Notified"),
            ("delivered", "Delivered"),
            ("read", "Read"),
            ("acknowledged", "Acknowledged"),
        ],
        required=True,
        default="pending",
        index=True,
        readonly=True,
    )
    notified_date = fields.Datetime(string="Notified On", readonly=True)
    delivered_date = fields.Datetime(string="Delivered On", readonly=True)
    read_date = fields.Datetime(string="Read On", readonly=True)
    ack_date = fields.Datetime(string="Acknowledged On", readonly=True)

    _once = models.Constraint(
        "UNIQUE NULLS NOT DISTINCT (document_id, body_id, membership_id)", "There is one receipt per document and member."
    )

    @api.depends("member_name", "body_id.display_name")
    def _compute_display_name(self):
        for receipt in self:
            receipt.display_name = receipt.member_name or receipt.body_id.display_name

    def _advance(self, state):
        """Go forward to ``state``; whoever has read does not go back."""
        earlier = STATES[: STATES.index(state)]
        behind = self.sudo().filtered(lambda receipt: receipt.state in earlier)
        now = fields.Datetime.now()
        behind.write({"state": state, DATE_FIELDS[state]: now})
        if state == "acknowledged":
            behind.filtered(lambda receipt: not receipt.read_date).write({"read_date": now})

    def _check_can_deliver(self):
        self.check_access("read")
        if not self.env.su:
            if not self.env.user.has_group("fraternity.group_secretary"):
                raise AccessError(_("Only the secretary records a delivery."))
            if self.filtered(lambda receipt: receipt.company_id not in self.env.companies):
                raise AccessError(_("The members belong to another body."))
        for document, receipts in self.grouped("document_id").items():
            if document.state != "published":
                raise UserError(_("The document is no longer published."))
            memberships = receipts.membership_id
            if len(memberships) != len(receipts):
                raise UserError(_("Choose members, not the body."))
            unable = memberships.sudo() - document._get_reached_memberships([("id", "in", memberships.ids)])
            if unable:
                raise UserError(_("The document is not for these members: %s.", ", ".join(unable.mapped("member_name"))))

    def action_delivered_by_hand(self):
        self._check_can_deliver()
        self._advance("delivered")

    def action_read_in_meeting(self):
        self._check_can_deliver()
        self._advance("read")

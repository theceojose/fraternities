from odoo import _, api, fields, models

from odoo.addons.fraternity_return.models.exchange_document import field


class FraternityPeerSnapshot(models.Model):
    """Contacts and balances of a connected body, as they were last night.

    It is only to be consulted: it is kept apart and never changes the
    register. Each copy replaces the previous one.
    """

    _name = "fraternity.peer.snapshot"
    _description = "Consultation Copy"
    _order = "peer_id, name, id"

    peer_id = fields.Many2one("fraternity.peer", string="Body", required=True, ondelete="cascade", index=True, readonly=True)
    company_id = fields.Many2one(related="peer_id.company_id", store=True, index=True)
    membership_uuid = fields.Char(required=True, readonly=True, index=True)
    date = fields.Datetime(string="Copied On", readonly=True)
    name = fields.Char(readonly=True)
    number = fields.Char(string="Member Number", readonly=True)
    state = fields.Selection(selection=lambda self: self.env["fraternity.membership"]._fields["state"].selection, readonly=True)
    email = fields.Char(readonly=True)
    phone = fields.Char(readonly=True)
    street = fields.Char(readonly=True)
    zip = fields.Char(readonly=True)
    city = fields.Char(readonly=True)
    balance = fields.Float(string="Pending", digits=(16, 2), readonly=True)
    overdue = fields.Float(digits=(16, 2), readonly=True)
    currency = fields.Char(readonly=True)

    @api.model
    def _exchange_fields(self):
        states = [value for value, _label in self.env["fraternity.membership"]._fields["state"].selection]
        return {
            "date": field(_("Date of the copy"), "datetime", required=True),
            "members": field(
                _("Members"),
                "list",
                required=True,
                fields={
                    "membership_uuid": field(_("Identifier of the membership"), "uuid", required=True),
                    "name": field(_("Name"), required=True),
                    "number": field(_("Member number")),
                    "state": field(_("State"), "code", required=True, choices=states),
                    "email": field(_("Email")),
                    "phone": field(_("Phone")),
                    "street": field(_("Address")),
                    "zip": field(_("Postal code")),
                    "city": field(_("City")),
                    "balance": field(_("Pending dues"), "float"),
                    "overdue": field(_("Overdue dues"), "float"),
                    "currency": field(_("Currency"), "code"),
                },
            ),
        }

    @api.model
    def _collect(self, peer):
        """Queue the copy of the day, once."""
        Message = self.env["fraternity.exchange.message"].sudo()
        today = fields.Datetime.now().replace(hour=0, minute=0, second=0)
        if Message.search_count([("peer_id", "=", peer.id), ("type", "=", "copy"), ("direction", "=", "out"), ("create_date", ">=", today)], limit=1):
            return
        memberships = self.env["fraternity.membership"].sudo().search(
            [("body_id", "=", peer.body_id.id), ("blocked", "=", False), ("state", "in", ("active", "leave", "suspended"))]
        )
        if memberships:
            payload = {"date": fields.Datetime.to_string(fields.Datetime.now()), "members": [self._prepare_member(m) for m in memberships]}
            Message._queue(peer, "copy", payload, subject="copy", by_hand=False)

    @api.model
    def _prepare_member(self, membership):
        member = membership.member_id
        values = {
            "membership_uuid": membership.uuid,
            "name": member.name,
            "number": membership.number or None,
            "state": membership.state,
            **{name: member[name] or None for name in ("email", "phone", "street", "zip", "city")},
            "balance": None,
            "overdue": None,
            "currency": None,
        }
        if "dues_balance" in membership._fields:  # only with the treasury
            values.update(
                balance=round(membership.dues_balance, 2), overdue=round(membership.dues_overdue, 2), currency=membership.company_id.currency_id.name
            )
        return values

    @api.model
    def _from_payload(self, payload, body):
        peer = self.env["fraternity.peer"]._for_body(body, "subordinate")
        Snapshot = self.sudo()
        blocked = self.env["fraternity.membership"].sudo().with_context(active_test=False).search(
            [("body_id", "=", body.id), ("blocked", "=", True)]
        ).mapped("uuid")
        Snapshot.search([("peer_id", "=", peer.id)]).unlink()
        return Snapshot.create(
            [
                {**line, "peer_id": peer.id, "date": payload["date"]}
                for line in payload["members"]
                if line["membership_uuid"] not in blocked
            ]
        )

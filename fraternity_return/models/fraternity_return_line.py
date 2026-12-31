from odoo import _, api, fields, models

from .exchange_document import field


class FraternityReturnLine(models.Model):
    """A fact that a return declares, as it was when it was declared.

    ``data`` holds plain values, listed for each kind of line in
    ``_get_snapshot_fields``, so what was accepted does not change with the
    register. Nobody has permission to write a line.
    """

    _name = "fraternity.return.line"
    _description = "Line of a Return"
    _order = "return_id desc, sequence, id"

    return_id = fields.Many2one("fraternity.return", required=True, ondelete="cascade", index=True)
    body_id = fields.Many2one(related="return_id.body_id", store=True, index=True)
    company_id = fields.Many2one(related="return_id.company_id", store=True, index=True)
    superior_company_id = fields.Many2one(related="return_id.superior_company_id", store=True, index=True)
    sequence = fields.Integer(string="No.", readonly=True)
    kind = fields.Selection(
        [
            ("movement", "Movements"),
            ("degree", "Degrees"),
            ("officer", "Officers"),
            ("count", "Members by category"),
            ("member", "Active members"),
        ],
        required=True,
        readonly=True,
    )
    movement_id = fields.Many2one("fraternity.movement", ondelete="set null", index=True, readonly=True)
    award_id = fields.Many2one("fraternity.degree.award", ondelete="set null", index=True, readonly=True)
    term_id = fields.Many2one("fraternity.office.term", ondelete="set null", index=True, readonly=True)
    membership_id = fields.Many2one("fraternity.membership", ondelete="set null", index=True, readonly=True)
    blocked = fields.Boolean(compute="_compute_blocked", store=True, compute_sudo=True)
    data = fields.Json(readonly=True)
    member_uuid = fields.Char(compute="_compute_from_data", store=True, index=True)
    member_name = fields.Char(string="Member", compute="_compute_from_data", store=True)
    member_number = fields.Char(string="Member Number", compute="_compute_from_data", store=True)
    date = fields.Date(compute="_compute_from_data", store=True)
    date_end = fields.Date(string="Until", compute="_compute_from_data", store=True)
    quantity = fields.Integer(compute="_compute_from_data", store=True)
    description = fields.Char(compute="_compute_description")
    error = fields.Text(string="What Is Wrong", readonly=True)

    @api.depends("movement_id.blocked", "award_id.blocked", "term_id.blocked", "membership_id.blocked")
    def _compute_blocked(self):
        for line in self:
            line.blocked = any(line[name].blocked for name in ("movement_id", "award_id", "term_id", "membership_id"))

    @api.depends("data")
    def _compute_from_data(self):
        for line in self:
            data = line.data or {}
            line.member_uuid = data.get("member_uuid")
            line.member_name = data.get("member_name")
            line.member_number = data.get("member_number")
            line.date = data.get("date")
            line.date_end = data.get("date_end")
            line.quantity = data.get("count") or 0

    @api.depends("data", "kind")
    @api.depends_context("lang")
    def _compute_description(self):
        Document = self.env["fraternity.exchange.document"]
        categories = dict(self._get_categories())
        states = dict(self.env["fraternity.membership"]._fields["state"]._description_selection(self.env))
        kinds = dict(self.env["fraternity.membership"]._fields["kind"]._description_selection(self.env))

        names = {}

        def name(line, model, key):
            order = line.sudo().return_id.order_id
            if (model, key, order) not in names:
                record = Document._exchange_find(model, key, order)
                names[model, key, order] = record.with_context(lang=self.env.lang).name or key or ""
            return names[model, key, order]

        for line in self:
            data = line.data or {}
            if line.kind == "movement":
                text = name(line, "fraternity.movement.type", data.get("type"))
            elif line.kind == "degree":
                text = name(line, "fraternity.degree", data.get("degree"))
                if data.get("cancelled"):
                    text = _("Cancelled: %s", text)
                elif data.get("initial_load"):
                    text = _("%s (from an earlier register)", text)
            elif line.kind == "officer":
                text = name(line, "fraternity.office", data.get("office"))
            elif line.kind == "count":
                text = categories.get(data.get("category"), "")
            else:
                degree = name(line, "fraternity.degree", data.get("degree"))
                text = " · ".join(part for part in (kinds.get(data.get("membership_kind")), states.get(data.get("state")), degree) if part)
            line.description = text if data else _("Data destroyed")

    @api.model
    def _get_categories(self):
        """Categories of the count: those there are on the last day, and the changes of the period."""
        return [
            ("principal", _("Active, principal")),
            ("secondary", _("Active, secondary")),
            ("honorary", _("Active, honorary")),
            ("direct", _("Active, direct")),
            ("leave", _("On leave")),
            ("suspended", _("Suspended")),
            ("admitted", _("Admitted in the period")),
            ("joined", _("Arrived from other bodies in the period")),
            ("left", _("Left in the period")),
            ("deceased", _("Deceased in the period")),
        ]

    @api.model
    def _get_snapshot_fields(self):
        """Fields of ``data`` in each kind of line, in the order of the lines."""
        Membership = self.env["fraternity.membership"]
        kinds = [value for value, _label in Membership._fields["kind"].selection]
        member = {
            "membership_uuid": field(_("Identifier of the membership"), "uuid", required=True),
            "member_uuid": field(_("Identifier of the member"), "uuid", required=True),
            "member_number": field(_("Member number")),
            "member_name": field(_("Name"), required=True),
        }
        return {
            "movement": {
                "uuid": field(_("Identifier"), "uuid", required=True),
                **member,
                "membership_kind": field(_("Kind of membership"), "code", required=True, choices=kinds),
                "type": field(_("Movement"), "code", required=True),
                "date": field(_("Date"), "date", required=True),
                "date_end": field(_("Until"), "date"),
                "authorization": field(_("Reference of the authorization")),
                "reverses": field(_("Movement that it cancels"), "uuid"),
            },
            "degree": {
                "uuid": field(_("Identifier"), "uuid", required=True),
                **member,
                "degree": field(_("Degree"), "code", required=True),
                "date": field(_("Date"), "date", required=True),
                "dispensation": field(_("Reference of the dispensation")),
                "initial_load": field(_("Loaded from an earlier register"), "bool", required=True),
                "cancelled": field(_("Cancelled"), "bool", required=True),
            },
            "officer": {
                "uuid": field(_("Identifier"), "uuid", required=True),
                **member,
                "office": field(_("Office"), "code", required=True),
                "date": field(_("Installed on"), "date", required=True),
                "date_end": field(_("Planned end"), "date"),
            },
            "count": {
                "category": field(_("Category"), "code", required=True, choices=[value for value, _label in self._get_categories()]),
                "count": field(_("Number of members"), "int", required=True),
            },
            "member": {
                **member,
                "membership_kind": field(_("Kind of membership"), "code", required=True, choices=kinds),
                "state": field(_("State"), "code", required=True, choices=["active", "leave", "suspended"]),
                "degree": field(_("Degree"), "code"),
                "date": field(_("Member since"), "date"),
            },
        }

    @api.model
    def _find_links(self, kind, data, body):
        """Records of ``body`` that a line received from outside is about."""
        model = {"movement": "fraternity.movement", "degree": "fraternity.degree.award", "officer": "fraternity.office.term"}.get(kind)
        name = {"movement": "movement_id", "degree": "award_id", "officer": "term_id"}.get(kind)
        links = {}
        if model:
            links[name] = self.env[model].sudo().search([("uuid", "=", data["uuid"]), ("body_id", "=", body.id)]).id
        if data.get("membership_uuid"):
            membership = self.env["fraternity.membership"].sudo().with_context(active_test=False).search(
                [("uuid", "=", data["membership_uuid"]), ("body_id", "=", body.id)]
            )
            links["membership_id"] = membership.id
        return links

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError

DATES = ("birth_date", "state_date", "state_until", "date_joined", "office_date")


class FraternityEntryRequest(models.Model):
    """Entry of an existing member that waits for the superior body.

    Either somebody of another body, found by number and surname, or somebody
    who arrives from another jurisdiction. There is no membership until the
    answer arrives, so the body reads only what it typed itself.
    """

    _name = "fraternity.entry.request"
    _description = "Entry Request"
    _inherit = ["fraternity.uuid.mixin"]
    _order = "id desc"

    body_id = fields.Many2one("fraternity.body", required=True, ondelete="cascade", index=True, readonly=True)
    company_id = fields.Many2one(related="body_id.company_id", store=True, index=True)
    order_id = fields.Many2one(related="body_id.order_id", store=True)
    type_id = fields.Many2one("fraternity.movement.type", required=True, ondelete="restrict", readonly=True)
    authority = fields.Char(related="type_id.authority")
    member_id = fields.Many2one(
        "fraternity.member",
        ondelete="cascade",
        index=True,
        readonly=True,
        groups="fraternity.group_supervisor,base.group_system",
        help="Person already in the register. Only the superior body knows it before the answer.",
    )
    is_known = fields.Boolean(string="Already in the Register", readonly=True)
    blocked = fields.Boolean(related="member_id.blocked", store=True)
    name = fields.Char(required=True, readonly=True)
    number = fields.Char(string="Member Number")
    import_ref = fields.Char(string="Identifier in the List", readonly=True)
    kind = fields.Selection(selection=lambda self: self.env["fraternity.membership"]._fields["kind"].selection, readonly=True)
    date_joined = fields.Date(string="Member Since", readonly=True)
    data = fields.Json(readonly=True, help="What the body wrote, to load it when the answer arrives.")
    balance_date = fields.Date(readonly=True)
    state = fields.Selection(
        [("waiting", "Waiting for authorization"), ("done", "Recorded"), ("refused", "Refused")],
        default="waiting",
        required=True,
        readonly=True,
        copy=False,
        index=True,
    )
    date_closed = fields.Date(readonly=True, copy=False)
    authorization_ref = fields.Char(string="Authorization Received", help="Number or reference of the letter.", copy=False)
    authorization_date = fields.Date(copy=False)
    authorization_file = fields.Binary(attachment=True, copy=False)
    authorization_filename = fields.Char(copy=False)
    membership_id = fields.Many2one("fraternity.membership", readonly=True, copy=False, ondelete="set null")

    # The only ones that the secretary writes, while it waits.
    _answer_fields = {"number", "authorization_ref", "authorization_date", "authorization_file", "authorization_filename"}

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su:
            raise AccessError(_("A request is opened when a member is added."))
        return super().create(vals_list)

    def write(self, vals):
        if not self.env.su:
            if vals.keys() - self._answer_fields:
                raise AccessError(_("A request advances with its buttons."))
            if self.filtered(lambda r: r.state != "waiting"):
                raise UserError(_("The request already has an answer."))
            if "number" in vals and self.filtered("is_known"):
                raise UserError(_("The number identifies the person and does not change: delete the request and add the person again."))
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_done(self):
        if not self.env.su and self.filtered(lambda r: r.state == "done"):
            raise UserError(_("A recorded request is part of the history and is not deleted."))

    @api.model
    def _open(self, body, row, movement_type, balance_date, member=None):
        """Keep a checked row until the answer arrives."""
        data = {**row, **{key: fields.Date.to_string(row[key]) or False for key in DATES}}
        data["degrees"] = {str(degree): fields.Date.to_string(day) for degree, day in row["degrees"].items()}
        request = self.create(
            {
                "body_id": body.id,
                "type_id": movement_type.id,
                "member_id": member.id if member else False,
                "is_known": bool(member),
                "name": row["name"],
                "number": row["number"],
                "import_ref": row["ref"],
                "kind": row["kind"],
                "date_joined": row["date_joined"],
                "data": data,
                "balance_date": balance_date,
            }
        )
        request._after_waiting()
        return request

    def _get_row(self):
        self.ensure_one()
        row = {**self.data, "number": (self.number or "").strip() or False}
        row.update({key: fields.Date.to_date(row[key]) for key in DATES})
        row["degrees"] = {int(degree): fields.Date.to_date(day) for degree, day in row["degrees"].items()}
        return row

    def _has_principal_elsewhere(self):
        self.ensure_one()
        return bool(
            self.member_id.with_context(active_test=False).membership_ids.filtered(
                lambda m: m.order_id == self.order_id and m.kind == "principal" and m.state in ("active", "leave", "suspended")
            )
        )

    def _is_authorized(self):
        """Hook: with a Grand Lodge in the system, its answer counts."""
        self.ensure_one()
        return bool(self.authorization_ref and self.authorization_date)

    def _after_waiting(self):
        """Hook: ask the Grand Lodge."""

    def action_confirm(self):
        """The answer has arrived: the membership is created with its history."""
        self.check_access("write")
        for request in self:
            if request.state != "waiting":
                raise UserError(_("The request already has an answer."))
            if not request._is_authorized():
                raise UserError(_("Write the reference and the date of the authorization received."))
            loader = self.env["fraternity.member.loader"]._silent()
            request = request.with_env(loader.env)
            authorization = {} if request.is_known else {
                "authorization_ref": request.authorization_ref,
                "authorization_date": request.authorization_date,
                "authorization_file": request.authorization_file,
                "authorization_filename": request.authorization_filename,
            }
            row = request._get_row()
            if row["kind"] == "principal" and request._has_principal_elsewhere():
                # The list of a body does not know it, and there is only one in the order.
                row["kind"] = request.kind = "secondary"
            membership, _recorded = loader._enter(
                request.body_id, row, request.type_id, request.balance_date, request.member_id, authorization
            )
            request.write(
                {
                    "state": "done",
                    "membership_id": membership.id,
                    "member_id": membership.member_id.id,
                    "number": membership.number,
                    "data": False,
                    "date_closed": fields.Date.context_today(self),
                }
            )
        if len(self) == 1:
            return {
                "type": "ir.actions.act_window",
                "res_model": "fraternity.membership",
                "view_mode": "form",
                "res_id": self.sudo().membership_id.id,
            }
        return True

    def action_refuse(self):
        self.check_access("write")
        if self.filtered(lambda r: r.state != "waiting"):
            raise UserError(_("The request already has an answer."))
        self.sudo().write({"state": "refused", "data": False, "member_id": False, "date_closed": fields.Date.context_today(self)})

    @api.autovacuum
    def _gc_refused(self):
        """A refused request is kept as long as a rejected candidate."""
        today = fields.Date.today()
        refused = self.sudo().search([("state", "=", "refused")])
        refused.filtered(
            lambda r: r.date_closed + relativedelta(months=r.body_id._get_root().rejected_months) <= today
        ).unlink()

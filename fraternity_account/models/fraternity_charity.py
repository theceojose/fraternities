from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError


class FraternityCharityEntry(models.Model):
    """Money that enters or leaves the charity fund.

    What is collected is written per meeting: a date and an amount. Who gave
    how much is never recorded.
    """

    _name = "fraternity.charity.entry"
    _description = "Charity Fund Entry"
    _order = "date desc, id desc"

    body_id = fields.Many2one(
        "fraternity.body",
        required=True,
        ondelete="restrict",
        index=True,
        default=lambda self: self.env["fraternity.treasury"].search([("company_id", "=", self.env.company.id)], limit=1).body_id,
        domain="[('company_id', 'in', allowed_company_ids)]",
    )
    company_id = fields.Many2one(related="body_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    kind = fields.Selection([("in", "Collected"), ("out", "Given")], required=True, default="in")
    date = fields.Date(required=True, default=fields.Date.context_today, help="Day of the meeting, if it was collected in one.")
    amount = fields.Monetary(required=True)
    concept = fields.Char(help="Without the name of who gave or who receives.")
    state = fields.Selection([("draft", "Draft"), ("posted", "Recorded"), ("cancelled", "Cancelled")], default="draft", readonly=True, copy=False)
    move_id = fields.Many2one("account.move", string="Journal Entry", readonly=True, copy=False, ondelete="restrict")

    _amount_check = models.Constraint("CHECK(amount > 0)", "The amount must be positive.")

    @api.depends("kind", "date")
    def _compute_display_name(self):
        labels = dict(self._fields["kind"]._description_selection(self.env))
        for entry in self:
            entry.display_name = f"{labels.get(entry.kind, '')} {fields.Date.to_string(entry.date) or ''}".strip()

    @api.constrains("kind", "concept")
    def _check_concept(self):
        if self.filtered(lambda entry: entry.kind == "out" and not entry.concept):
            raise ValidationError(_("Write what the money was given for."))

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su and any({"state", "move_id"} & vals.keys() for vals in vals_list):
            raise AccessError(_("The entry is recorded with its button."))
        return super().create(self._with_protected_defaults(vals_list, {"state", "move_id"}))

    def write(self, vals):
        if not self.env.su:
            self.check_access("write")
            if {"state", "move_id"} & vals.keys():
                raise AccessError(_("The entry is recorded with its button."))
            if vals and self.filtered(lambda entry: entry.state != "draft"):
                raise UserError(_("A recorded entry is not edited: cancel it and write the right one."))
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_recorded(self):
        if self.filtered(lambda entry: entry.state != "draft"):
            raise UserError(_("A recorded entry is not deleted: cancel it."))

    def action_post(self):
        self.check_access("write")
        for entry in self:
            if entry.state != "draft":
                raise UserError(_("The entry is already recorded."))
            treasury = self.env["fraternity.treasury"].search([("body_id", "=", entry.body_id.id)], limit=1)
            if not treasury.charity_journal_id:
                raise UserError(_("Set up first the treasury of the body."))
            if entry.kind == "out" and not entry._is_in_fund(treasury):
                raise UserError(_("The charity fund does not have that much."))
            label = _("Charity fund: collected") if entry.kind == "in" else _("Charity fund: %s", entry.concept)
            amount = entry.amount if entry.kind == "in" else -entry.amount
            move = (
                self.env["account.move"]
                .with_company(entry.company_id)
                .create(
                    {
                        "move_type": "entry",
                        "journal_id": treasury.charity_journal_id.id,
                        "date": entry.date,
                        "ref": label,
                        "line_ids": [
                            (0, 0, {"name": label, "account_id": account.id, "balance": balance})
                            for account, balance in (
                                (treasury.charity_journal_id.default_account_id, amount),
                                (treasury.charity_account_id, -amount),
                            )
                        ],
                    }
                )
            )
            move.action_post()
            entry.sudo().write({"state": "posted", "move_id": move.id})
        return True

    def _is_in_fund(self, treasury):
        """Whether the amount of this entry can be taken out of the fund."""
        self.ensure_one()
        # sudo: only to wait for whoever is recording another entry right now.
        treasury.sudo().lock_for_update()
        treasury.invalidate_recordset(["charity_balance"])  # it changes with each entry
        return self.currency_id.compare_amounts(self.amount, treasury.charity_balance) <= 0

    def action_cancel(self):
        self.check_access("write")
        for entry in self:
            if entry.state != "posted":
                raise UserError(_("Only a recorded entry can be cancelled."))
            if entry.kind == "in" and not entry._is_in_fund(
                self.env["fraternity.treasury"].search([("body_id", "=", entry.body_id.id)], limit=1)
            ):
                raise UserError(_("Part of this money has already been given: record the right amount first, and then cancel this entry."))
            entry.sudo().state = "cancelled"  # first, because it protects the journal entry
            entry.move_id.button_draft()
            entry.move_id.button_cancel()
        return True

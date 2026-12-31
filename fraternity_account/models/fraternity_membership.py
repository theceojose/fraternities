from collections import defaultdict

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError

BALANCE_GROUPS = "fraternity.group_officer,fraternity.group_supervisor"


class FraternityMembership(models.Model):
    """What a member owes to this body, and only to this one.

    The other bodies of the member cannot open this record, so they do not see
    the debt either.
    """

    _inherit = "fraternity.membership"

    currency_id = fields.Many2one(related="company_id.currency_id")
    dues_status = fields.Selection(
        [("ok", "Up to date"), ("review", "Payment to review"), ("debt", "In debt")],
        string="Dues",
        compute="_compute_dues",
        search="_search_dues_status",
        compute_sudo=True,
        groups=BALANCE_GROUPS,
        help="Payment to review: there is money of the member not matched yet with an invoice, and it covers the debt.",
    )
    in_good_standing = fields.Boolean(
        string="In Good Standing",
        compute="_compute_dues",
        search="_search_in_good_standing",
        compute_sudo=True,
        groups=BALANCE_GROUPS,
        help="Nothing is overdue in this body. It is computed, not a state.",
    )
    dues_balance = fields.Monetary(string="Pending", compute="_compute_dues", compute_sudo=True, groups=BALANCE_GROUPS)
    dues_overdue = fields.Monetary(string="Overdue", compute="_compute_dues", compute_sudo=True, groups=BALANCE_GROUPS)
    dues_review = fields.Monetary(
        string="Payments to Review", compute="_compute_dues", compute_sudo=True, groups=BALANCE_GROUPS, help="Not matched with any invoice yet."
    )
    dues_unpaid_months = fields.Integer(string="Unpaid Months", compute="_compute_dues", compute_sudo=True, groups=BALANCE_GROUPS)
    dues_charge_ids = fields.One2many(
        "fraternity.dues.charge", "membership_id", string="Charges", groups="fraternity.group_treasurer,fraternity.group_supervisor"
    )
    dues_exemption_ids = fields.One2many(
        "fraternity.dues.exemption", "membership_id", string="Exemptions", groups="fraternity.group_treasurer,fraternity.group_supervisor"
    )
    dues_opening_move_id = fields.Many2one("account.move", readonly=True, copy=False, ondelete="set null", groups="base.group_system")
    dues_opening_date = fields.Date(readonly=True, copy=False, groups=BALANCE_GROUPS, help="The months up to this day are in the opening balance.")
    dues_reminded_on = fields.Date(string="Last Reminder", readonly=True, copy=False, groups=BALANCE_GROUPS)
    dues_removal_on = fields.Date(readonly=True, copy=False, groups=BALANCE_GROUPS, help="Day on which the removal was proposed.")

    _dues_fields = {"dues_opening_move_id", "dues_opening_date", "dues_reminded_on", "dues_removal_on"}

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            self._check_protected_dues(vals)
        return super().create(self._with_protected_defaults(vals_list, self._dues_fields))

    def write(self, vals):
        self._check_protected_dues(vals)
        return super().write(vals)

    def _check_protected_dues(self, vals):
        if not self.env.su and self._dues_fields & vals.keys():
            raise AccessError(_("The treasury fills in this data."))

    # Balance ---------------------------------------------------------------

    @api.depends("member_id.partner_id", "company_id")
    def _compute_dues(self):
        figures = self._get_dues_figures()
        for membership in self:
            values = figures[membership.id]
            membership.dues_balance = values["balance"]
            membership.dues_overdue = values["overdue"]
            membership.dues_review = values["review"]
            membership.dues_unpaid_months = values["months"]
            membership.dues_status = values["status"]
            membership.in_good_standing = values["status"] != "debt"

    def _get_dues_figures(self):
        """Read the balance from the entries, always as they are now.

        Each instalment counts with its own due date: the date of the invoice
        is that of the last one. sudo: officers without accounting rights see
        the figures, and the domains limit them to these memberships.
        """
        today = fields.Date.context_today(self)
        result = {
            membership_id: {"balance": 0.0, "overdue": 0.0, "review": 0.0, "months": 0, "status": "ok"}
            for membership_id in self._ids
        }
        ids = self._origin.ids
        lines = self.env["account.move.line"].sudo().search(
            [
                ("move_id.fraternity_membership_id", "in", ids),
                ("parent_state", "=", "posted"),
                ("account_type", "=", "asset_receivable"),
                ("amount_residual", ">", 0),
            ]
        )
        overdue_by_move = defaultdict(float)
        for line in lines:
            values = result[line.move_id.fraternity_membership_id.id]
            values["balance"] += line.amount_residual
            if (line.date_maturity or line.date) < today:
                values["overdue"] += line.amount_residual
                overdue_by_move[line.move_id] += line.amount_residual
        months = defaultdict(set)
        for move, overdue in overdue_by_move.items():
            for charge, pending in reversed(move._get_dues_residuals().items()):
                if pending and overdue > 0 and charge.month <= today:
                    months[move.fraternity_membership_id.id].add(charge.month)
                    overdue -= pending
        unmatched = self._get_unmatched_payments()
        for membership in self:
            values = result[membership._ids[0]]
            values["months"] = len(months[membership._origin.id])
            currency = membership.company_id.sudo().currency_id
            values["review"] = unmatched.get((membership.member_id.sudo().partner_id.id, membership.company_id.id), 0.0)
            if currency.compare_amounts(values["overdue"], values["review"]) > 0:
                values["status"] = "debt"
            elif not currency.is_zero(values["review"]):
                values["status"] = "review"
        return result

    def _get_unmatched_payments(self):
        """Money of the member that no invoice has taken yet, by contact and company."""
        partners, companies = self.sudo().member_id.partner_id, self.sudo().company_id
        result = defaultdict(float)
        for partner, company, amount in self.env["account.move.line"].sudo()._read_group(
            [
                ("partner_id", "in", partners.ids),
                ("company_id", "in", companies.ids),
                ("parent_state", "=", "posted"),
                ("account_type", "=", "asset_receivable"),
                ("amount_residual", "<", 0),
            ],
            ["partner_id", "company_id"],
            ["amount_residual:sum"],
        ):
            result[partner.id, company.id] -= amount
        # Lines of the bank statement that wait to be reconciled.
        for line in self.env["account.bank.statement.line"].sudo().search(
            [
                ("partner_id", "in", partners.ids),
                ("company_id", "in", companies.ids),
                ("is_reconciled", "=", False),
                ("amount", ">", 0),
                ("move_id.state", "=", "posted"),
            ]
        ):
            result[line.partner_id.id, line.company_id.id] += abs(line.amount_residual)
        return result

    def _search_dues_status(self, operator, value):
        if operator not in ("in", "not in"):
            return NotImplemented
        # sudo: the same figures as above; the rules apply to the result.
        lines = self.env["account.move.line"].sudo()._read_group(
            [
                ("company_id", "in", self.env.companies.ids),
                ("account_type", "=", "asset_receivable"),
                ("parent_state", "=", "posted"),
                ("amount_residual", "!=", 0),
            ],
            ["partner_id"],
        )
        waiting = self.env["account.bank.statement.line"].sudo()._read_group(
            [("company_id", "in", self.env.companies.ids), ("is_reconciled", "=", False), ("partner_id", "!=", False)], ["partner_id"]
        )
        partner_ids = [partner.id for (partner,) in [*lines, *waiting] if partner]
        candidates = self.sudo().with_context(active_test=False).search(
            [("member_id.partner_id", "in", partner_ids), ("company_id", "in", self.env.companies.ids)]
        )
        figures = candidates._get_dues_figures()
        wanted = set(value)
        others = "ok" in wanted
        matching = [record_id for record_id, values in figures.items() if (values["status"] in wanted) != others]
        # Whoever has no entries is up to date, so that search is by exclusion.
        positive = (operator == "in") != others
        return [("id", "in" if positive else "not in", matching)]

    def _search_in_good_standing(self, operator, value):
        if operator not in ("in", "not in"):
            return NotImplemented
        statuses = [status for status in ("ok", "review", "debt") if (status != "debt") in set(value)]
        return self._search_dues_status(operator, statuses)

    def _get_debt_on(self, date):
        """What must be settled to leave on ``date``: not the later months."""
        self.ensure_one()
        values = self._get_dues_figures()[self.id]
        later = self.sudo().dues_charge_ids.filtered(lambda c: c.state == "issued" and c.month > date)
        debt = values["balance"] - sum(later.mapped("amount_residual")) - values["review"]
        return max(self.company_id.sudo().currency_id.round(debt), 0.0)

    # Exemptions and months not owed ----------------------------------------

    def _is_dues_exempt(self, plan, month):
        self.ensure_one()
        return bool(
            self.sudo().dues_exemption_ids.filtered(
                lambda e: (not e.plan_id or e.plan_id == plan) and e.date_start <= month and (not e.date_end or month <= e.date_end)
            )
        )

    def _get_unowed_charges(self):
        """Months invoiced in advance that a departure, a leave or an exemption undo."""
        charges = self.sudo().dues_charge_ids.filtered(lambda c: c.state == "issued" and c.move_id.state == "posted")
        return charges.filtered(
            lambda c: not c.membership_id._bears_dues_on(c.month) or c.membership_id._is_dues_exempt(c.plan_id, c.month)
        )

    def _after_refresh(self):
        result = super()._after_refresh()
        for membership in self.sudo():
            if membership._get_unowed_charges():
                membership._notify_officers("treasurer", _("Some months were charged and are not owed: review the dues."))
        return result

    def action_credit_unowed(self):
        """Credit note for the months charged that are not owed."""
        self._check_can_charge()
        credits = self.env["account.move"]
        for membership in self:
            for move, charges in membership._get_unowed_charges().grouped("move_id").items():
                credits |= membership._create_credit_note(move, charges)
        if not credits:
            raise UserError(_("There is no month to give back."))
        return True

    def _create_credit_note(self, move, charges):
        self.ensure_one()
        run = self.env["fraternity.dues.run"]
        # Permissions of the treasurer, not sudo: it is an ordinary credit note.
        move = move.with_env(self.env).with_company(self.company_id)
        credit = move.create(
            {
                "move_type": "out_refund",
                "company_id": move.company_id.id,
                "journal_id": move.journal_id.id,
                "partner_id": move.partner_id.id,
                "fraternity_membership_id": self.id,
                "reversed_entry_id": move.id,
                "fiscal_position_id": False,
                "invoice_date": fields.Date.context_today(self),
                "invoice_payment_term_id": False,
                "invoice_line_ids": [
                    (
                        0,
                        0,
                        {
                            "name": run._get_line_name(line_charges.plan_id, line_charges),
                            "product_id": line.product_id.id,
                            "account_id": line.account_id.id,
                            "quantity": 1,
                            "price_unit": sum(line_charges.mapped("amount")),
                            "tax_ids": [(6, 0, line.tax_ids.ids)],
                        },
                    )
                    for line, line_charges in charges.grouped("invoice_line_id").items()
                ],
            }
        )
        charges.credit_move_id = credit
        credit.action_post()
        receivable = (credit | move).line_ids.filtered(lambda l: l.account_type == "asset_receivable" and not l.reconciled)
        if len(receivable.move_id) > 1:
            receivable.reconcile()
        return credit

    def _check_can_charge(self):
        self.check_access("read")
        self._raise_if_not_mine()
        if not self.env.su and not self.env.user.has_group("fraternity.group_treasurer"):
            raise AccessError(_("Only the treasurer of the body can do this."))

    # Opening balance -------------------------------------------------------

    def _create_opening_balance(self, amount, date):
        """Post the debt that the member brings from before the installation.

        A negative amount is money in favour of the member. The import calls it
        for a secretary, who has no accounting rights: hence the sudo. Calling
        it again with the same data returns the same entry.
        """
        self.ensure_one()
        date = fields.Date.to_date(date)
        membership = self.sudo().with_company(self.company_id)
        currency = membership.currency_id
        previous = membership.dues_opening_move_id
        if previous and previous.state == "posted":
            sign = -1 if previous.move_type == "out_refund" else 1
            if previous.invoice_date == date and not currency.compare_amounts(previous.amount_total * sign, amount):
                return previous.with_env(self.env)
            raise UserError(_("The member already has another opening balance: cancel its invoice before loading a new one."))
        if currency.is_zero(amount):
            return self.env["account.move"]
        treasury = self.env["fraternity.treasury"].sudo().search([("body_id", "=", membership.body_id.id)], limit=1)
        if not treasury:
            raise UserError(_("Set up first the treasury of the body."))
        move = membership.env["account.move"].create(
            {
                "move_type": "out_invoice" if amount > 0 else "out_refund",
                "company_id": membership.company_id.id,
                "journal_id": treasury.dues_journal_id.id,
                "partner_id": membership.member_id.partner_id.id,
                "fraternity_membership_id": membership.id,
                "fiscal_position_id": False,
                "invoice_date": date,
                "invoice_payment_term_id": False,
                "invoice_date_due": date,
                "invoice_line_ids": [
                    (
                        0,
                        0,
                        {
                            "name": _("Opening balance"),
                            "quantity": 1,
                            "price_unit": abs(amount),
                            "account_id": treasury._get_opening_account().id,
                            "tax_ids": [(6, 0, [])],
                        },
                    )
                ],
            }
        )
        move.action_post()
        membership.write({"dues_opening_move_id": move.id, "dues_opening_date": date})
        return move.with_env(self.env)

    # Follow-up -------------------------------------------------------------

    def _propose_removal(self, limit):
        """A task for the secretary, once, while the debt lasts. Never automatic."""
        today = fields.Date.context_today(self)
        for membership in self.sudo():
            reached = (
                limit
                and membership.state in ("active", "leave", "suspended")
                and membership.dues_status == "debt"
                and membership.dues_unpaid_months >= limit
            )
            if reached and not membership.dues_removal_on:
                membership._notify_officers(
                    "secretary",
                    _("Unpaid dues: consider the removal of the member."),
                    note=_("Unpaid months: %s. Nothing changes until you record a movement.", membership.dues_unpaid_months),
                )
                membership.dues_removal_on = today
            elif not reached and membership.dues_removal_on:
                membership.dues_removal_on = False

    def action_send_dues_reminder(self):
        self._check_can_charge()
        sent = self._send_dues_reminder()
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "type": "success" if sent else "warning",
                "message": _(
                    "Reminders sent: %(sent)s. Without one: %(skipped)s (nothing pending, no email, or already reminded).",
                    sent=len(sent),
                    skipped=len(self - sent),
                ),
                "next": {"type": "ir.actions.act_window_close"},
            },
        }

    def _send_dues_reminder(self):
        """Email that says neither who asks for the money nor why."""
        today = fields.Date.context_today(self)
        treasuries = self.env["fraternity.treasury"].sudo().search([("body_id", "in", self.body_id.ids)])
        days = {treasury.body_id: treasury.reminder_days for treasury in treasuries}
        sent = self.browse()
        for membership in self.sudo():
            partner = membership.member_id.partner_id
            waits = membership.dues_reminded_on and today < membership.dues_reminded_on + relativedelta(
                days=days.get(membership.body_id, 30)
            )
            pending = membership.dues_balance - membership.dues_review
            if waits or not partner.email or membership.currency_id.compare_amounts(pending, 0) <= 0:
                continue
            record = membership.with_context(lang=partner.lang)
            body = self.env["ir.qweb"].with_context(lang=partner.lang)._render(
                "fraternity_account.dues_reminder", {"url": f"{membership.get_base_url()}/my/invoices"}
            )
            sender = membership.body_id._get_officer_users("treasurer")[:1] or self.env.user
            # Without model or record: the headers of the email would name them.
            self.env["mail.mail"].sudo().create(
                {
                    "email_from": sender.email,
                    "subject": record.env._("You have a pending payment"),
                    "body_html": body,
                    "recipient_ids": [(4, partner.id)],
                    "auto_delete": True,
                }
            )
            membership.dues_reminded_on = today
            sent |= membership
        if sent:
            # Otherwise they wait for up to an hour.
            self.env.ref("mail.ir_cron_mail_scheduler_action").sudo()._trigger()
        return sent.with_env(self.env)

from odoo import _, api, fields, models
from odoo.exceptions import AccessError


class FraternityTreasuryReport(models.TransientModel):
    """Treasurer's report for a period, on screen and in PDF. Without names."""

    _name = "fraternity.treasury.report"
    _description = "Treasurer's Report"

    body_id = fields.Many2one(
        "fraternity.body",
        required=True,
        default=lambda self: self.env.company.sudo().fraternity_body_ids[:1].id,
        domain="[('company_id', 'in', allowed_company_ids)]",
    )
    date_from = fields.Date(string="From", required=True, default=lambda self: fields.Date.context_today(self).replace(month=1, day=1))
    date_to = fields.Date(string="To", required=True, default=fields.Date.context_today)
    content = fields.Html(compute="_compute_content", sanitize=False)

    _dates_check = models.Constraint("CHECK(date_to >= date_from)", "The end is before the start.")

    @api.depends("body_id", "date_from", "date_to")
    def _compute_content(self):
        for report in self:
            report.content = (
                self.env["ir.qweb"]._render("fraternity_account.treasury_report_content", {"data": report._get_data()})
                if report.body_id and report.date_from and report.date_to
                else False
            )

    def _compute_display_name(self):
        self.display_name = _("Treasurer's Report")

    def action_print(self):
        return self.env.ref("fraternity_account.action_report_treasury").report_action(self)

    # Figures ---------------------------------------------------------------

    @api.model
    def _get_reader_groups(self):
        """Hook: a module that adds a treasurer who only reads adds its group."""
        return ["fraternity.group_treasurer", "fraternity.group_presiding", "fraternity.group_supervisor"]

    def _check_scope(self):
        """What follows uses sudo, because who presides reads the totals and
        not the entries. So the body is checked first."""
        self.ensure_one()
        body = self.body_id
        body.check_access("read")
        if body.sudo().company_id not in self.env.companies:
            raise AccessError(_("The treasury belongs to another body."))
        if not self.env.su and not any(self.env.user.has_group(group) for group in self._get_reader_groups()):
            raise AccessError(_("This report is for the treasurer and for who presides."))
        return body.sudo()

    def _get_data(self):
        body = self._check_scope()
        treasury = self.env["fraternity.treasury"].sudo().search([("body_id", "=", body.id)], limit=1)
        return {
            "body": body,
            "currency": body.company_id.currency_id,
            "date_from": self.date_from,
            "date_to": self.date_to,
            "dues": self._get_dues(body),
            "members": self._get_members_account(body),
            "accounts": self._get_accounts(body.company_id, treasury),
            "charity": self._get_charity(treasury),
        }

    def _get_dues(self, body):
        """Months charged and given back in the period, by concept."""
        Charge = self.env["fraternity.dues.charge"].sudo()
        labels = dict(Charge._fields["payee"]._description_selection(self.env))
        scope = [("body_id", "=", body.id), ("move_id.state", "=", "posted")]
        inside = [("date", ">=", self.date_from), ("date", "<=", self.date_to)]
        issued = Charge._read_group(
            [*scope, ("move_id", "any", inside)], ["plan_id", "payee"], ["membership_id:count_distinct", "__count", "amount:sum"]
        )
        credited = {
            plan: amount
            for plan, amount in Charge._read_group(
                [*scope, ("credit_move_id", "any", [("state", "=", "posted"), *inside])], ["plan_id"], ["amount:sum"]
            )
        }
        rows = [
            {
                "name": plan.name,
                "payee": labels.get(payee),
                "members": members,
                "months": months,
                "issued": amount,
                "credited": credited.pop(plan, 0.0),
            }
            for plan, payee, members, months, amount in issued
        ]
        rows += [
            {"name": plan.name, "payee": labels.get(plan.payee), "members": 0, "months": 0, "issued": 0.0, "credited": amount}
            for plan, amount in credited.items()
        ]
        return rows

    def _get_members_account(self, body):
        """Pending at the start, issued, given back, collected and pending at the end."""
        Line, Partial = self.env["account.move.line"].sudo(), self.env["account.partial.reconcile"].sudo()
        scope = [
            ("move_id.fraternity_membership_id.body_id", "=", body.id),
            ("move_id.move_type", "in", ("out_invoice", "out_receipt")),
            ("parent_state", "=", "posted"),
            ("account_type", "=", "asset_receivable"),
        ]
        before = [("date", "<", self.date_from)]
        inside = [("date", ">=", self.date_from), ("date", "<=", self.date_to)]

        def invoiced(period):
            return Line._read_group([*scope, *period], [], ["balance:sum"])[0][0] or 0.0

        def matched(period, refund):
            domain = [("debit_move_id", "any", scope)]
            domain += [("max_date", operator, value) for _name, operator, value in period]
            if refund is not None:
                domain.append(("credit_move_id.move_type", "=" if refund else "!=", "out_refund"))
            return Partial._read_group(domain, [], ["amount:sum"])[0][0] or 0.0

        opening = invoiced(before) - matched(before, None)
        values = {
            "opening": opening,
            "issued": invoiced(inside),
            "credited": matched(inside, True),
            "collected": matched(inside, False),
        }
        values["pending"] = opening + values["issued"] - values["credited"] - values["collected"]
        memberships = self.env["fraternity.membership"].sudo().search([("body_id", "=", body.id)])
        values["in_debt"] = len(memberships.filtered(lambda m: m.dues_status == "debt"))
        values["review"] = sum(memberships.mapped("dues_review"))
        return values

    def _get_balance(self, accounts, domain):
        lines = self.env["account.move.line"].sudo()
        scope = [("account_id", "in", accounts.ids), ("parent_state", "=", "posted"), *domain]
        debit, credit = lines._read_group(scope, [], ["debit:sum", "credit:sum"])[0]
        return debit or 0.0, credit or 0.0

    def _get_movements(self, name, accounts, company):
        scope = [("company_id", "=", company.id)]
        debit, credit = self._get_balance(accounts, [*scope, ("date", "<", self.date_from)])
        inflow, outflow = self._get_balance(accounts, [*scope, ("date", ">=", self.date_from), ("date", "<=", self.date_to)])
        opening = debit - credit
        return {"name": name, "opening": opening, "in": inflow, "out": outflow, "closing": opening + inflow - outflow}

    def _get_accounts(self, company, treasury):
        """Bank and cash, and the payments that wait for the bank statement."""
        journals = (
            self.env["account.journal"].sudo().search([("company_id", "=", company.id), ("type", "in", ("bank", "cash"))])
        ) - self.env["fraternity.treasury"].sudo().search([("company_id", "=", company.id)]).charity_journal_id
        rows = [self._get_movements(journal.name, journal.default_account_id, company) for journal in journals]
        method_lines = journals.inbound_payment_method_line_ids | journals.outbound_payment_method_line_ids
        waiting = method_lines.payment_account_id - journals.default_account_id
        if waiting:
            row = self._get_movements(_("Payments not yet in the bank statement"), waiting, company)
            if any(row[key] for key in ("opening", "in", "out")):
                rows.append(row)
        return rows

    def _get_charity(self, treasury):
        if not treasury.charity_account_id:
            return False
        row = self._get_movements("", treasury.charity_account_id, treasury.company_id)
        # The fund is a liability: what is collected goes to the credit.
        return {"opening": -row["opening"], "in": row["out"], "out": row["in"], "closing": -row["closing"]}

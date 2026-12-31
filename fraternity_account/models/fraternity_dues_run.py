from collections import defaultdict

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools import format_date


class FraternityDuesRun(models.Model):
    """Issue of the dues of a body for some months, in one invoice per member.

    It charges the months that nobody has charged yet, so running it twice, or
    over months already issued, never charges twice.
    """

    _name = "fraternity.dues.run"
    _description = "Issue of Dues"
    _order = "date_from desc, id desc"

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
    date_from = fields.Date(string="First Month", required=True, default=lambda self: fields.Date.context_today(self).replace(day=1))
    date_to = fields.Date(
        string="Last Month",
        required=True,
        default=lambda self: fields.Date.context_today(self) + relativedelta(day=31),
        help="Several months give one invoice with all of them.",
    )
    plan_ids = fields.Many2many(
        "fraternity.dues.plan", string="Concepts", domain="[('body_id', '=', body_id)]", help="Empty: every concept of the body."
    )
    invoice_date = fields.Date(required=True, default=fields.Date.context_today)
    date_due = fields.Date(
        string="Due On", compute="_compute_date_due", store=True, precompute=True, readonly=False, required=True
    )
    payment_term_id = fields.Many2one(
        "account.payment.term", string="In Instalments", check_company=True, help="If set, it decides the due dates."
    )
    state = fields.Selection([("draft", "Draft"), ("done", "Issued"), ("cancelled", "Cancelled")], default="draft", readonly=True, copy=False)
    charge_ids = fields.One2many("fraternity.dues.charge", "run_id", string="Charges", readonly=True, copy=False)
    member_count = fields.Integer(string="Members", compute="_compute_totals")
    amount_total = fields.Monetary(string="Total", compute="_compute_totals")
    invoice_count = fields.Integer(string="Invoices", compute="_compute_totals")

    _dates_check = models.Constraint("CHECK(date_to >= date_from)", "The last month is before the first one.")

    @api.depends("body_id.display_name", "date_from", "date_to")
    def _compute_display_name(self):
        for run in self:
            months = [format_date(self.env, day, date_format="MMM y") for day in (run.date_from, run.date_to) if day]
            run.display_name = " – ".join(dict.fromkeys(months))

    @api.depends("invoice_date", "body_id")
    def _compute_date_due(self):
        for run in self:
            days = run._get_treasury().due_days if run.body_id else 0
            run.date_due = (run.invoice_date or fields.Date.context_today(run)) + relativedelta(days=days)

    @api.depends("charge_ids.amount", "charge_ids.state")
    def _compute_totals(self):
        for run in self:
            charges = run.charge_ids.filtered(lambda c: c.state != "cancelled")
            run.member_count = len(charges.membership_id)
            run.amount_total = sum(charges.mapped("amount"))
            run.invoice_count = len(run.charge_ids.move_id)

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su and any(vals.get("state", "draft") != "draft" for vals in vals_list):
            raise AccessError(_("The dues are issued with their button."))
        return super().create(self._with_protected_defaults(vals_list, {"state"}))

    def write(self, vals):
        if not self.env.su:
            self.check_access("write")
            if "state" in vals:
                raise AccessError(_("The dues are issued with their button."))
            if vals and self.filtered(lambda run: run.state != "draft"):
                raise UserError(_("Dues already issued are not edited."))
        result = super().write(vals)
        if {"body_id", "date_from", "date_to", "plan_ids"} & vals.keys():
            # The proposal was for other months: it would be issued under this name.
            self.sudo().charge_ids.filtered(lambda charge: charge.state == "draft").unlink()
        return result

    @api.ondelete(at_uninstall=False)
    def _unlink_except_done(self):
        if self.filtered(lambda run: run.state != "draft"):
            raise UserError(_("Dues already issued are not deleted: undo them."))

    def _get_treasury(self):
        self.ensure_one()
        return self.env["fraternity.treasury"].search([("body_id", "=", self.body_id.id)], limit=1)

    def _check_draft(self):
        self.check_access("write")
        if self.filtered(lambda run: run.state != "draft"):
            raise UserError(_("These dues are already issued."))

    def _get_months(self):
        month = self.date_from.replace(day=1)
        while month <= self.date_to:
            yield month
            month += relativedelta(months=1)

    # Steps -----------------------------------------------------------------

    def action_prepare(self):
        """Propose the charges, so that the treasurer reads them before issuing."""
        self._check_draft()
        for run in self:
            if not run._get_treasury():
                raise UserError(_("Set up first the treasury of the body."))
            # sudo: the charges have no direct permissions, and the body was
            # checked above with those of the user.
            run.sudo().charge_ids.unlink()
            self.env["fraternity.dues.charge"].sudo().create(run._prepare_charges())
        return True

    def _get_charged(self):
        """(membership, concept, month) already issued. The proposals of other
        issues do not count: one that was left aside would hide its months."""
        self.ensure_one()
        return {
            (membership.id, plan.id, month)
            for membership, plan, month in self.env["fraternity.dues.charge"]
            .sudo()
            ._read_group([("body_id", "=", self.body_id.id), ("state", "=", "issued")], ["membership_id", "plan_id", "month:day"])
        }

    def _prepare_charges(self):
        self.ensure_one()
        plans = self.plan_ids or self.env["fraternity.dues.plan"].search([("body_id", "=", self.body_id.id)])
        plans = plans.filtered("amount")
        memberships = self.env["fraternity.membership"].with_context(active_test=False).search(
            [("body_id", "=", self.body_id.id), ("state", "!=", "pending")]
        )
        charged = self._get_charged()
        return [
            {
                "run_id": self.id,
                "membership_id": membership.id,
                "plan_id": plan.id,
                "month": month,
                "amount": amount,
            }
            for month in self._get_months()
            for plan in plans
            if (amount := plan._get_month_amount(month))
            for membership in memberships
            if (membership.id, plan.id, month) not in charged and plan._applies_to(membership, month)
        ]

    def action_issue(self):
        """One posted invoice per member, with one line per concept."""
        self._check_draft()
        for run in self:
            if not run.charge_ids:
                run.action_prepare()
            # Since the proposal somebody may have left, or been charged in another issue.
            charged = run._get_charged()
            stale = run.charge_ids.filtered(
                lambda c: (c.membership_id.id, c.plan_id.id, c.month) in charged or not c.plan_id._applies_to(c.membership_id, c.month)
            )
            stale.sudo().unlink()
            if not run.charge_ids:
                raise UserError(_("There is nothing to issue: those months are already charged, or nobody has to pay them."))
            run._create_invoices()
            run.sudo().state = "done"
        return True

    def _create_invoices(self):
        self.ensure_one()
        treasury = self._get_treasury()
        by_member = self.charge_ids.sorted("month").grouped("membership_id")
        groups, vals_list = [], []
        for membership, charges in by_member.items():
            by_plan = list(charges.grouped("plan_id").items())
            groups.append([plan_charges for _plan, plan_charges in by_plan])
            vals_list.append(self._prepare_invoice_values(treasury, membership, by_plan))
        # No sudo: the treasurer invoices with the permissions of the role.
        moves = self.env["account.move"].with_company(self.company_id).with_context(tracking_disable=True).create(vals_list)
        for move, plan_charges in zip(moves, groups, strict=True):
            for line, charges in zip(move.invoice_line_ids.sorted("sequence"), plan_charges, strict=True):
                charges.sudo().invoice_line_id = line
        moves.action_post()
        return moves

    def _prepare_invoice_values(self, treasury, membership, by_plan):
        return {
            "move_type": "out_invoice",
            "company_id": self.company_id.id,
            "journal_id": treasury.dues_journal_id.id,
            "partner_id": membership.member_id.partner_id.id,
            "fraternity_membership_id": membership.id,
            "fiscal_position_id": False,
            "invoice_date": self.invoice_date,
            "invoice_payment_term_id": self.payment_term_id.id,
            **({} if self.payment_term_id else {"invoice_date_due": max(self.date_due, self.invoice_date)}),
            "invoice_line_ids": [
                (0, 0, self._prepare_line_values(plan, charges, index)) for index, (plan, charges) in enumerate(by_plan)
            ],
        }

    def _prepare_line_values(self, plan, charges, index):
        values = {
            "sequence": index,
            "name": self._get_line_name(plan, charges),
            "product_id": plan.product_id.id,
            "quantity": 1,
            "price_unit": sum(charges.mapped("amount")),
            # The chart may add a tax to every sale; dues carry none by default.
            "tax_ids": [(6, 0, [])],
        }
        if plan.account_id:
            values["account_id"] = plan.account_id.id
        return values

    @api.model
    def _get_line_name(self, plan, charges):
        """Concept and months, never the member, the body or the order."""
        months = sorted(charges.mapped("month"))
        groups = defaultdict(list)
        for index, month in enumerate(months):
            groups[month.year * 12 + month.month - index].append(month)
        spans = []
        for span in groups.values():
            names = [format_date(self.env, month, date_format="MMMM y") for month in (span[0], span[-1])]
            spans.append(" – ".join(dict.fromkeys(names)))
        return f"{plan.name}: {', '.join(spans)}"

    def action_undo(self):
        """Cancel the invoices of an issue made by mistake, if nobody has paid."""
        self.check_access("write")
        for run in self:
            if run.state != "done":
                raise UserError(_("Only issued dues can be undone."))
            moves = run.charge_ids.move_id.filtered(lambda m: m.state != "cancel")
            if run.charge_ids.credit_move_id or moves.filtered(lambda m: m.payment_state != "not_paid"):
                raise UserError(_("Some of these invoices already have a payment or a credit note: correct them one by one."))
            moves.button_draft()
            moves.button_cancel()
            run.sudo().state = "cancelled"
        return True

    def action_open_invoices(self):
        self.ensure_one()
        action = self.env["ir.actions.act_window"]._for_xml_id("account.action_move_out_invoice")
        action["domain"] = [("id", "in", self.charge_ids.move_id.ids)]
        action["context"] = {"create": False}
        return action

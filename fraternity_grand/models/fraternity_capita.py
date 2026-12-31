from collections import defaultdict

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.fields import Domain
from odoo.orm.models import NO_ACCESS
from odoo.tools.misc import format_date

# A movement recorded late corrects the months of the last year.
MONTHS_BACK = 12
KINDS = ("principal", "secondary", "honorary", "direct")


class FraternityCapitaRate(models.Model):
    """What a superior body charges each month for one category of members.

    A member counts in the first category that fits him. An exemption is a
    category that costs nothing, so it is also counted.
    """

    _name = "fraternity.capita.rate"
    _description = "Capitation Rate"
    _order = "body_id, sequence, id"

    name = fields.Char(string="Category", required=True, translate=True, help="It appears in the invoice to the body, with a number and never with names.")
    sequence = fields.Integer(default=10, help="A member counts in the first category that fits.")
    active = fields.Boolean(default=True)
    body_id = fields.Many2one(
        "fraternity.body",
        string="Charged By",
        required=True,
        ondelete="cascade",
        index=True,
        default=lambda self: self.env["fraternity.capita.run"]._default_body(),
        domain="[('company_id', 'in', allowed_company_ids), ('level', '!=', 'local')]",
    )
    company_id = fields.Many2one(related="body_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    amount = fields.Monetary(string="Amount per Month", required=True, help="Zero: exempt.")
    date_from = fields.Date(string="From", required=True, default=lambda self: fields.Date.context_today(self).replace(day=1))
    date_to = fields.Date(string="Until", help="For a new amount, end this one and create another.")
    for_principal = fields.Boolean(string="Principal Members", default=True)
    for_secondary = fields.Boolean(string="Secondary Members")
    for_honorary = fields.Boolean(string="Honorary Members")
    for_direct = fields.Boolean(string="Direct Members", default=True)
    min_years = fields.Integer(string="Years in the Order", help="Only whoever has been a member for this long. 0: anybody.")
    min_age = fields.Integer(string="Age", help="Only from this age. 0: anybody.")

    _amount_check = models.Constraint("CHECK(amount >= 0 AND min_years >= 0 AND min_age >= 0)", "The amounts and the years cannot be negative.")
    _date_check = models.Constraint("CHECK(date_to IS NULL OR date_to >= date_from)", "The last day is before the first one.")

    @api.constrains("body_id")
    def _check_body(self):
        for rate in self:
            if rate.body_id.level == "local":
                raise ValidationError(_("Only a superior or an intermediate body charges capitation."))

    def _is_used(self):
        return bool(self.env["fraternity.capita.line"].sudo().search_count([("rate_id", "in", self.ids), ("run_id.state", "=", "done")], limit=1))

    def write(self, vals):
        frozen = {"amount", "body_id", "date_from", "min_years", "min_age", *(f"for_{kind}" for kind in KINDS)}
        if frozen & vals.keys() and self._is_used():
            raise UserError(_("This rate has already been charged: end it and create another one from the new date."))
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_used(self):
        if self._is_used():
            raise UserError(_("This rate has already been charged: write its last day instead."))

    def _in_force_on(self, day):
        return self.filtered(lambda r: r.date_from <= day and (not r.date_to or r.date_to >= day))

    def _fits(self, membership, day):
        """Whether this category is the one of a member on the first of a month."""
        self.ensure_one()
        if not self[f"for_{membership._kind_on(day)}"]:
            return False
        if self.min_years:
            since = membership._get_order_start(day)
            if not since or since + relativedelta(years=self.min_years) > day:
                return False
        if self.min_age:
            birth_date = membership.member_id.birth_date
            if not birth_date or birth_date + relativedelta(years=self.min_age) > day:
                return False
        return True


class FraternityMembership(models.Model):
    _inherit = "fraternity.membership"

    kind_history = fields.Json(
        groups=NO_ACCESS, copy=False, help="Kinds that it has had, each with the day on which it stopped being so: the months already charged do not change."
    )

    def write(self, vals):
        if vals.get("kind"):
            today = fields.Date.context_today(self)
            # sudo: nobody has access to the history, and it only follows the kind.
            for membership in self.sudo().filtered(lambda m: m.kind != vals["kind"] and m.create_date.date() < today):
                history = membership.kind_history or []
                if not history or history[-1][0] < fields.Date.to_string(today):
                    membership.kind_history = [*history, [fields.Date.to_string(today), membership.kind]]
        return super().write(vals)

    def _kind_on(self, day):
        """The kind that it had on a day. The one of its first day may be a mistake: it does not count."""
        self.ensure_one()
        day = fields.Date.to_string(day)
        return next((kind for until, kind in self.sudo().kind_history or [] if day < until), self.kind)

    def _get_order_start(self, day):
        """First day in the order that the register knows, in any body."""
        self.ensure_one()
        member = self.sudo().with_context(active_test=False).member_id
        memberships = member.membership_ids.filtered(lambda m: m.order_id == self.order_id)
        days = [start for start in (membership._fold(day)["start"] for membership in memberships) if start]
        days += member.award_ids.filtered(lambda a: a.state == "done" and a.order_id == self.order_id).mapped("date")
        return min(days, default=False)


class FraternityCapitaRun(models.Model):
    """The capitation of a month: one invoice for each body, with numbers only.

    It counts the members that are active on the first of the month, and not
    those of the annual return. It also counts the months already charged
    again, so what a lodge recorded late is corrected in the next invoice.
    """

    _name = "fraternity.capita.run"
    _description = "Capitation of a Month"
    _inherit = ["mail.thread"]
    _order = "month desc, id desc"

    body_id = fields.Many2one(
        "fraternity.body",
        string="Charged By",
        required=True,
        ondelete="restrict",
        index=True,
        default=lambda self: self._default_body(),
        domain="[('company_id', 'in', allowed_company_ids), ('level', '!=', 'local')]",
    )
    company_id = fields.Many2one(related="body_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    month = fields.Date(required=True, default=lambda self: fields.Date.context_today(self).replace(day=1), help="Any day of the month.")
    state = fields.Selection(
        [("draft", "Draft"), ("done", "Issued"), ("cancelled", "Undone")], required=True, default="draft", readonly=True, copy=False, index=True, tracking=True
    )
    issued_on = fields.Datetime(readonly=True, copy=False)
    has_corrections = fields.Boolean(readonly=True, copy=False, help="It has looked at the months before it.")
    statement_ids = fields.One2many("fraternity.capita.statement", "run_id", string="Bodies", readonly=True)
    member_count = fields.Integer(string="Members", compute="_compute_totals")
    amount_total = fields.Monetary(string="Total", compute="_compute_totals")
    invoice_count = fields.Integer(string="Invoices", compute="_compute_totals")

    _month_uniq = models.UniqueIndex("(body_id, month) WHERE state != 'cancelled'", "The capitation of this month already exists.")

    @api.model
    def _default_body(self):
        return self.env["fraternity.body"].search(
            [("company_id", "=", self.env.company.id), ("level", "!=", "local")], order="parent_path", limit=1
        )

    @api.depends("month", "body_id")
    def _compute_display_name(self):
        for run in self:
            run.display_name = format_date(self.env, run.month, date_format="MMMM y") if run.month else False

    @api.depends("statement_ids.amount", "statement_ids.member_count", "statement_ids.move_id")
    def _compute_totals(self):
        for run in self:
            run.member_count = sum(run.statement_ids.mapped("member_count"))
            run.amount_total = sum(run.statement_ids.mapped("amount"))
            run.invoice_count = len(run.statement_ids.move_id)

    _protected_fields = {"state", "statement_ids", "issued_on", "has_corrections"}

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su and any(self._protected_fields & vals.keys() for vals in vals_list):
            raise AccessError(_("The capitation is issued with its button."))
        for vals in vals_list:
            if vals.get("month"):
                vals["month"] = fields.Date.to_date(vals["month"]).replace(day=1)
        return super().create(self._with_protected_defaults(vals_list, self._protected_fields - {"statement_ids"}))

    def write(self, vals):
        if not self.env.su:
            if self._protected_fields & vals.keys():
                raise AccessError(_("The capitation is issued with its button."))
            if {"body_id", "month"} & vals.keys():
                raise UserError(_("Delete this one and prepare the month that you need."))
        return super().write(vals)

    @api.constrains("body_id")
    def _check_body(self):
        for run in self:
            if run.body_id.level == "local":
                raise ValidationError(_("Only a superior or an intermediate body charges capitation."))

    @api.ondelete(at_uninstall=False)
    def _unlink_except_done(self):
        if self.filtered(lambda run: run.state != "draft"):
            raise UserError(_("An issued capitation is not deleted: undo it."))

    # Counting ----------------------------------------------------------------

    def _check_treasurer(self, state="draft"):
        """The count reads every lodge with sudo, so this is the only door."""
        self.check_access("write")
        if not self.env.su:
            if not self.env.user.has_group("fraternity.group_treasurer"):
                raise AccessError(_("Only the treasurer of the body charges its capitation."))
            if self.company_id - self.env.companies:
                raise AccessError(_("This capitation belongs to another body."))
        if self.filtered(lambda run: run.state != state):
            raise UserError(_("This step is not possible with the present status of the capitation."))

    def _get_bodies(self):
        """Bodies that pay: those below with a company of their own."""
        self.ensure_one()
        bodies = self.env["fraternity.body"].sudo().search(
            [("id", "child_of", self.body_id.id), ("level", "=", "local"), ("state", "!=", "closed")], order="number, id"
        )
        return bodies.filtered(lambda body: body.company_id != self.company_id)

    @api.model
    def _count(self, body, rates, day):
        """Rate -> active members of ``body`` on ``day``, the first of a month."""
        result = defaultdict(int)
        rates = rates._in_force_on(day)
        memberships = self.env["fraternity.membership"].sudo().with_context(active_test=False).search(
            [("body_id", "=", body.id), ("state", "!=", "pending")]
        )
        for membership in memberships:
            if not membership._bears_dues_on(day):
                continue
            rate = next((rate for rate in rates if rate._fits(membership, day)), None)
            if rate:
                result[rate] += 1
        return result

    def action_prepare(self):
        """Count, and show the numbers before any invoice."""
        self._check_treasurer()
        for run in self:
            rates = self.env["fraternity.capita.rate"].with_context(active_test=False).search([("body_id", "=", run.body_id.id)])
            if not rates._in_force_on(run.month):
                raise UserError(_("Write first the rates of the capitation."))
            later = self.search_count([("body_id", "=", run.body_id.id), ("state", "=", "done"), ("month", ">", run.month)], limit=1)
            # sudo: the statements have no direct permissions; checked above.
            run.sudo().statement_ids.line_ids.unlink()
            run.sudo().statement_ids.unlink()
            run.sudo().has_corrections = not later
            bodies = run._get_bodies()
            changed = bodies.browse() if later else run._get_changed_bodies(bodies)
            for body in bodies:
                run._prepare_statement(body, rates, with_corrections=body in changed)
        return True

    def _get_changed_bodies(self, bodies):
        """Those where something was written since the last time it was charged.

        A rate written since then may change them all, for example one that is
        ended after its last month.
        Only a movement, a degree or a date recorded later changes a month that
        was already counted. Counting a year of every member again, for all the
        lodges, would take minutes.
        """
        self.ensure_one()
        last = self.sudo().search(
            [("body_id", "=", self.body_id.id), ("state", "=", "done"), ("has_corrections", "=", True)], order="issued_on desc", limit=1
        )
        if not last.issued_on:
            return bodies
        # One day more, for what was being written while it was issued.
        since = last.issued_on - relativedelta(days=1)
        rates = self.env["fraternity.capita.rate"].sudo().with_context(active_test=False)
        if rates.search_count([("body_id", "=", self.body_id.id), ("write_date", ">=", since), ("date_from", "<", self.month)], limit=1):
            return bodies
        members = self.env["fraternity.member"].sudo().with_context(active_test=False).search(
            [
                ("membership_ids.body_id", "in", bodies.ids),
                "|", "|", "|",
                ("write_date", ">=", since),
                ("membership_ids.write_date", ">=", since),
                ("membership_ids.movement_ids.write_date", ">=", since),
                ("award_ids.write_date", ">=", since),
            ]
        )
        return members.membership_ids.body_id & bodies

    def _prepare_statement(self, body, rates, with_corrections=True):
        """The members of the month, and what changed in the months before."""
        self.ensure_one()
        lines = [
            {"month": self.month, "rate_id": rate.id, "count": count, "previous": 0}
            for rate, count in self._count(body, rates, self.month).items()
        ]
        if with_corrections:
            for month in self._get_charged_months(body):
                now, before = self._count(body, rates, month), self._get_charged_counts(body, month)
                for rate in rates.browse({*(rate.id for rate in now), *(rate.id for rate in before)}):
                    if now.get(rate, 0) != before.get(rate, 0):
                        lines.append({"month": month, "rate_id": rate.id, "count": now.get(rate, 0), "previous": before.get(rate, 0)})
        self.env["fraternity.capita.statement"].sudo().create(
            {"run_id": self.id, "body_id": body.id, "line_ids": [(0, 0, line) for line in lines]}
        )

    def _get_charged_months(self, body):
        """Earlier months in which this body was already counted."""
        statements = self.env["fraternity.capita.statement"].sudo().search(
            [
                ("body_id", "=", body.id),
                ("run_id.body_id", "=", self.body_id.id),
                ("run_id.state", "=", "done"),
                ("month", "<", self.month),
                ("month", ">=", self.month - relativedelta(months=MONTHS_BACK)),
            ]
        )
        return sorted(set(statements.mapped("month")))

    def _get_charged_counts(self, body, month):
        """Rate -> members charged for that month until now, corrections included."""
        lines = self.env["fraternity.capita.line"].sudo().search(
            [
                ("statement_id.body_id", "=", body.id),
                ("run_id.body_id", "=", self.body_id.id),
                ("run_id.state", "=", "done"),
                ("month", "=", month),
            ]
        )
        counts = defaultdict(int)
        for line in lines:
            counts[line.rate_id] += line.quantity
        return counts

    # Invoices ----------------------------------------------------------------

    def action_issue(self):
        """One posted invoice for each company: two bodies may share a treasury."""
        self._check_treasurer()
        for run in self:
            # Somebody may have recorded a movement since the proposal.
            run.action_prepare()
            treasury = run.body_id.sudo().treasury_ids[:1]
            if not treasury:
                raise UserError(_("Set up first the treasury of the body."))
            for company, statements in run.statement_ids.sudo().grouped("body_company_id").items():
                run._create_invoice(treasury, company, statements)
            run.sudo().write({"state": "done", "issued_on": self.env.cr.now()})
        return True

    def _create_invoice(self, treasury, company, statements):
        lines = statements.line_ids
        total = sum(line.amount for line in lines)
        if not lines.filtered("amount"):
            return self.env["account.move"]
        sign = -1 if total < 0 else 1
        product = self.body_id.sudo().capita_product_id or treasury.product_id
        # With the rights of the treasurer, who sees the contact of each lodge.
        move = (
            self.env["account.move"]
            .with_company(self.company_id)
            .with_context(tracking_disable=True)
            .create(
                {
                    "move_type": "out_refund" if sign < 0 else "out_invoice",
                    "company_id": self.company_id.id,
                    "journal_id": treasury.dues_journal_id.id,
                    "partner_id": company.partner_id.id,
                    "fiscal_position_id": False,
                    "invoice_date": max(self.month, fields.Date.context_today(self)),
                    "invoice_payment_term_id": False,
                    "invoice_date_due": max(self.month, fields.Date.context_today(self)) + relativedelta(days=treasury.due_days),
                    "invoice_line_ids": [
                        (
                            0,
                            0,
                            {
                                "sequence": index,
                                "name": line._get_invoice_text(),
                                "product_id": product.id,
                                "quantity": sign * line.quantity,
                                "price_unit": line.price,
                                "tax_ids": [(6, 0, [])],
                            },
                        )
                        for index, line in enumerate(lines)
                    ],
                }
            )
        )
        statements.move_id = move
        move.action_post()
        return move

    def action_undo(self):
        """Cancel the invoices of a month issued by mistake, if nobody has paid."""
        self._check_treasurer("done")
        for run in self:
            if self.search_count([("body_id", "=", run.body_id.id), ("state", "=", "done"), ("month", ">", run.month)], limit=1):
                raise UserError(_("Undo first the later months: they correct this one."))
            moves = run.statement_ids.move_id.filtered(lambda move: move.state != "cancel")
            if moves.filtered(lambda move: move.payment_state not in ("not_paid", False)):
                raise UserError(_("Some of these invoices already have a payment: correct them one by one."))
            moves.button_draft()
            moves.button_cancel()
            run.sudo().state = "cancelled"
        self.flush_model(["state"])  # the same month may be prepared again at once
        return True

    def action_open_invoices(self):
        self.ensure_one()
        action = self.env["ir.actions.act_window"]._for_xml_id("account.action_move_out_invoice")
        action.update(domain=[("id", "in", self.statement_ids.move_id.ids)], context={"create": False})
        return action

    @api.model
    def _cron_monthly(self):
        """Prepare or issue the month in the bodies that asked for it."""
        today = fields.Date.context_today(self)
        bodies = self.env["fraternity.body"].sudo().search([("capita_auto", "!=", "no"), ("state", "=", "active"), ("level", "!=", "local")])
        treasuries = bodies.treasury_ids
        for treasury in treasuries:
            month = today.replace(day=1)
            if self.sudo().search_count([("body_id", "=", treasury.body_id.id), ("month", "=", month), ("state", "!=", "cancelled")], limit=1):
                treasuries -= treasury
        treasuries._run_by_body(treasuries, "_charge_capita", _("The capitation could not be prepared"))


class FraternityTreasury(models.Model):
    _inherit = "fraternity.treasury"

    def _charge_capita(self):
        self.ensure_one()
        run = self.env["fraternity.capita.run"].create({"body_id": self.body_id.id})
        if self.body_id.capita_auto == "issue":
            run.action_issue()
        else:
            run.action_prepare()
            self.body_id._warn_role("treasurer", _("The capitation of the month is ready to review"))


class FraternityCapitaStatement(models.Model):
    """What one body is charged in a month. The body reads its own."""

    _name = "fraternity.capita.statement"
    _description = "Capitation of a Body"
    _order = "month desc, body_id"

    run_id = fields.Many2one("fraternity.capita.run", required=True, readonly=True, ondelete="cascade", index=True)
    issuer_id = fields.Many2one(related="run_id.body_id", string="Charged By", store=True)
    company_id = fields.Many2one(related="run_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    month = fields.Date(related="run_id.month", store=True, index=True)
    state = fields.Selection(related="run_id.state", store=True)
    body_id = fields.Many2one("fraternity.body", required=True, readonly=True, ondelete="restrict", index=True)
    body_company_id = fields.Many2one(related="body_id.company_id", string="Company of the Body", store=True, index=True)
    line_ids = fields.One2many("fraternity.capita.line", "statement_id", readonly=True)
    move_id = fields.Many2one("account.move", string="Invoice", readonly=True, ondelete="set null", index="btree_not_null")
    member_count = fields.Integer(string="Members", compute="_compute_totals", store=True)
    amount = fields.Monetary(compute="_compute_totals", store=True)
    corrections = fields.Monetary(string="Of Which Corrections", compute="_compute_totals", store=True)
    collected = fields.Monetary(
        string="Charged to the Members", compute="_compute_collected", compute_sudo=True, help="What the body has charged its members for this month on behalf of the issuer."
    )
    difference = fields.Monetary(compute="_compute_collected", compute_sudo=True, help="Charged to the members less the capitation of the month.")

    _body_uniq = models.Constraint("UNIQUE(run_id, body_id)", "The body is already in this capitation.")

    @api.depends("body_id", "month")
    def _compute_display_name(self):
        for statement in self:
            statement.display_name = f"{statement.body_id.sudo().display_name} · {format_date(self.env, statement.month, date_format='MMMM y')}"

    @api.depends("line_ids.amount", "line_ids.count", "line_ids.month")
    def _compute_totals(self):
        for statement in self:
            own = statement.line_ids.filtered(lambda line: line.month == statement.month)
            statement.member_count = sum(own.mapped("count"))
            statement.amount = sum(statement.line_ids.mapped("amount"))
            statement.corrections = sum((statement.line_ids - own).mapped("amount"))

    def _compute_collected(self):
        """sudo: only the total of the charges of a body that the rules let see."""
        for statement in self:
            charges = self.env["fraternity.dues.charge"].search(
                [
                    ("body_id", "=", statement.body_id.id),
                    ("month", "=", statement.month),
                    ("state", "=", "issued"),
                    ("plan_id.payee", "=", statement.issuer_id.level),
                ]
            )
            statement.collected = sum(charges.mapped("amount"))
            statement.difference = statement.collected - (statement.amount - statement.corrections)


class FraternityCapitaLine(models.Model):
    """Members of one category in one month. Never who they are."""

    _name = "fraternity.capita.line"
    _description = "Capitation by Category"
    _order = "statement_id, month desc, id"

    statement_id = fields.Many2one("fraternity.capita.statement", required=True, readonly=True, ondelete="cascade", index=True)
    run_id = fields.Many2one(related="statement_id.run_id", store=True, index=True)
    company_id = fields.Many2one(related="statement_id.company_id", store=True, index=True)
    body_company_id = fields.Many2one(related="statement_id.body_company_id", string="Company of the Body", store=True, index=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    month = fields.Date(required=True, readonly=True)
    rate_id = fields.Many2one("fraternity.capita.rate", string="Category", required=True, readonly=True, ondelete="restrict", index=True)
    category = fields.Char(related="rate_id.name", string="Category Name")
    price = fields.Monetary(related="rate_id.amount", string="Per Member")
    count = fields.Integer(string="Members Now", readonly=True)
    previous = fields.Integer(string="Already Charged", readonly=True)
    quantity = fields.Integer(string="To Charge", compute="_compute_amount", store=True)
    amount = fields.Monetary(compute="_compute_amount", store=True)

    @api.depends("count", "previous", "rate_id.amount", "rate_id.currency_id")
    def _compute_amount(self):
        for line in self:
            line.quantity = line.count - line.previous
            amount = line.quantity * line.rate_id.amount
            currency = line.rate_id.currency_id
            line.amount = currency.round(amount) if currency else amount

    def _get_invoice_text(self):
        """Category and month. It reaches the lodge, and maybe its bank."""
        self.ensure_one()
        month = format_date(self.env, self.month, date_format="MMMM y")
        if self.month == self.statement_id.month:
            return f"{self.rate_id.name}: {month}"
        return _("%(category)s: correction of %(month)s", category=self.rate_id.name, month=month)


class FraternityBody(models.Model):
    _inherit = "fraternity.body"

    capita_auto = fields.Selection(
        [("no", "By hand"), ("prepare", "Prepare it for review"), ("issue", "Issue it")],
        string="Monthly Capitation",
        default="no",
        required=True,
        help="On the first days of each month.",
    )
    capita_product_id = fields.Many2one(
        "product.product", string="Product of the Capitation", ondelete="restrict", help="Empty: that of the dues. It decides the account of the income."
    )
    capita_debt = fields.Monetary(string="Capitation Owed", compute="_compute_capita_debt", currency_field="capita_currency_id")
    capita_overdue_since = fields.Date(string="Owed Since", compute="_compute_capita_debt")
    capita_up_to_date = fields.Boolean(string="Up to Date With the Capitation", compute="_compute_capita_debt")
    capita_currency_id = fields.Many2one("res.currency", compute="_compute_capita_debt")

    def _get_capita_debt(self):
        """What the company of this body owes to those above it.

        :return: amount past due, and the date since when it is owed
        """
        self.ensure_one()
        body = self.sudo()
        lines = self.env["account.move.line"].sudo().search(
            Domain(
                [
                    ("company_id", "in", (body.superior_company_ids - body.company_id).ids),
                    ("partner_id", "=", body.company_id.partner_id.id),
                    ("account_type", "=", "asset_receivable"),
                    ("parent_state", "=", "posted"),
                    ("reconciled", "=", False),
                ]
            )
        )
        today = fields.Date.context_today(self)
        overdue = lines.filtered(lambda line: line.date_maturity and line.date_maturity < today and line.amount_residual > 0)
        balance = sum(lines.filtered(lambda line: line in overdue or line.amount_residual < 0).mapped("amount_residual"))
        if body.company_id.currency_id.compare_amounts(balance, 0) <= 0:
            return 0.0, False
        # What it has paid without saying for which month covers the oldest.
        credit = -sum(lines.filtered(lambda line: line.amount_residual < 0).mapped("amount_residual"))
        for line in overdue.sorted(lambda line: (line.date_maturity, line.id)):
            credit -= line.amount_residual
            if body.company_id.currency_id.compare_amounts(credit, 0) < 0:
                return balance, line.date_maturity
        return balance, False

    def _compute_capita_debt(self):
        """For the body itself, and for those above it that it owes."""
        for body in self:
            owner = body.sudo()
            allowed = self.env.su or (owner.company_id | owner.superior_company_ids) & self.env.companies
            debt, since = body._get_capita_debt() if allowed and body.id else (0.0, False)
            body.capita_debt, body.capita_overdue_since = debt, since
            body.capita_up_to_date = not debt
            body.capita_currency_id = owner.company_id.currency_id

    def _is_stopped_by_debt(self):
        """The rule of the jurisdiction: (policy, message) if it applies today."""
        self.ensure_one()
        root = self._get_root()
        if root == self.sudo() or root.debt_policy == "none":
            return False, False
        _debt, since = self._get_capita_debt()
        limit = fields.Date.context_today(self) - relativedelta(months=root.debt_months)
        if not since or since >= limit:
            return False, False
        return root.debt_policy, _("The body owes capitation since %(date)s, and the limit is %(months)s months.", date=format_date(self.env, since), months=root.debt_months)

    def _get_review_notes(self):
        notes = super()._get_review_notes()
        _policy, message = self._is_stopped_by_debt()
        return notes + ([message] if message else [])

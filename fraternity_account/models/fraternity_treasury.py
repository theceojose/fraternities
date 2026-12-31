import logging

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

_logger = logging.getLogger(__name__)

# Months of each way of issuing, and of each period of a plan.
MONTHS = {"monthly": 1, "quarterly": 3, "yearly": 12}


class FraternityTreasury(models.Model):
    """Settings and accounts of the treasury of a body. One per body."""

    _name = "fraternity.treasury"
    _description = "Treasury"
    _order = "body_id"
    _rec_name = "body_id"

    body_id = fields.Many2one("fraternity.body", required=True, ondelete="cascade", index=True, readonly=True)
    company_id = fields.Many2one(related="body_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    dues_journal_id = fields.Many2one(
        "account.journal",
        string="Dues Journal",
        required=True,
        ondelete="restrict",
        check_company=True,
        domain="[('type', '=', 'sale'), ('company_id', '=', company_id)]",
    )
    product_id = fields.Many2one("product.product", string="Dues Product", ondelete="restrict", check_company=True)
    charity_journal_id = fields.Many2one(
        "account.journal", string="Charity Fund Journal", readonly=True, ondelete="restrict", check_company=True
    )
    charity_account_id = fields.Many2one(
        "account.account", string="Charity Fund Account", readonly=True, ondelete="restrict", check_company=True
    )
    opening_account_id = fields.Many2one(
        "account.account",
        string="Opening Balances Account",
        readonly=True,
        ondelete="restrict",
        check_company=True,
        help="Counterpart of the debt that the members bring from before.",
    )
    due_days = fields.Integer(string="Days to Pay", default=30, help="From the date of the invoice, when it has no payment terms.")
    issue_auto = fields.Selection(
        [("no", "By hand"), ("monthly", "Every month"), ("quarterly", "Every quarter"), ("yearly", "Every year")],
        string="Issue Dues",
        required=True,
        default="no",
        help="Every quarter or every year: one invoice with all its months.",
    )
    reminder_days = fields.Integer(
        string="Days Between Reminders", default=30, help="A member gets one reminder at most in this time."
    )
    reminder_auto = fields.Boolean(string="Send Reminders Automatically")
    removal_months = fields.Integer(
        string="Unpaid Months Before a Removal",
        default=3,
        help="With this many, the secretary gets a task to consider the removal. Nobody is removed automatically. 0: never.",
    )
    plan_ids = fields.One2many("fraternity.dues.plan", "treasury_id", string="Dues")
    charity_balance = fields.Monetary(string="Charity Fund", compute="_compute_charity_balance", compute_sudo=True)

    _body_uniq = models.Constraint("UNIQUE(body_id)", "The body already has its treasury.")
    _numbers_check = models.Constraint(
        "CHECK(due_days >= 0 AND reminder_days >= 1 AND removal_months >= 0)", "The days and months must be positive."
    )

    def _compute_charity_balance(self):
        """Debit and credit of the account of the fund, posted entries only."""
        balances = dict(
            self.env["account.move.line"]
            .sudo()
            ._read_group(
                [("account_id", "in", self.charity_account_id.ids), ("parent_state", "=", "posted")], ["account_id"], ["balance:sum"]
            )
        )
        for treasury in self:
            treasury.charity_balance = -balances.get(treasury.charity_account_id, 0.0)

    def _check_treasurer(self):
        """The methods below use sudo, so they check first who calls."""
        if not self.env.su:
            self.check_access("write")
            if self.company_id - self.env.companies:
                raise AccessError(_("The treasury belongs to another body."))

    # Accounts --------------------------------------------------------------

    def _new_account(self, name, account_type):
        """An account of the own company, after the last one of its type."""
        self.ensure_one()
        Account = self.env["account.account"].sudo().with_company(self.company_id)
        accounts = Account.search([("company_ids", "in", self.company_id.ids), ("account_type", "=", account_type)])
        last = max((account.code for account in accounts if account.code), default="100000")
        return Account.create(
            {
                "name": name,
                "code": Account._search_new_account_code(last),
                "account_type": account_type,
                "company_ids": [(6, 0, self.company_id.ids)],
            }
        )

    def _get_opening_account(self):
        self.ensure_one()
        if not self.opening_account_id:
            self.sudo().opening_account_id = self._new_account(_("Opening balances of the members"), "equity")
        return self.opening_account_id

    # Scheduled work --------------------------------------------------------

    def _get_period(self, date):
        """First and last month of the period of automatic issue."""
        self.ensure_one()
        months = MONTHS[self.issue_auto]
        start = date.replace(month=(date.month - 1) // months * months + 1, day=1)
        return start, start + relativedelta(months=months, days=-1)

    def _issue_due(self):
        """Issue what is due today and the months of this year left behind."""
        self.ensure_one()
        today = fields.Date.context_today(self)
        end = self._get_period(today)[1]
        run = self.env["fraternity.dues.run"].create(
            {"body_id": self.body_id.id, "date_from": today.replace(month=1, day=1), "date_to": end, "invoice_date": today}
        )
        run.action_prepare()
        if run.charge_ids:
            run.action_issue()
        else:
            run.unlink()
        return run.exists()

    @api.model
    def _cron_issue_dues(self):
        """Body by body, saving each one: a failure does not stop the others."""
        treasuries = self.sudo().search([("issue_auto", "!=", "no"), ("body_id.state", "=", "active"), ("body_id.active", "=", True)])
        self._run_by_body(treasuries, "_issue_due", _("The dues could not be issued automatically"))

    @api.model
    def _cron_follow_up(self):
        """Reminders, and proposals of removal for the secretary."""
        treasuries = self.sudo().search([("body_id.state", "=", "active"), ("body_id.active", "=", True)])
        self._run_by_body(treasuries, "_follow_up", _("The unpaid dues could not be reviewed"))

    @api.model
    def _run_by_body(self, treasuries, method, failure):
        cron = self.env["ir.cron"]
        cron._commit_progress(remaining=len(treasuries))
        for treasury in treasuries:
            try:
                with self.env.cr.savepoint():
                    getattr(treasury.with_company(treasury.company_id), method)()
            except (UserError, ValidationError) as error:
                _logger.warning("Treasury %s, %s: %s", treasury.id, method, error)
                treasury._warn_treasurer(f"{failure}: {error}")
            except Exception:
                _logger.exception("Treasury %s: %s failed", treasury.id, method)
                treasury._warn_treasurer(failure)
            if not cron._commit_progress(1):
                break

    def _warn_treasurer(self, note):
        summary = _("The treasury needs a review")
        for user in self.body_id._get_officer_users("treasurer"):
            if not self.body_id.activity_ids.filtered(lambda a, user=user: a.user_id == user and a.summary == summary):
                self.body_id.activity_schedule("mail.mail_activity_data_todo", summary=summary, note=note, user_id=user.id)

    def _follow_up(self):
        self.ensure_one()
        memberships = self.env["fraternity.membership"].sudo().search([("body_id", "=", self.body_id.id)])
        memberships._propose_removal(self.removal_months)
        if self.reminder_auto:
            memberships.filtered("dues_overdue")._send_dues_reminder()

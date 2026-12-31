from datetime import date

from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged

from odoo.addons.fraternity.tests.common import CANARY, CANARY_FACTORIES
from odoo.addons.fraternity.tests.test_leaks import LeakMixin
from odoo.addons.fraternity_account.tests.common import FraternityAccountCommon


@tagged("post_install", "-at_install")
class TestTreasurer(FraternityAccountCommon):
    def _lock_wizard(self, user, **values):
        return self._as(self.env["account.update.lock_date"], user).create(
            {"company_id": self.lodge_a.company_id.id, "fiscalyear_lock_date": date(2026, 3, 31), **values}
        )

    def test_lock_date_of_the_own_body(self):
        self._lock_wizard(self.user_treasurer_a).execute()
        self.assertEqual(self.lodge_a.company_id.fiscalyear_lock_date, date(2026, 3, 31))
        self.assertFalse(self.lodge_b.company_id.fiscalyear_lock_date)

    def test_lock_date_of_another_body(self):
        """The wizard writes with sudo on whatever company it is given."""
        for user in (self.user_treasurer_a, self.user_supervisor):
            error = AccessError if user == self.user_treasurer_a else UserError
            with self.subTest(user.login), self.assertRaises(error):
                self._lock_wizard(user, company_id=self.lodge_b.company_id.id).execute()
        self.assertFalse(self.lodge_b.company_id.fiscalyear_lock_date)

    def test_irreversible_date_is_not_for_the_treasurer(self):
        with self.assertRaises(UserError):
            self._lock_wizard(self.user_treasurer_a, hard_lock_date=date(2026, 1, 31)).execute()

    def _report(self, user, name, model, **values):
        # Whoever supervises chooses the company of the lodge above, as anybody.
        env = self.env[model].with_user(user).with_context(allowed_company_ids=self.lodge_a.company_id.ids)
        wizard = env.create({"company_id": self.lodge_a.company_id.id, **values})
        # The browser gets the dates as text.
        data = {key: value.isoformat() if isinstance(value, date) else value for key, value in wizard._prepare_report_data().items()}
        return self.env[f"report.account_financial_report.{name}"].with_env(wizard.env)._get_report_values(wizard.ids, data)

    def test_ledgers(self):
        self._issue(self.user_treasurer_a, date(2026, 1, 1), date(2026, 1, 31))
        self._issue(self.user_treasurer_b, date(2026, 1, 1), date(2026, 1, 31), body=self.lodge_b)
        receivable = self._charges(self._membership(self.novice_a, self.lodge_a)).move_id.line_ids.account_id.filtered(
            lambda account: account.account_type == "asset_receivable"
        )
        dates = {"date_from": date(2026, 1, 1), "date_to": date(2026, 12, 31)}
        for user in (self.user_treasurer_a, self.user_supervisor):
            with self.subTest(user.login):
                trial = self._report(user, "trial_balance", "trial.balance.report.wizard", **dates)
                self.assertEqual(sum(row["debit"] for row in trial["trial_balance"]), 100.0)
                ledger = self._report(user, "general_ledger", "general.ledger.report.wizard", **dates)
                self.assertTrue(ledger["general_ledger"])
                self.assertNotIn(CANARY, str(ledger))
                aged = self._report(user, "aged_partner_balance", "aged.partner.balance.report.wizard", date_at=date(2026, 12, 31), account_ids=[(6, 0, receivable.ids)])
                self.assertIn(self.novice_a.name, str(aged))
                self.assertNotIn(CANARY, str(aged))

    def test_ledger_of_another_body_is_empty(self):
        self._issue(self.user_treasurer_b, date(2026, 1, 1), date(2026, 1, 31), body=self.lodge_b)
        try:
            wizard = self._as(self.env["general.ledger.report.wizard"], self.user_treasurer_a).create(
                {"company_id": self.lodge_b.company_id.id, "date_from": date(2026, 1, 1), "date_to": date(2026, 12, 31)}
            )
            values = self.env["report.account_financial_report.general_ledger"].with_env(wizard.env)._get_report_values(
                wizard.ids, wizard._prepare_report_data()
            )
        except AccessError:
            return
        self.assertFalse(values["general_ledger"])

    def test_shared_catalogues_are_read_only(self):
        """Rows without a company are the same for every body."""
        for name in ("account.account.tag", "account.analytic.plan"):
            record = self.env[name].search([], limit=1) or self.env[name].create({"name": "x"})
            with self.subTest(name), self.assertRaises(AccessError):
                self._as(record, self.user_treasurer_a).write({"name": "x"})
            self.assertTrue(self._allowed(record, self.user_treasurer_a, "read"), name)
            for operation in ("create", "write", "unlink"):
                self.assertFalse(self._allowed(record, self.user_treasurer_a, operation), f"{name} {operation}")

    def test_supervisor_has_no_writing_group(self):
        groups = self.user_supervisor.all_group_ids
        self.assertFalse(groups & self.env["res.users"]._get_fraternity_writer_groups())
        for model in ("account.bank.statement.line", "account.statement.import", "account.update.lock_date"):
            self.assertFalse(self._as(self.env[model], self.user_supervisor).has_access("create"), model)


@tagged("post_install", "-at_install", "fraternity_leaks")
class TestOcaLeaks(LeakMixin, FraternityAccountCommon):
    def test_treasurer(self):
        for factory in CANARY_FACTORIES:
            factory(self)
        self.env.flush_all()
        self.env.invalidate_all()
        leaks = self._find_leaks(self.user_treasurer_a)
        self.assertFalse(leaks, "\n".join(leaks))

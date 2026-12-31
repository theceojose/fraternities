from datetime import date

from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged

from odoo.addons.fraternity_grand_oca import RETENTION_DAYS

from .common import FraternityGrandOcaCommon


@tagged("post_install", "-at_install")
class TestReports(FraternityGrandOcaCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        for body, amount in ((cls.lodge_a, 100.0), (cls.lodge_c, 40.0)):
            move = cls.env["account.move"].with_company(body.company_id).create(
                {
                    "move_type": "out_invoice",
                    "partner_id": cls.env["res.partner"].with_company(body.company_id).create({"name": "Friend"}).id,
                    "invoice_date": date(2026, 3, 1),
                    "invoice_line_ids": [(0, 0, {"name": "Dinner", "price_unit": amount, "tax_ids": [(5,)]})],
                }
            )
            move.action_post()
        cls.env.flush_all()

    def _compare(self, user, bodies, **values):
        Wizard = self._as(self.env["fraternity.compare.wizard"], user, all_companies=True)
        action = Wizard.create({"body_ids": [(6, 0, bodies.ids)], "date_from": "2026-01-01", "date_to": "2026-12-31", **values}).action_compare()
        return self._as(self.env["mis.report.instance"], user, all_companies=True).browse(action["res_id"])

    def _figures(self, instance):
        """Label of the row -> figures, in the order of the columns."""
        matrix = instance.compute()
        names = [col["label"] for col in matrix["header"][0]["cols"]]
        rows = {row["label"]: [cell.get("val") or 0 for cell in row["cells"]] for row in matrix["body"]}
        return names, rows

    def test_the_grand_treasurer_compares(self):
        user = self.user_grand_treasurer_supervision
        names, rows = self._figures(self._compare(user, self.lodge_a | self.lodge_c))
        figures = dict(zip(names, rows["Income"], strict=True))
        self.assertEqual(figures, {self.lodge_a.display_name: 100.0, self.lodge_c.display_name: 40.0})
        instance = self._compare(user, self.lodge_a)
        with self.assertRaises(AccessError):
            instance.write({"name": "x"})

    def test_nobody_else_reads_the_comparison(self):
        instance = self._compare(self.user_grand_treasurer_supervision, self.lodge_a | self.lodge_c)
        for user in (self.user_treasurer_a, self.user_secretary_a, self.user_grand_secretary_supervision):
            for model, domain in (("mis.report.instance", [("id", "=", instance.id)]), ("mis.report.instance.period", [("report_instance_id", "=", instance.id)])):
                self.assertFalse(self._as(self.env[model], user, all_companies=True).search(domain), (user.login, model))
        with self.assertRaises(AccessError):
            self._compare(self.user_treasurer_a, self.lodge_a)

    def test_the_reports_of_the_system(self):
        """The ones that come with it are for all; those that name lodges, or are of somebody, are not."""
        values = {"name": "Report", "report_id": self.env.ref("fraternity_grand_oca.mis_report_bodies").id, "company_id": False}
        period = [(0, 0, {"name": "Year", "mode": "fix", "source": "actuals", "manual_date_from": "2026-01-01", "manual_date_to": "2026-12-31"})]
        Instance = self.env["mis.report.instance"]
        for author, companies, visible in (
            (self.env.ref("base.user_root"), self.env["res.company"], True),
            (self.env.ref("base.user_root"), self.lodge_a.company_id, False),
            (self.user_grand_treasurer_supervision, self.env["res.company"], False),
        ):
            instance = Instance.with_user(author).sudo().create(
                {**values, "multi_company": bool(companies), "company_ids": [(6, 0, companies.ids)], "period_ids": period}
            )
            # The period of a report has no company of its own to stop it before this rule.
            for record in (instance, instance.period_ids):
                self.assertEqual(bool(self._allowed(record, self.user_treasurer_a, "read")), visible, f"{author.login} {companies.name} {record._name}")

    def test_the_province_compares_its_own(self):
        with self.assertRaises(AccessError):
            self._compare(self.user_provincial_supervision, self.lodge_a)
        names, _rows = self._figures(self._compare(self.user_provincial_supervision, self.lodge_c))
        self.assertEqual(names, [self.lodge_c.display_name])
        with self.assertRaises(UserError):
            self._compare(self.user_provincial_supervision, self.lodge_c.browse())

    def test_budget(self):
        income = self.env["account.account"].search([("company_ids", "in", self.lodge_a.company_id.ids), ("account_type", "=", "income")], limit=1)
        mine = self._as(self.env["account.budget.post"], self.user_treasurer_a).create({"name": "Dinners", "account_ids": [(6, 0, income.ids)]})
        budget = self._as(self.env["crossovered.budget"], self.user_treasurer_a).create(
            {
                "name": "Year 2026",
                "date_from": "2026-01-01",
                "date_to": "2026-12-31",
                "crossovered_budget_line_ids": [(0, 0, {"general_budget_id": mine.id, "date_from": "2026-01-01", "date_to": "2026-12-31", "planned_amount": 300.0})],
            }
        )
        line = budget.crossovered_budget_line_ids
        reader = self._as(line, self.user_grand_treasurer_supervision, all_companies=True)
        self.assertEqual(reader.planned_amount, 300.0)
        for user in (self.user_grand_treasurer_supervision, self.user_secretary_a, self.user_presiding_a):
            with self.assertRaises(AccessError):
                self._as(line, user, all_companies=True).write({"planned_amount": 1.0})
        self.assertFalse(self._as(self.env["crossovered.budget.lines"], self.user_secretary_a).search([]))
        self.assertFalse(self._as(self.env["crossovered.budget.lines"], self.user_secretary_c).search([]))

    # Audit log ---------------------------------------------------------------

    def _logs(self, model):
        return self.env["auditlog.log"].search([("model_model", "=", model)])

    def test_an_export_is_written_down(self):
        self.user_secretary_a.group_ids += self.env.ref("base.group_allow_export")
        before = self._logs("fraternity.member")
        self._rpc(self.user_secretary_a, "fraternity.member", "export_data", self.novice_a.ids, ["name"])
        log = self._logs("fraternity.member") - before
        self.assertEqual((log.method, log.user_id), ("export_data", self.user_secretary_a))
        self.assertIn(str(self.novice_a.id), log.res_ids)

    def test_reading_leaves_no_copy_of_the_data(self):
        """Switched on, it says who and which record, never what it says."""
        rule = self.env.ref("fraternity_grand_oca.auditlog_rule_member")
        rule.log_read = True
        self.addCleanup(rule._revert_methods)
        before = self._logs("fraternity.member")
        self._rpc(self.user_secretary_a, "fraternity.member", "read", self.novice_a.ids, ["name", "birth_place"])
        logs = self._logs("fraternity.member") - before
        self.assertEqual((logs.res_id, logs.method), (self.novice_a.id, "read"))
        self.assertEqual(len(logs.line_ids), 1)
        content = str(logs.read()) + str(logs.line_ids.read())
        for word in ("Diego", "Norte"):
            self.assertNotIn(word, content)

    def test_no_officer_reads_the_log(self):
        users = self.user_secretary_a | self.user_treasurer_a | self.user_presiding_a | self.user_grand_secretary | self.user_grand_secretary_supervision
        for model in ("auditlog.log", "auditlog.log.line", "auditlog.rule", "auditlog.http.request", "auditlog.http.session", "auditlog.log.line.view"):
            for user in users:
                self.assertFalse(self.env[model].with_user(user).has_access("read"), (model, user.login))

    def test_old_lines_are_deleted(self):
        cron = self.env.ref("auditlog.ir_cron_auditlog_autovacuum")
        self.assertTrue(cron.active)
        self.assertIn(str(RETENTION_DAYS), cron.code)

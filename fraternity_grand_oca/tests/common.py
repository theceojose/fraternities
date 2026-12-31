from datetime import date

from odoo.addons.fraternity_grand.tests.common import FraternityGrandCommon


class FraternityGrandOcaCommon(FraternityGrandCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        for body in (cls.grand, cls.lodge_a, cls.lodge_c):
            body._setup_treasury(chart_template="generic_coa")
        cls.env["fraternity.capita.rate"].create({"name": "Members", "body_id": cls.grand.id, "amount": 8.0, "date_from": date(2026, 1, 1)})

    def _capita(self, month="2026-03-01"):
        run = self._as(self.env["fraternity.capita.run"], self.user_grand_treasurer).create({"body_id": self.grand.id, "month": month})
        run.action_prepare()
        run.action_issue()
        return run

    def _bills(self, body):
        return self.env["account.move"].search([("company_id", "=", body.company_id.id), ("move_type", "in", ("in_invoice", "in_refund"))])

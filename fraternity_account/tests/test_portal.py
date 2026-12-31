from datetime import date

from odoo.tests import HttpCase, tagged

from .common import FraternityAccountCommon


@tagged("post_install", "-at_install")
class TestPortal(HttpCase, FraternityAccountCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        helper = cls()
        helper._issue(cls.user_treasurer_a, date(2026, 1, 1), date(2026, 1, 31))
        helper._issue(cls.user_treasurer_a, date(2026, 2, 1), date(2026, 2, 28))
        helper._issue(cls.user_treasurer_b, date(2026, 1, 1), date(2026, 1, 31), body=cls.lodge_b)
        cls.moves_a = helper._charges(cls._membership(cls.purser_a, cls.lodge_a)).move_id
        cls.move_b = helper._charges(cls._membership(cls.purser_a, cls.lodge_b)).move_id
        cls.move_novice = helper._charges(cls._membership(cls.novice_a, cls.lodge_a)).move_id[0]
        # Same numbers in both lodges: here they must be told apart.
        cls.move_b.payment_reference = "REF-B"
        cls.user_two = cls._create_portal_user(cls.purser_a)
        cls.user_one = cls._create_portal_user(cls.novice_a)
        for user in cls.user_two | cls.user_one:
            user.password = user.login
        cls.env.flush_all()

    def _login(self, user):
        self.authenticate(user.login, user.login)

    def test_only_own_invoices(self):
        self._login(self.user_one)
        page = self.url_open("/my/invoices").text
        self.assertIn(self.move_novice.name, page)
        self.assertEqual(self.url_open(f"/my/invoices/{self.moves_a[0].id}").url.rsplit("/", 1)[1], "my")
        self.assertEqual(self.url_open(f"/my/invoices/{self.move_novice.id}").status_code, 200)
        for name in ("account.move", "account.move.line"):
            partners = self.env[name].with_user(self.user_one).search([]).partner_id
            self.assertEqual(partners, self.novice_a.partner_id)

    def test_the_invoice_is_not_a_proforma(self):
        """Nobody has printed nor sent it, and it is the invoice all the same."""
        self.assertFalse(self.move_novice.invoice_pdf_report_id)
        self._login(self.user_one)
        page = self.url_open(f"/my/invoices/{self.move_novice.id}?report_type=html").text
        self.assertIn(self.move_novice.name, page)
        self.assertNotIn("proforma", page.lower())
        self.assertNotIn("proforma", self.move_novice._get_invoice_proforma_pdf_report_filename())
        other = self.move_novice.copy()
        other.partner_id = self.env["res.partner"].create({"name": "Supplier of paper"})
        self.assertFalse(other.fraternity_membership_id)
        self.assertIn("proforma", other._get_invoice_proforma_pdf_report_filename())

    def test_overdue_of_two_bodies(self):
        self._login(self.user_two)
        page = self.url_open("/my/invoices/overdue")
        self.assertEqual(page.status_code, 200)
        self.assertIn(self.lodge_a.company_id.name, page.text)
        self.assertIn(self.lodge_b.company_id.name, page.text)
        self.assertIn(f"/my/invoices/overdue?company_id={self.lodge_b.company_id.id}", page.text)
        for body in (self.lodge_a, self.lodge_b):
            one = self.url_open(f"/my/invoices/overdue?company_id={body.company_id.id}")
            self.assertEqual(one.status_code, 200)
        page = self.url_open("/my/invoices").text
        self.assertIn(self.lodge_b.company_id.name, page, "The list says which body each invoice is from")

    def test_payment_never_mixes_bodies(self):
        self._login(self.user_two)
        response = self.make_jsonrpc_request_raw("/invoice/transaction/overdue", {"payment_reference": "BATCH/1"})
        self.assertIn("error", response)
        company = self.lodge_a.company_id
        provider = self.env["payment.provider"].create({"name": "Dummy", "code": "none", "state": "test", "is_published": True, "company_id": company.id})
        method = self.env["payment.method"].with_context(active_test=False).search([], limit=1)
        response = self.make_jsonrpc_request_raw(
            f"/invoice/transaction/overdue/{company.id}",
            {
                "payment_reference": "BATCH/1",
                "provider_id": provider.id,
                "payment_method_id": method.id,
                "token_id": None,
                "amount": 50.0,
                "flow": "direct",
                "tokenization_requested": False,
                "landing_route": "/my/invoices/",
            },
        )
        self.assertNotIn("error", response)
        transaction = self.env["payment.transaction"].search([("provider_id", "=", provider.id)])
        self.assertEqual(transaction.invoice_ids, self.moves_a)

    def make_jsonrpc_request_raw(self, route, params):
        return self.url_open(route, json={"jsonrpc": "2.0", "method": "call", "id": 0, "params": params}).json()

    def test_one_body_goes_straight_to_the_payment(self):
        self._login(self.user_one)
        page = self.url_open("/my/invoices/overdue")
        self.assertEqual(page.status_code, 200)
        self.assertNotIn("?company_id=", page.text)

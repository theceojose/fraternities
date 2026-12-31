"""Each record rule of the treasury, for each operation."""

from datetime import date

from odoo.tests import tagged

from .common import FraternityAccountCommon

EVERY = ("read", "write", "create", "unlink")


@tagged("post_install", "-at_install")
class TestAccountWall(FraternityAccountCommon):
    def _register(self, body, treasury, treasurer, member):
        """One record of each kind of ``body``."""
        env, company = self.env, body.company_id
        run = self._issue(treasurer, date(2026, 1, 1), date(2026, 1, 31), body=body)
        membership = self._membership(member, body)
        move = run.charge_ids.filtered(lambda c: c.membership_id == membership).move_id
        self._pay(move, move.amount_total)
        entry = env["fraternity.charity.entry"].create({"body_id": body.id, "amount": 10.0})
        supplier = env["res.partner"].with_company(company).create({"name": "x"})
        sequence = env["ir.sequence"].create({"name": "x", "company_id": company.id, "use_date_range": True})
        sequence.next_by_id()
        default = env["ir.default"].create(
            {"field_id": env.ref("base.field_res_partner__function").id, "json_value": '"x"', "company_id": company.id}
        )
        Bank = self._as(env["res.partner.bank"], treasurer)
        return [
            (treasury, EVERY),
            (treasury.plan_ids, EVERY),
            (env["fraternity.dues.exemption"].create({"membership_id": membership.id}), EVERY),
            (run, EVERY),
            (run.charge_ids, EVERY),
            (entry, EVERY),
            (Bank.create({"acc_number": "x 1", "partner_id": supplier.id}), EVERY),
            (Bank.create({"acc_number": "x 2", "partner_id": self.purser_a.partner_id.id}), EVERY),
            (treasury.dues_journal_id.search([("company_id", "=", company.id), ("type", "=", "cash")]).inbound_payment_method_line_ids, EVERY),
            (move.line_ids.matched_credit_ids, EVERY),
            (move.line_ids.full_reconcile_id, EVERY),
            (sequence, ("read",)),
            (sequence.date_range_ids, ("read",)),
            (default, ("read",)),
            (env["resource.calendar"].create({"name": "x", "company_id": company.id}), ("read",)),
        ]

    def test_each_lodge_reaches_its_own_records_only(self):
        a = self._register(self.lodge_a, self.treasury_a, self.user_treasurer_a, self.purser_a)
        b = self._register(self.lodge_b, self.treasury_b, self.user_treasurer_b, self.purser_a)
        for own, foreign, user in ((a, b, self.user_treasurer_a), (b, a, self.user_treasurer_b)):
            for records, operations in own:
                self.assertTrue(records, records._name)
                for operation in operations:
                    self.assertEqual(self._allowed(records, user, operation), records.sudo(), f"{records._name} {operation}")
            for records, operations in foreign:
                for operation in operations:
                    self.assertFalse(self._allowed(records, user, operation), f"{records._name} {operation}")

    def test_what_has_no_company_reaches_every_body(self):
        user = self.user_treasurer_a
        sequence = self.env["ir.sequence"].create({"name": "x", "company_id": False, "use_date_range": True})
        sequence.next_by_id()
        for record in (
            sequence,
            sequence.date_range_ids,
            self.env["resource.calendar"].create({"name": "x", "company_id": False}),
            self.env["ir.default"].create({"field_id": self.env.ref("base.field_res_partner__function").id, "json_value": '"x"'}),
        ):
            self.assertEqual(self._allowed(record, user, "read"), record, record._name)

    def test_everybody_reads_his_own_bank_account(self):
        """Also the one that a body where he has no portal wrote down."""
        account = self._as(self.env["res.partner.bank"], self.user_treasurer_b).create(
            {"acc_number": "x 3", "partner_id": self.purser_a.partner_id.id}
        )
        portal = self._create_portal_user(self.purser_a, self.lodge_a)
        self.assertTrue(self._allowed(account, portal, "read"))
        self.assertFalse(self._allowed(account, self._create_portal_user(self.novice_a), "read"))

    def test_the_addresses_of_the_journals_are_hidden(self):
        """They carry the name of the body."""
        alias = self.env["mail.alias"].create({"alias_name": "x.invoices", "alias_model_id": self.env["ir.model"]._get_id("account.move")})
        other = self.env["mail.alias"].create({"alias_name": "x.other", "alias_model_id": self.env["ir.model"]._get_id("res.partner")})
        self.assertFalse(self._allowed(alias, self.user_treasurer_a, "read"))
        self.assertTrue(self._allowed(other, self.user_treasurer_a, "read"))

    def test_what_all_the_bodies_share_is_only_read(self):
        user = self.user_treasurer_a
        rounding = self.env["account.cash.rounding"].create({"name": "x", "rounding": 0.05})
        for record in (rounding, self.env["account.payment.method"].search([], limit=1)):
            self.assertTrue(self._allowed(record, user, "read"), record._name)
            for operation in ("write", "create", "unlink"):
                self.assertFalse(self._allowed(record, user, operation), f"{record._name} {operation}")
        member, supplier = self.novice_a.partner_id, self.env["res.partner"].with_company(self.lodge_a.company_id).create({"name": "x"})
        self.assertFalse(self._allowed(member, user, "write"))
        self.assertTrue(self._allowed(member, user, "read"))
        self.env.flush_all()
        self.assertTrue(self._allowed(supplier, user, "read"), supplier.fraternity_company_ids)
        self.assertTrue(self._allowed(supplier, user, "write"))

    def test_the_dues_of_a_blocked_member(self):
        self._issue(self.user_treasurer_a, date(2026, 1, 1), date(2026, 1, 31))
        membership = self._membership(self.novice_a, self.lodge_a)
        charges = self._charges(membership)
        exemption = self.env["fraternity.dues.exemption"].create({"membership_id": membership.id})
        self._pay(charges.move_id, 25.0)
        self._move(membership, "fraternity.movement_type_resignation")
        self.novice_a._block(self.today)
        for records in (charges, exemption):
            self.assertTrue(records)
            for operation in EVERY:
                self.assertFalse(self._allowed(records, self.user_treasurer_a, operation), f"{records._name} {operation}")

from datetime import date

from odoo import fields

from odoo.addons.fraternity.tests.common import CANARY, FraternityCommon, register_canary


class FraternityAccountCommon(FraternityCommon):
    """Treasuries of both lodges and members of lodge A with invented dues."""

    chart_template = "generic_coa"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.treasury_a = cls._setup(cls.lodge_a)
        cls.treasury_b = cls._setup(cls.lodge_b)
        cls.plan_a = cls._set_plan(cls.treasury_a, 25.0)
        cls.plan_b = cls._set_plan(cls.treasury_b, 40.0)
        cls._create_treasurer_b()

    @classmethod
    def _setup(cls, body):
        return body._setup_treasury(chart_template=cls.chart_template)

    @classmethod
    def _create_treasurer_b(cls):
        cls.purser_b = cls._create_member(f"{CANARY}tres Sur", cls.lodge_b, "2003", (cls.degree_1,), email=f"{CANARY}3@example.com")
        cls._install(cls.purser_b, cls.lodge_b, cls.office_treasurer)
        cls.access_treasurer_b = cls._open_access(cls.lodge_b, cls.office_treasurer, f"{CANARY}.t@office.example.com")
        cls.user_treasurer_b = cls.access_treasurer_b.user_id

    @classmethod
    def _set_plan(cls, treasury, amount, start=date(2026, 1, 1), **values):
        plan = treasury.plan_ids[:1]
        plan.write({"amount": amount, "date_start": start, **values})
        return plan

    def _run(self, user, first, last, **values):
        """Issue as the treasurer does from the screen."""
        run = self._as(self.env["fraternity.dues.run"], user).create(
            {
                "body_id": values.pop("body", self.lodge_a).id,
                "date_from": first,
                "date_to": last,
                "invoice_date": first,
                "date_due": first,
                **values,
            }
        )
        run.action_prepare()
        return run

    def _issue(self, user, first, last, **values):
        run = self._run(user, first, last, **values)
        run.action_issue()
        return run

    def _charges(self, membership):
        return self.env["fraternity.dues.charge"].search([("membership_id", "=", membership.id), ("state", "=", "issued")], order="month")

    def _pay(self, moves, amount, user=None, journal_type="cash", day=None):
        """Register a payment from the invoice, like the button."""
        moves = self._as(moves, user) if user else moves
        journal = moves.env["account.journal"].search([("company_id", "=", moves.company_id.id), ("type", "=", journal_type)], limit=1)
        wizard = (
            moves.env["account.payment.register"]
            .with_context(active_model="account.move", active_ids=moves.ids)
            .create({"amount": amount, "journal_id": journal.id, "payment_date": day or fields.Date.today()})
        )
        return wizard._create_payments()

    def _loose_payment(self, member, body, amount):
        """Money received without saying for which invoice."""
        company = body.company_id
        journal = self.env["account.journal"].search([("company_id", "=", company.id), ("type", "=", "cash")], limit=1)
        payment = (
            self.env["account.payment"]
            .with_company(company)
            .create({"payment_type": "inbound", "partner_type": "customer", "partner_id": member.partner_id.id, "amount": amount, "journal_id": journal.id})
        )
        payment.action_post()
        return payment

    def _figures(self, membership):
        return membership._get_dues_figures()[membership.id]


@register_canary
def _create_account_records(case):
    """Texts of lodge B in each model of the treasury."""
    env, body = case.env, case.lodge_b
    treasury = env["fraternity.treasury"].search([("body_id", "=", body.id)]) or body._setup_treasury(chart_template="generic_coa")
    membership = case._membership(case.purser_a, body)
    plan = treasury.plan_ids[:1]
    plan.write({"name": f"{CANARY} dues", "amount": 40.0, "date_start": date(2026, 1, 1)})
    env["fraternity.dues.exemption"].create({"membership_id": case._membership(case.scribe_b, body).id, "decision": f"{CANARY} agreement"})
    run = env["fraternity.dues.run"].with_company(body.company_id).create(
        {"body_id": body.id, "date_from": date(2026, 1, 1), "date_to": date(2026, 2, 28), "invoice_date": date(2026, 1, 1), "date_due": date(2026, 1, 31)}
    )
    run.action_prepare()
    run.action_issue()
    entry = env["fraternity.charity.entry"].create({"body_id": body.id, "amount": 60.0, "concept": f"{CANARY} meeting"})
    entry.action_post()
    treasury.dues_journal_id.name = f"{CANARY} journal"
    treasury.charity_account_id.name = f"{CANARY} account"
    treasury.product_id.name = f"{CANARY} product"
    env["res.partner.bank"].create({"acc_number": f"{CANARY}0001", "partner_id": case.master_b.partner_id.id})
    move = run.charge_ids.move_id.filtered(lambda m: m.fraternity_membership_id == membership)
    move.message_post(body=f"{CANARY} about the invoice")
    move.ref = f"{CANARY} reference"
    move.narration = f"<p>{CANARY} terms</p>"
    bill = env["account.move"].with_company(body.company_id).create(
        {
            "move_type": "in_invoice",
            "partner_id": env["res.partner"].with_company(body.company_id).create({"name": f"{CANARY} printer"}).id,
            "invoice_date": date(2026, 1, 5),
            "ref": f"{CANARY} bill",
            "invoice_line_ids": [(0, 0, {"name": f"{CANARY} paper", "price_unit": 10.0, "tax_ids": [(5,)]})],
        }
    )
    bill.action_post()
    cash = env["account.journal"].search([("company_id", "=", body.company_id.id), ("type", "=", "cash")], limit=1)
    env["account.payment"].with_company(body.company_id).create(
        {"payment_type": "inbound", "partner_type": "customer", "partner_id": case.master_b.partner_id.id, "amount": 5.0, "journal_id": cash.id, "memo": f"{CANARY} payment"}
    ).action_post()
    env["account.bank.statement.line"].with_company(body.company_id).create(
        {"journal_id": cash.id, "date": date(2026, 1, 9), "amount": 7.0, "payment_ref": f"{CANARY} transfer", "partner_name": f"{CANARY} payer"}
    )

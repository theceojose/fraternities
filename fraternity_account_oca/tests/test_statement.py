"""Statements made up here: no real bank file has been tried."""

import base64
import io
from datetime import date, datetime

import openpyxl

from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.fraternity.tests.common import CANARY
from odoo.addons.fraternity_account.tests.common import FraternityAccountCommon

IBAN = "ES9121000418450200051332"
OFX = """OFXHEADER:100
DATA:OFXSGML
VERSION:102
SECURITY:NONE
ENCODING:USASCII
CHARSET:1252
COMPRESSION:NONE
OLDFILEUID:NONE
NEWFILEUID:NONE

<OFX>
<SIGNONMSGSRSV1><SONRS><STATUS><CODE>0<SEVERITY>INFO</STATUS><DTSERVER>20260131120000<LANGUAGE>SPA</SONRS></SIGNONMSGSRSV1>
<BANKMSGSRSV1><STMTTRNRS><TRNUID>1<STATUS><CODE>0<SEVERITY>INFO</STATUS>
<STMTRS><CURDEF>{currency}
<BANKACCTFROM><BANKID>2100<ACCTID>{account}<ACCTTYPE>CHECKING</BANKACCTFROM>
<BANKTRANLIST><DTSTART>20260101<DTEND>20260131
<STMTTRN><TRNTYPE>CREDIT<DTPOSTED>20260110<TRNAMT>25.00<FITID>T0001<NAME>{first}</STMTTRN>
<STMTTRN><TRNTYPE>CREDIT<DTPOSTED>20260112<TRNAMT>25.00<FITID>T0002<NAME>TRANSFERENCIA RECIBIDA</STMTTRN>
<STMTTRN><TRNTYPE>DEBIT<DTPOSTED>20260120<TRNAMT>-3.50<FITID>T0003<NAME>COMISION</STMTTRN>
</BANKTRANLIST>
<LEDGERBAL><BALAMT>146.50<DTASOF>20260131</LEDGERBAL>
</STMTRS></STMTTRNRS></BANKMSGSRSV1>
</OFX>
"""


@tagged("post_install", "-at_install")
class TestStatement(FraternityAccountCommon):
    @classmethod
    def _setup(cls, body):
        number = IBAN if body == cls.lodge_a else "ES6000491500051234567892"
        return body._setup_treasury(chart_template=cls.chart_template, acc_number=number)

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.bank = cls.treasury_a._get_bank_journals()
        cls.currency = cls.lodge_a.company_id.currency_id

    def _import(self, name, content, user=None):
        user = user or self.user_treasurer_a
        action = self._as(self.env["fraternity.treasury"], user)._action_import_statement()
        wizard = self._as(self.env["account.statement.import"], user).with_context(**action["context"], _test_account_reconcile_oca=True).create(
            {"statement_file": base64.b64encode(content), "statement_filename": name}
        )
        result = wizard._import_file()
        return self._as(self.env["account.bank.statement"], user).browse(result["statement_ids"])

    def _sheet(self, rows):
        book = openpyxl.Workbook()
        sheet = book.active
        sheet.append(["Fecha", "Concepto", "Importe", "Saldo"])
        for row in rows:
            sheet.append(row)
        stream = io.BytesIO()
        book.save(stream)
        return stream.getvalue()

    def _match(self, line, move):
        """What the screen does: choose the invoice and press Reconcile."""
        receivable = move.line_ids.filtered(lambda l: l.account_type == "asset_receivable" and not l.reconciled)
        line.add_account_move_line_id = receivable
        line._onchange_add_account_move_line_id()
        self.assertTrue(line.can_reconcile)
        line.reconcile_bank_line()

    def test_ofx(self):
        run = self._issue(self.user_treasurer_a, date(2026, 1, 1), date(2026, 1, 31))
        moves = run.charge_ids.move_id
        first, second = moves[0], moves[1]
        content = OFX.format(account=IBAN, currency=self.currency.name, first=first.payment_reference).encode()
        statement = self._import("enero.ofx", content)
        self.assertEqual(len(statement.line_ids), 3)
        self.assertEqual((statement.balance_start, statement.balance_end_real), (100.0, 146.5))
        self.assertEqual(statement.journal_id, self.bank)
        # The reference of the first one is that of the invoice: it goes alone.
        lines = statement.line_ids.sorted("date")
        self.assertTrue(lines[0].is_reconciled)
        self.assertEqual(first.payment_state, "paid")
        self._match(lines[1], self._as(second, self.user_treasurer_a))
        self.assertTrue(lines[1].is_reconciled)
        self.assertEqual(second.payment_state, "paid")
        self.env.invalidate_all()
        self.assertEqual(second.fraternity_membership_id.dues_status, "ok")
        with self.assertRaises(UserError):
            self._import("enero.ofx", content)

    def test_xlsx(self):
        run = self._issue(self.user_treasurer_a, date(2026, 1, 1), date(2026, 2, 28))
        move = run.charge_ids.move_id[0]
        self.assertEqual(move.amount_total, 50.0)
        rows = [
            (datetime(2026, 2, 3), "TRANSFERENCIA DE UN SOCIO", 30.25, 130.25),
            ("04/02/2026", "Transferencia", "1.019,75", "1.150,00"),
            (datetime(2026, 2, 5), "RECIBO LUZ", -40, 1110.0),
            (datetime(2026, 2, 5), "RECIBO LUZ", -40, 1070.0),
            (None, None, None, None),
        ]
        content = self._sheet(rows)
        statement = self._import("febrero.xlsx", content)
        self.assertEqual([line.amount for line in statement.line_ids.sorted("sequence")], [30.25, 1019.75, -40.0, -40.0])
        self.assertEqual((statement.balance_start, statement.balance_end_real), (100.0, 1070.0))
        line = statement.line_ids.filtered(lambda l: l.amount == 30.25)
        self._match(line, self._as(move, self.user_treasurer_a))
        self.assertEqual((move.payment_state, move.amount_residual), ("partial", 19.75))
        self.env.invalidate_all()
        pending = {charge.month.month: charge.amount_residual for charge in move.fraternity_charge_ids}
        self.assertEqual(pending, {1: 0.0, 2: 19.75})
        # The bank gives no identifiers, and the file twice does not double.
        with self.assertRaises(UserError):
            self._import("febrero.xlsx", content)
        march = self._import("marzo.xlsx", self._sheet([rows[3], (datetime(2026, 3, 1), "CUOTA", 25.0, 1095.0)]))
        self.assertEqual(march.line_ids.mapped("amount"), [25.0], "Only what is new")

    def test_csv(self):
        content = "Fecha;Concepto;Importe;Saldo\n10/03/2026;Cuota de marzo;25,00;125,00\n11/03/2026;Papeleria;-1.012,30;-887,30\n".encode()
        statement = self._import("marzo.csv", content)
        self.assertEqual(statement.line_ids.sorted("sequence").mapped("amount"), [25.0, -1012.3])

    def test_payment_already_recorded(self):
        """A transfer that the treasurer wrote before the statement arrived."""
        run = self._issue(self.user_treasurer_a, date(2026, 1, 1), date(2026, 1, 31))
        move = run.charge_ids.move_id[0]
        payment = self._pay(move, 25.0, self.user_treasurer_a, journal_type="bank", day=date(2026, 1, 9))
        self.assertTrue(payment.move_id, "It has an entry that waits for the statement")
        statement = self._import("enero.xlsx", self._sheet([(datetime(2026, 1, 10), "Transferencia", 25.0, 25.0)]))
        waiting = payment.move_id.line_ids.filtered(lambda l: l.account_id == payment.outstanding_account_id)
        line = statement.line_ids
        line.add_account_move_line_id = waiting
        line._onchange_add_account_move_line_id()
        line.reconcile_bank_line()
        self.assertTrue(waiting.reconciled)
        self.assertEqual(payment.state, "paid")
        self.assertEqual(move.fraternity_membership_id._get_dues_figures()[move.fraternity_membership_id.id]["review"], 0.0)

    def test_name_in_the_statement_does_not_bring_others(self):
        """OCA looks for the payer among every contact of the database."""
        Line = self.env["account.bank.statement.line"].with_company(self.lodge_a.company_id)
        values = {"journal_id": self.bank.id, "date": date(2026, 1, 9), "amount": 5.0, "payment_ref": "x"}
        other, own = Line.create([{**values, "partner_name": f"{CANARY}uno Sur"}, {**values, "partner_name": self.novice_a.name}])
        self.assertFalse(other.partner_id)
        self.assertEqual(own.partner_id, self.novice_a.partner_id)
        self.env["res.partner.bank"].create({"acc_number": "ES0000000077", "partner_id": self.master_b.partner_id.id})
        self.assertFalse(Line.create({**values, "account_number": "ES0000000077"}).partner_id)

    def test_journal_of_the_other_body(self):
        there = self.treasury_b._get_bank_journals()
        wizard = self._as(self.env["account.statement.import"], self.user_treasurer_a)
        with self.assertRaises(Exception):
            wizard.with_context(journal_id=there.id).create(
                {
                    "statement_file": base64.b64encode(self._sheet([(datetime(2026, 1, 10), "x", 25.0, 25.0)])),
                    "statement_filename": "x.xlsx",
                    "sheet_mapping_id": self.env.ref("fraternity_account_oca.sheet_mapping_simple").id,
                }
            )._import_file()

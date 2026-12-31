import base64
import io
import json

from openpyxl import Workbook, load_workbook

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged

from .common import ExchangeCommon


@tagged("post_install", "-at_install")
class TestImport(ExchangeCommon):
    """A lodge without Odoo declares with a file."""

    def _wizard(self, kind="movements", rows=None, user=None, **values):
        wizard = self._as(self.env["fraternity.return.import.wizard"], user or self.user_grand).create(
            {"body_id": self.lodge_c.id, "kind": kind, "approved_by": "The keeper", "date_from": "2010-01-01", **values}
        )
        if rows is not None:
            workbook = Workbook()
            sheet = workbook.active
            template = load_workbook(io.BytesIO(base64.b64decode(wizard.with_context(bin_size=False).template_file)))
            sheet.append([cell.value for cell in template.worksheets[0][1]])
            for row in rows:
                sheet.append(row)
            output = io.BytesIO()
            workbook.save(output)
            wizard.write({"file": base64.b64encode(output.getvalue()), "file_name": "list.xlsx"})
        return wizard

    def _load(self, *args, **kwargs):
        action = self._wizard(*args, **kwargs).action_import()
        records = self.env[action["res_model"]].search(action["domain"])
        if records._name == "fraternity.return":
            records._check_register()
        return records

    ROWS = [
        ["Gema Sur Paz", "8001", "Initial load: active", "15/01/2020"],
        ["Hugo Sur Rey", 8002, "initial", "2020-01-16"],
        ["Gema Sur Paz", "8001", "Sparkbearer", "2020-02-01"],
    ]

    def test_movements_from_the_template(self):
        record = self._load(rows=self.ROWS)
        self.assertEqual((record.state, record.body_id, record.approved_by_name), ("sent", self.lodge_c, "The keeper"))
        self.assertEqual(record.line_ids.mapped("kind"), ["movement", "movement", "degree"])
        self.assertFalse(record.line_ids.filtered("error"), record.line_ids.mapped("error"))
        self._as(record, self.user_grand).action_accept()
        members = self.env["fraternity.membership"].search([("body_id", "=", self.lodge_c.id)])
        self.assertEqual(sorted(members.mapped("number")), ["8001", "8002"])
        with self.assertRaises(UserError):
            self._load(rows=self.ROWS)
        # The same rows in another period are the same facts.
        again = self._load(rows=self.ROWS, date_from="2011-01-01")
        again._accept()
        self.assertEqual(self.env["fraternity.movement"].search_count([("body_id", "=", self.lodge_c.id)]), 2)

    def test_given_back_and_loaded_again(self):
        first = self._load(rows=self.ROWS)
        first._return("Look at it")
        second = self._load(rows=self.ROWS[:2])
        self.assertEqual((second.revision, second.previous_revision_id), (2, first))

    def test_officers_and_annual(self):
        self._load(rows=self.ROWS)._accept()
        officers = self._load("officers", [["Hugo Sur Rey", "8002", "Scribe", "2026-01-02"]])
        self.assertEqual(officers.line_ids.description, "Scribe")
        annual = self._load("annual", [["Gema Sur Paz", "8001", None, None, "Sparkbearer", None], ["Hugo Sur Rey", "8002"]])
        self.assertEqual(annual.line_ids.filtered(lambda l: l.kind == "count").quantity, 2)
        self.assertFalse(annual.line_ids.filtered("error"))

    def test_candidates(self):
        rows = [["Iker Sur Gil", "01/02/1990", "Sparkbearer", None, "The ballot was unanimous"]]
        request = self._load("registration", rows)
        self.assertEqual((request._name, request.kind, request.state, str(request.birth_date)), ("fraternity.request", "registration", "sent", "1990-02-01"))
        self.assertEqual(self._load("registration", rows), request, "loading twice adds nothing")

    def test_mistakes_say_the_row(self):
        with self.assertRaisesRegex(ValidationError, "Row 2"):
            self._load(rows=[["Gema Sur", "1", "Invented", "2020-01-01"]])
        with self.assertRaisesRegex(ValidationError, "Row 2"):
            self._load(rows=[["Gema Sur", "@SUM(1)", "Initial", "2020-01-01"]])
        with self.assertRaises(ValidationError):
            self._load(rows=[["Gema Sur", "1", "Initial", "someday"]])

    def test_the_file_of_another_odoo(self):
        record = self._send_return("officers")
        content = self._as(record, self.user_secretary_a).with_context(bin_size=False).export_file
        self.assertEqual(json.loads(base64.b64decode(content))["type"], "return")
        data = {"type": "return", "payload": self._return_payload("officers")}
        wizard = self._wizard()
        wizard.write({"file": base64.b64encode(json.dumps(data).encode()), "file_name": "return.json"})
        self.assertTrue(wizard.action_import()["res_id"])
        for wrong in (b"{", b"[]", json.dumps({**data, "type": "copy"}).encode(), json.dumps({**data, "payload": {**data["payload"], "x": 1}}).encode()):
            wizard.write({"file": base64.b64encode(wrong)})
            with self.assertRaises(UserError):
                wizard.action_import()

    def test_who_loads_it(self):
        with self.assertRaises(AccessError):
            self._wizard(user=self.user_secretary_a, rows=self.ROWS)
        wizard = self._as(self.env["fraternity.return.import.wizard"], self.user_secretary_a).create({"body_id": self.lodge_a.id, "file": base64.b64encode(b"x"), "file_name": "x.csv"})
        with self.assertRaises(AccessError):
            wizard.action_import()

    def test_not_for_a_connected_body(self):
        self._open_peer()
        with self.assertRaises(UserError):
            self._load(rows=self.ROWS)

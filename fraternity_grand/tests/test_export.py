import base64
import io
import zipfile
from datetime import timedelta

from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged

from odoo.addons.fraternity.tests.common import CANARY, CANARY_FACTORIES

from .common import FraternityGrandCommon


@tagged("post_install", "-at_install")
class TestBodyExport(FraternityGrandCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        for factory in CANARY_FACTORIES:
            factory(cls)
        cls.lodge_a._setup_treasury(chart_template="generic_coa")
        cls.env["fraternity.candidate"].create({"name": "Lucas Nuevo Rio", "body_id": cls.lodge_a.id})
        membership = cls._membership(cls.novice_a, cls.lodge_a)
        cls.env["ir.attachment"].create({"name": "petition.txt", "raw": b"Signed", "res_model": membership._name, "res_id": membership.id})
        cls.env.flush_all()
        cls.env.invalidate_all()

    def _ask(self, user=None, body=None):
        return self._as(self.env["fraternity.body.export"], user or self.user_secretary_a).create(
            {"body_id": (body or self.lodge_a).id, "reason": "The lodge leaves the system"}
        )

    def _open(self, export):
        return zipfile.ZipFile(io.BytesIO(base64.b64decode(export.sudo().file)))

    def test_only_its_own(self):
        export = self._ask()
        with self.assertRaises(AccessError):
            export.action_approve()
        self._as(export, self.user_presiding_a).action_approve()
        self.assertEqual(export.state, "ready")
        archive = self._open(export)
        names = archive.namelist()
        for name in ("fraternity.member.csv", "fraternity.membership.csv", "fraternity.candidate.csv", "account.journal.csv", "account.account.csv", "index.txt"):
            self.assertIn(name, names)
        self.assertTrue([name for name in names if name.startswith("files/fraternity.membership/")])
        for name in names:
            content = archive.read(name).decode("utf-8", "replace").lower()
            self.assertNotIn(CANARY.lower(), content, name)
            self.assertNotIn(CANARY.lower(), name.lower())
        members = archive.read("fraternity.member.csv").decode("utf-8-sig")
        for word in ("Arturo Norte Vega", "Diego Norte Gil"):
            self.assertIn(word, members)
        self.assertNotIn("Fermin Este Mora", "".join(archive.read(name).decode("utf-8", "replace") for name in names if name.endswith(".csv")))
        self.assertIn("Lucas Nuevo Rio", archive.read("fraternity.candidate.csv").decode("utf-8-sig"))

    def test_the_canary_is_in_the_file_of_its_lodge(self):
        """If this fails the test above proves nothing."""
        export = self._ask(self.user_secretary_b, self.lodge_b)
        self.env["fraternity.body.export"].browse(export.id)
        content, _summary = export.sudo()._build()
        archive = zipfile.ZipFile(io.BytesIO(content))
        self.assertIn(CANARY, archive.read("fraternity.membership.csv").decode("utf-8-sig"))

    def test_who_reads_it(self):
        export = self._ask()
        self._as(export, self.user_presiding_a).action_approve()
        with self.assertRaises(AccessError):
            self._as(export, self.user_presiding_a).read(["file"])
        action = export.action_download()
        self.assertIn(str(export.id), action["url"])
        self.assertTrue(export.downloaded_on)
        for user in (self.user_grand_secretary_supervision, self.user_secretary_c, self.user_treasurer_a):
            self.assertFalse(self.env["fraternity.body.export"].with_user(user).has_access("read") and self._as(self.env["fraternity.body.export"], user, all_companies=True).search([]))
            attachment = self.env["ir.attachment"].sudo().search([("res_model", "=", "fraternity.body.export"), ("res_field", "=", "file")])
            self.assertEqual(len(attachment), 1)
            self.assertFalse(self._as(attachment, user, all_companies=True).has_access("read"))

    def test_steps(self):
        with self.assertRaises(AccessError):
            self._ask(body=self.lodge_b)
        export = self._ask()
        self._as(export, self.user_presiding_a).action_refuse()
        with self.assertRaises(UserError):
            export.action_download()
        with self.assertRaises(AccessError):
            export.write({"state": "ready"})
        ready = self._ask()
        self._as(ready, self.user_presiding_a).action_approve()
        ready.sudo().date_expiry = fields.Datetime.now() - timedelta(minutes=1)
        self.env["fraternity.body.export"]._gc_files()
        self.assertEqual(ready.state, "expired")
        self.assertFalse(ready.sudo().file)

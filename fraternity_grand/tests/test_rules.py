"""Each record rule of the module, one by one, without accounts or files."""

from datetime import date

from odoo.exceptions import AccessError
from odoo.tests import new_test_user, tagged

from .common import FraternityGrandCommon

BASE_GROUPS = ("secretary", "treasurer", "presiding", "manager", "supervisor")
# fmt: off
GROUPS = (
    "secretary", "treasurer", "presiding", "manager",
    "grand_master", "grand_secretary", "grand_treasurer", "provincial_secretary",
    "supervisor", "reserved_supervisor", "accounts_supervisor",
)
# Of the models of other modules, only what this one gives to its supervision.
RESERVED = (None,) * 8 + ("", "r", "")
ACCOUNTS = (None,) * 10 + ("r",)
RIGHTS = {
    "fraternity.charter": ("", "", "", "rwcu", "r", "rwcu", "", "", "r", "r", ""),
    "fraternity.dues.template": ("", "", "", "rwcu", "", "rwcu", "rwcu", "", "r", "r", "r"),
    "fraternity.close.body.wizard": ("", "", "", "rwcu", "", "rwcu", "", "", "", "", ""),
    "fraternity.grand.block.wizard": ("", "", "", "", "", "rwcu", "", "", "", "", ""),
    "fraternity.access.grant": ("r", "", "r", "", "r", "r", "", "r", "", "rc", ""),
    "fraternity.access.grant.log": ("r", "", "r", "", "r", "r", "", "r", "", "r", ""),
    "fraternity.district": ("", "", "", "", "r", "rwcu", "", "rwcu", "r", "r", ""),
    "fraternity.visit": ("", "", "r", "", "rwcu", "rwcu", "", "rwcu", "r", "r", ""),
    "fraternity.recognized.body": ("r", "", "r", "", "rwcu", "rwcu", "", "r", "r", "r", ""),
    "fraternity.diploma.template": ("", "", "", "rwcu", "r", "rwcu", "", "", "r", "r", ""),
    "fraternity.diploma": ("r", "", "r", "", "r", "r", "", "r", "r", "r", ""),
    "fraternity.capita.rate": ("", "rwcu", "r", "", "r", "r", "rwcu", "", "r", "r", "r"),
    "fraternity.capita.run": ("", "rwcu", "", "", "r", "r", "rwcu", "", "r", "r", "r"),
    "fraternity.capita.statement": ("r", "r", "r", "", "r", "r", "r", "r", "r", "r", "r"),
    "fraternity.capita.line": ("r", "r", "r", "", "r", "r", "r", "r", "r", "r", "r"),
    "fraternity.body.export": ("rc", "", "r", "", "r", "rc", "", "rc", "", "", ""),
    "fraternity.candidate": RESERVED,
    "fraternity.candidate.report": RESERVED,
    "fraternity.minutes": RESERVED,
    "fraternity.minutes.signature": RESERVED,
    "fraternity.treasury": ACCOUNTS,
    "fraternity.dues.plan": ACCOUNTS,
    "fraternity.dues.charge": ACCOUNTS,
    "fraternity.dues.run": ACCOUNTS,
    "fraternity.charity.entry": ACCOUNTS,
}
# fmt: on


@tagged("post_install", "-at_install")
class TestRules(FraternityGrandCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.others = cls._create_body("Another Light", "00", cls.type_grand)
        cls.stranger = cls._create_body("Lamp of Elsewhere", "90", cls.type_lodge, cls.others)
        cls.records = {}
        for key, grand, lodge in (("ours", cls.grand, cls.lodge_a), ("theirs", cls.others, cls.stranger)):
            rate = env["fraternity.capita.rate"].create({"name": "Members", "body_id": grand.id, "amount": 1.0, "date_from": date(2026, 1, 1)})
            run = env["fraternity.capita.run"].create({"body_id": grand.id, "month": date(2026, 3, 1)})
            statement = env["fraternity.capita.statement"].create({"run_id": run.id, "body_id": lodge.id, "line_ids": [(0, 0, {"month": run.month, "rate_id": rate.id, "count": 1})]})
            cls.records[key] = {
                "fraternity.charter": env["fraternity.charter"].create({"reference": "1", "name": "New", "type_id": cls.type_lodge.id, "grantor_id": grand.id}),
                "fraternity.dues.template": env["fraternity.dues.template"].create({"name": "Dues", "body_id": grand.id, "amount": 1.0}),
                "fraternity.district": env["fraternity.district"].create({"name": "District", "body_id": grand.id}),
                "fraternity.recognized.body": env["fraternity.recognized.body"].create({"name": "Farland", "body_id": grand.id}),
                "fraternity.diploma.template": env["fraternity.diploma.template"].create({"name": "Diploma", "body_id": grand.id, "degree_ids": [(4, cls.degree_1.id)]}),
                "fraternity.capita.rate": rate,
                "fraternity.capita.run": run,
                "fraternity.capita.statement": statement,
                "fraternity.capita.line": statement.line_ids,
                "fraternity.visit": env["fraternity.visit"].create({"author_body_id": grand.id, "body_id": lodge.id, "report": "<p>x</p>"}),
                "fraternity.body.export": env["fraternity.body.export"].create({"body_id": lodge.id, "reason": "x", "requested_by_id": env.uid}),
            }
        cls.ours, cls.theirs = cls.records["ours"], cls.records["theirs"]
        cls.diploma = env["fraternity.diploma"]._issue(cls.novice_a.award_ids)
        grants = env["fraternity.access.grant"]
        cls.grant = cls._as(grants, cls.user_grand_secretary_supervision, all_companies=True).create({"body_id": cls.lodge_a.id, "subject": "candidates", "reason": "A reason long enough"})
        cls.log = env["fraternity.access.grant.log"].create({"grant_id": cls.grant.id, "operation": "read", "res_model": "fraternity.candidate", "res_id": 1})
        env.flush_all()
        env.invalidate_all()

    def _sees(self, user, record):
        return bool(self._as(self.env[record._name], user, all_companies=True).with_context(active_test=False).search([("id", "in", record.ids)]))

    def _writes(self, user, record, values):
        try:
            self._as(record, user, all_companies=True).write(values)
        except AccessError:
            return False
        return True

    def test_the_superior_body_has_its_own(self):
        treasurer = {"fraternity.dues.template", "fraternity.capita.rate", "fraternity.capita.run", "fraternity.capita.statement", "fraternity.capita.line"}
        for model in self.ours.keys() - {"fraternity.body.export"}:
            user = self.user_grand_treasurer if model in treasurer else self.user_grand_secretary
            self.assertTrue(self._sees(user, self.ours[model]), model)
            self.assertFalse(self._sees(user, self.theirs[model]), model)

    def test_nobody_changes_what_is_of_another(self):
        for model, user in (
            ("fraternity.charter", self.user_grand_secretary),
            ("fraternity.dues.template", self.user_grand_secretary),
            ("fraternity.district", self.user_grand_secretary),
            ("fraternity.recognized.body", self.user_grand_secretary),
            ("fraternity.diploma.template", self.user_grand_secretary),
            ("fraternity.capita.rate", self.user_grand_treasurer),
        ):
            values = {"name": "Changed"}
            self.assertTrue(self._writes(user, self.ours[model], values), model)
            self.assertFalse(self._writes(user, self.theirs[model], values), model)
        # Record by record: the rule of each operation.
        for model, user in (
            ("fraternity.charter", self.user_grand_secretary),
            ("fraternity.dues.template", self.user_grand_treasurer),
            ("fraternity.district", self.user_grand_secretary),
            ("fraternity.recognized.body", self.user_grand_secretary),
            ("fraternity.diploma.template", self.user_grand_secretary),
            ("fraternity.capita.rate", self.user_grand_treasurer),
            ("fraternity.capita.run", self.user_grand_treasurer),
            ("fraternity.visit", self.user_grand_secretary),
        ):
            for operation in ("write", "create", "unlink"):
                for key, expected in (("ours", True), ("theirs", False)):
                    record = self._as(self.records[key][model], user, all_companies=True)
                    self.assertEqual(record.has_access(operation), expected, (model, operation, key))
        visit = {"report": "<p>y</p>"}
        self.assertTrue(self._writes(self.user_grand_secretary, self.ours["fraternity.visit"], visit))
        self.assertFalse(self._writes(self.user_provincial, self.ours["fraternity.visit"], visit))

    def test_a_lodge_reads_the_lists_of_its_superior_and_does_not_write_them(self):
        self.assertTrue(self._sees(self.user_secretary_a, self.ours["fraternity.recognized.body"]))
        self.assertFalse(self._sees(self.user_secretary_a, self.theirs["fraternity.recognized.body"]))
        self.assertTrue(self._sees(self.user_treasurer_a, self.ours["fraternity.capita.rate"]))
        self.assertFalse(self._sees(self.user_treasurer_a, self.theirs["fraternity.capita.rate"]))
        self.assertFalse(self._writes(self.user_treasurer_a, self.ours["fraternity.capita.rate"], {"name": "Cheaper"}))
        with self.assertRaises(AccessError):
            self._as(self.env["fraternity.capita.rate"], self.user_treasurer_a).create({"name": "x", "body_id": self.grand.id, "amount": 0.0})
        with self.assertRaises(AccessError):
            self._as(self.env["fraternity.recognized.body"], self.user_provincial).create({"name": "x", "body_id": self.grand.id})
        with self.assertRaises(AccessError):
            self._as(self.env["fraternity.visit"], self.user_provincial).create({"author_body_id": self.grand.id, "body_id": self.lodge_c.id, "report": "<p>x</p>"})
        with self.assertRaises(AccessError):
            self._as(self.ours["fraternity.capita.rate"], self.user_treasurer_a).unlink()

    def test_the_capitation_of_a_lodge(self):
        """Its own, and once it has been issued."""
        statement, line = self.ours["fraternity.capita.statement"], self.ours["fraternity.capita.line"]
        self.assertFalse(self._sees(self.user_treasurer_a, self.ours["fraternity.capita.run"]))
        self.assertFalse(self._sees(self.user_treasurer_a, statement) or self._sees(self.user_treasurer_a, line))
        self.ours["fraternity.capita.run"].state = "done"
        self.env.flush_all()
        for record in (statement, line):
            self.assertTrue(self._sees(self.user_treasurer_a, record))
            self.assertFalse(self._sees(self.user_presiding_c, record))
            self.assertFalse(self._sees(self.user_provincial_supervision, record))

    def test_the_visited_lodge(self):
        visit = self.ours["fraternity.visit"]
        presiding = self.user_presiding_a
        self.assertFalse(self._sees(presiding, visit))
        visit.shared = True
        self.assertFalse(self._sees(presiding, visit), "Not before it is delivered")
        visit.write({"shared": False, "state": "done"})
        self.assertFalse(self._sees(presiding, visit), "Not without sharing it")
        visit.shared = True
        self.assertTrue(self._sees(presiding, visit))
        self.assertFalse(self._sees(self.user_presiding_c, visit))

    def test_a_diploma(self):
        self.assertTrue(self._sees(self.user_grand_secretary, self.diploma))
        self.assertTrue(self._sees(self.user_secretary_a, self.diploma))
        self.assertFalse(self._sees(self.user_secretary_c, self.diploma))
        self._move(self._membership(self.novice_a, self.lodge_a), "fraternity.movement_type_resignation")
        self.novice_a._block(self.today)
        self.env.flush_all()
        self.assertFalse(self._sees(self.user_grand_secretary, self.diploma))

    def test_the_trace_of_an_opening(self):
        for record in (self.grant, self.log):
            self.assertTrue(self._sees(self.user_secretary_a, record))
            self.assertTrue(self._sees(self.user_grand_master_supervision, record))
            self.assertFalse(self._sees(self.user_secretary_c, record))
            self.assertFalse(self._sees(self.user_provincial_supervision, record))
        self.assertTrue(self._sees(self.user_secretary_a, self.ours["fraternity.body.export"]))
        self.assertFalse(self._sees(self.user_secretary_c, self.ours["fraternity.body.export"]))

    def test_the_export_is_of_the_own_lodge(self):
        for body, allowed in ((self.lodge_a, True), (self.lodge_b, False)):
            create = self._as(self.env["fraternity.body.export"], self.user_secretary_a, all_companies=True).create
            values = {"body_id": body.id, "reason": "A reason long enough", "requested_by_id": self.user_secretary_a.id}
            if allowed:
                self.assertTrue(create(values))
            else:
                with self.assertRaises(AccessError):
                    create(values)

    def test_the_contact_and_the_bank_of_the_superior_body(self):
        partner = self.grand.company_id.partner_id
        bank = self.env["res.partner.bank"].create({"acc_number": "TEST0001", "partner_id": partner.id})
        self.assertTrue(self._sees(self.user_treasurer_a, partner) and self._sees(self.user_treasurer_a, bank))
        self.assertFalse(self._sees(self.user_treasurer_a, self.lodge_b.company_id.partner_id))
        self.assertFalse(self._writes(self.user_treasurer_a, partner, {"phone": "1"}))
        self.assertFalse(self._writes(self.user_treasurer_a, bank, {"acc_holder_name": "x"}))
        self.assertTrue(self._writes(self.user_grand_treasurer, partner, {"phone": "1"}))
        self.assertTrue(self._writes(self.user_treasurer_a, self.lodge_a.company_id.partner_id, {"phone": "1"}))
        self.assertFalse(self._as(bank, self.user_treasurer_a).has_access("unlink"))
        self.assertTrue(self._as(bank, self.user_grand_treasurer).has_access("unlink"))
        with self.assertRaises(AccessError):
            self._as(self.env["res.partner.bank"], self.user_treasurer_a).create({"acc_number": "TEST0002", "partner_id": partner.id})

    def test_rights_of_each_group(self):
        """The lines of access rights, model by model."""
        users = []
        for group in GROUPS:
            module = "fraternity" if group in BASE_GROUPS else "fraternity_grand"
            company = self.lodge_a.company_id
            users.append(new_test_user(self.env, login=f"rights.{group}", groups=f"{module}.group_{group}", company_id=company.id))
        for model, expected in RIGHTS.items():
            for group, user, rights in zip(GROUPS, users, expected, strict=True):
                if rights is not None:
                    access = self.env[model].with_user(user)
                    found = "".join(op[0] for op in ("read", "write", "create", "unlink") if access.has_access(op))
                    self.assertEqual(found, rights, f"{group} on {model}")

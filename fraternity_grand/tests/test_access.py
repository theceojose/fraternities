from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import Form, tagged

from .common import FraternityGrandCommon


@tagged("post_install", "-at_install")
class TestSuperiorAccess(FraternityGrandCommon):
    def test_two_users_for_each_office(self):
        working, reading = self.user_grand_secretary, self.user_grand_secretary_supervision
        self.assertNotEqual(working, reading)
        self.assertEqual(working.company_ids, self.grand.company_id)
        self.assertTrue(working.has_group("fraternity.group_secretary"))
        below = (self.grand | self.province | self.lodge_a | self.lodge_b | self.lodge_c).company_id
        self.assertEqual(reading.company_ids, below)
        self.assertFalse(reading.has_group("fraternity.group_secretary"))

    def test_the_province_supervises_its_lodges_only(self):
        self.assertEqual(self.user_provincial_supervision.company_ids, (self.province | self.lodge_c).company_id)

    def test_the_grand_treasurer_reads_the_accounts(self):
        user = self.user_grand_treasurer_supervision
        self.assertTrue(user.has_group("account.group_account_readonly"))
        self.assertFalse(self.env["fraternity.membership"].with_user(user).has_access("read"))
        self.assertFalse(self.env["fraternity.candidate"].with_user(user).has_access("read"))
        self.assertFalse(self.env["account.move"].with_user(user).has_access("write"))

    def test_the_reports_of_each_lodge(self):
        """The menu of the supervision of the accounts opens."""
        self.lodge_a._setup_treasury("generic_coa")
        Report = self._as(self.env["fraternity.treasury.report"], self.user_grand_treasurer_supervision, all_companies=True)
        self.assertIn(self.lodge_a.name, Report.create({"body_id": self.lodge_a.id}).content)
        for user in (self.user_grand_secretary, self.user_secretary_a):
            with self.assertRaises(AccessError):
                self._as(self.env["fraternity.treasury.report"], user).create({"body_id": self.lodge_a.id}).content

    def test_the_grand_secretary_writes_the_rules(self):
        """On the screen: the page of the jurisdiction, without what is of the administrator."""
        with Form(self._as(self.grand, self.user_grand_secretary), view="fraternity.fraternity_body_view_form") as form:
            form.debt_months = 3
            form.capita_auto = "prepare"
            with self.assertRaises(AssertionError):
                form.retention_months = 1
        self.assertEqual((self.grand.debt_months, self.grand.capita_auto), (3, "prepare"))

    def test_roles_come_from_the_code_of_the_office(self):
        self.assertEqual(self.office_grand_master.access_role, "grand_master")
        self.assertEqual(self.office_provincial_secretary.access_role, "provincial_secretary")

    def test_the_supervision_follows_the_tree(self):
        user = self.user_provincial_supervision
        lodge = self._create_body("Lamp of the Hill", "57", self.type_lodge, self.province)
        self.assertIn(lodge.company_id, user.company_ids)
        lodge.parent_id = self.grand
        self.assertNotIn(lodge.company_id, user.company_ids)
        self.assertIn(lodge.company_id, self.user_grand_secretary_supervision.company_ids)

    def test_the_duties_of_a_superior_body(self):
        """Its tasks go to the working user, never to the one that reads."""
        self.assertEqual(self.grand._get_officer_users("secretary"), self.user_grand_secretary)
        self.assertEqual(self.grand._get_officer_users("presiding"), self.user_grand_master)
        self.assertEqual(self.grand._get_officer_users("treasurer"), self.user_grand_treasurer)
        self.assertEqual(self.province._get_officer_users("secretary"), self.user_provincial)

    def test_succession_changes_both_users(self):
        member = self._create_member("Leon Alto Mar", self.grand, "9901", (self.degree_1, self.degree_2, self.degree_3), kind="direct")
        users = self.user_grand_secretary | self.user_grand_secretary_supervision
        for user in users:
            user.password = "a-password-that-works-1"
        tokens = {user: user._compute_session_token("sid") for user in users}
        self._install(member, self.grand, self.office_grand_secretary, self.today)
        for user in users:
            self.assertNotEqual(user._compute_session_token("sid"), tokens[user])
        self.assertEqual((self.access_grand_secretary_working | self.access_grand_secretary_supervision).member_id, member)

    def test_a_lodge_does_not_supervise(self):
        Access = self.env["fraternity.access"]
        with self.assertRaises(ValidationError):
            Access.create({"body_id": self.lodge_a.id, "office_id": self.office_secretary.id, "kind": "supervision", "login": "x@office.example.com"})
        with self.assertRaises(UserError):
            self.access_grand_secretary_supervision.kind = "working"

    def test_supervision_writes_nothing(self):
        user = self.user_grand_secretary_supervision
        membership = self._as(self._membership(self.novice_a, self.lodge_a), user, all_companies=True)
        self.assertEqual(membership.member_name, "Diego Norte Gil")
        with self.assertRaises(AccessError):
            membership.note = "x"
        with self.assertRaises(AccessError):
            self._as(self.grand, user, all_companies=True).answers_requests = True

    def test_rules_of_the_jurisdiction(self):
        self._as(self.grand, self.user_grand_secretary).debt_months = 3
        self.assertEqual(self.grand.debt_months, 3)
        with self.assertRaises(AccessError):
            self._as(self.lodge_a, self.user_secretary_a).debt_policy = "none"

    def test_only_the_grand_secretary_publishes(self):
        category = self.env["fraternity.document.category"].create({"name": "Circulars"})
        values = {"name": "Circular 1", "summary": "Text", "body_id": self.grand.id, "category_id": category.id, "audience": "below"}
        document = self._as(self.env["fraternity.document"], self.user_grand_secretary).create(values)
        with self.assertRaises(AccessError):
            self._as(document, self.user_grand_master).action_publish()
        # And he does not find the button.
        self.assertFalse(self._as(document, self.user_grand_master).can_publish)
        self.assertTrue(self._as(document, self.user_grand_secretary).can_publish)
        self._as(document, self.user_grand_secretary).action_publish()
        self.assertEqual(document.state, "published")

    def test_overview(self):
        lodges = self._as(self.lodge_a | self.lodge_c, self.user_grand_secretary_supervision, all_companies=True)
        self.type_lodge.min_members = 3
        self.assertEqual(lodges[0].vacant_office_count, 0)
        self.assertEqual(lodges[1].vacant_offices, "Purser")
        self.assertFalse(lodges[0].review_notes)
        self.assertIn("3", lodges[1].review_notes)
        self.assertEqual(lodges[0].member_count, 4)
        foreign = self._as(self.lodge_a, self.user_secretary_c)
        self.assertFalse(foreign.exists() and foreign.has_access("read"))

    def test_block_somebody_who_was_in_two_lodges(self):
        for body in (self.lodge_a, self.lodge_b):
            self._membership(self.purser_a, body).movement_ids.filtered(lambda m: m.state == "done")
            self._move(self._membership(self.purser_a, body), "fraternity.movement_type_resignation")
        with self.assertRaises(AccessError):
            self._as(self.env["fraternity.block.wizard"], self.user_secretary_a).create({"member_id": self.purser_a.id}).action_block()
        Wizard = self._as(self.env["fraternity.grand.block.wizard"], self.user_grand_secretary)
        with self.assertRaises(UserError):
            Wizard.create({"number": "1003", "surname": "Sur", "reason": "He asks for it"}).action_block()
        Wizard.create({"number": "1003", "surname": "Rey", "reason": "He asks for it"}).action_block()
        self.assertTrue(self.purser_a.blocked)
        self.assertFalse(self._as(self.env["fraternity.membership"], self.user_grand_secretary_supervision, all_companies=True).with_context(active_test=False).search([("member_id", "=", self.purser_a.id)]))

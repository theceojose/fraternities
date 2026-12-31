from dateutil.relativedelta import relativedelta

from odoo.exceptions import AccessError, ValidationError
from odoo.tests import new_test_user, tagged

from .common import FraternityCommon


@tagged("post_install", "-at_install")
class TestOfficerAccess(FraternityCommon):
    def test_user_belongs_to_the_office(self):
        user = self.user_treasurer_a
        self.assertEqual(user.company_ids, self.lodge_a.company_id)
        self.assertNotIn("Carlos", user.name)
        self.assertNotEqual(user.partner_id, self.purser_a.partner_id)

    def test_treasurer_who_is_a_member_elsewhere(self):
        """He sees nothing of lodge B with the access of his office."""
        for model in ("fraternity.membership", "fraternity.movement", "fraternity.degree.award", "fraternity.office.term"):
            records = self._as(self.env[model], self.user_treasurer_a).with_context(active_test=False).search([])
            self.assertTrue(records)
            self.assertEqual(records.company_id, self.lodge_a.company_id, model)

    def test_succession_revokes_the_previous_holder(self):
        user = self.user_secretary_a
        user.password = "a-password-that-works-1"
        before = user._compute_session_token("sid")
        term = self.env["fraternity.office.term"].create(
            {"membership_id": self._membership(self.novice_a, self.lodge_a).id, "office_id": self.office_secretary.id}
        )
        term.action_install()
        previous = self.scribe_a.term_ids
        self.assertEqual((previous.state, previous.date_end), ("ended", self.today))
        self.assertEqual(self.access_secretary_a.member_id, self.novice_a)
        self.assertEqual(self.access_secretary_a.user_id, user)
        self.assertNotEqual(user._compute_session_token("sid"), before)
        self.assertEqual(user.fraternity_degree_ids, self.degree_1)

    def test_a_term_that_is_over_does_not_leave_the_lodge_without_access(self):
        self.scribe_a.term_ids.date_planned_end = self.today - relativedelta(days=1)
        self.env["fraternity.membership"]._cron_daily()
        self.assertTrue(self.user_secretary_a.active)
        self.assertTrue(self.scribe_a.term_ids.overdue)
        self.assertTrue(self._membership(self.scribe_a, self.lodge_a).activity_ids)

    def test_a_role_may_do_the_duty_of_another(self):
        """What a module that adds a role needs to receive the tasks of the secretary."""
        body, user = self.lodge_a, self.user_treasurer_a
        self.assertEqual(body._get_officer_users("secretary"), self.user_secretary_a)
        has_duty = type(self.access_treasurer_a)._has_duty
        self.patch(
            type(self.access_treasurer_a), "_has_duty", lambda access, duty: duty == "secretary" if access.user_id == user else has_duty(access, duty)
        )
        self.assertEqual(body._get_officer_users("secretary"), self.user_secretary_a | user)
        self.assertFalse(body._get_officer_users("treasurer"))

    def test_ending_without_a_successor_closes_the_access(self):
        self.scribe_a.term_ids.action_end()
        self.assertFalse(self.user_secretary_a.active)
        self.assertEqual(self.access_secretary_a.state, "closed")

    def test_whoever_configures_creates_a_company_and_its_accesses(self):
        """The first steps of a new installation, with the user of the guide."""
        manager = new_test_user(
            self.env,
            login="manager.test",
            groups="fraternity.group_manager,base.group_erp_manager",
            company_id=self.grand.company_id.id,
        )
        company = self.env["res.company"].with_user(manager).create({"name": "Lamp of the West 78", "street": "Glass Street 7"})
        self.assertEqual(company.env.uid, manager.id)
        self.assertIn(company, manager.company_ids)
        # Its contact is seen from that company, and from no other.
        self.assertTrue(self._as(company.partner_id, manager, all_companies=True).has_access("read"))
        self.assertFalse(self._as(company.partner_id, self.user_secretary_a).has_access("read"))
        with self.assertRaises(AccessError):
            self.env["res.company"].with_user(manager).create({"name": "Another", "partner_id": self.master_b.partner_id.id})
        with self.assertRaises(AccessError):
            self.env["res.company"].with_user(self.user_secretary_a).create({"name": "Another"})

        body = self._create_body("Lamp of the West", "78", self.type_lodge, self.grand, company=company)
        self._as(body, manager, all_companies=True).write(
            {"access_ids": [(0, 0, {"office_id": self.office_secretary.id, "login": "west@example.com"})]}
        )
        self.assertEqual((body.access_ids.state, body.access_ids.term_id.id), ("draft", False))
        term = self._membership(self.scribe_a, self.lodge_a).member_id.term_ids[:1]
        with self.assertRaises(AccessError):
            self._as(body, manager, all_companies=True).write(
                {"access_ids": [(0, 0, {"office_id": self.office_treasurer.id, "login": "t@example.com", "term_id": term.id})]}
            )
        # Neither with "Set as default", for whoever could read the term.
        self.env["ir.default"].set("fraternity.access", "term_id", term.id)
        manager.group_ids |= self.env.ref("fraternity.group_supervisor")
        manager.company_ids |= self.lodge_a.company_id
        self._as(body, manager, all_companies=True).write(
            {"access_ids": [(0, 0, {"office_id": self.office_treasurer.id, "login": "t@example.com"})]}
        )
        self.assertEqual(len(body.access_ids), 2)
        self.assertFalse(body.access_ids.term_id)

    def test_office_requirements(self):
        with self.assertRaises(ValidationError):
            self._install(self.novice_a, self.lodge_a, self.office_presiding)
        with self.assertRaises(ValidationError):
            self._install(self.purser_a, self.lodge_a, self.office_presiding)

    def test_mailbox_of_a_member_is_not_accepted(self):
        with self.assertRaises(ValidationError):
            self._open_access(self.lodge_b, self.office_presiding, self.master_b.email.upper())

    def test_a_user_that_writes_has_one_company(self):
        with self.assertRaises(ValidationError):
            self.user_treasurer_a.company_ids |= self.lodge_b.company_id
        with self.assertRaises(ValidationError):
            new_test_user(
                self.env,
                login="mixed.test",
                groups="fraternity.group_supervisor,fraternity.group_secretary",
                company_id=self.lodge_a.company_id.id,
            )

    def test_supervisor_reads_everything_and_writes_nothing(self):
        Membership = self._as(self.env["fraternity.membership"], self.user_supervisor, True)
        bodies = Membership.search([]).body_id
        self.assertIn(self.lodge_a, bodies)
        self.assertIn(self.lodge_b, bodies)
        for record in (
            self._membership(self.novice_a, self.lodge_a),
            self.novice_a,
            self.novice_a.partner_id,
            self.lodge_a,
            self.novice_a.award_ids[:1],
            self.novice_a.membership_ids.movement_ids[:1],
            self.scribe_a.term_ids,
        ):
            seen = self._as(record, self.user_supervisor, True)
            seen.check_access("read")
            for operation in ("write", "unlink"):
                with self.assertRaises(AccessError, msg=f"{record} {operation}"):
                    seen.check_access(operation)
        # Candidates are opened with a reason, in the Grand Lodge module.
        self.assertFalse(self.env["fraternity.candidate"].with_user(self.user_supervisor).has_access("read"))

    def test_portal_user_has_no_direct_access(self):
        """The pages of the portal choose what they show; the RPC, nothing."""
        user = self._create_portal_user(self.novice_a)
        for model in self.env.registry:
            if model.startswith("fraternity.") and not self.env[model]._abstract:
                self.assertFalse(self.env[model].with_user(user).has_access("read"), model)

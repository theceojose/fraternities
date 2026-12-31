from odoo.exceptions import AccessError
from odoo.tests import tagged

from odoo.addons.fraternity.tests.common import CANARY_FACTORIES
from odoo.addons.fraternity.tests.test_leaks import LeakMixin

# Imported so that their records of lodge B are always in the walk.
from odoo.addons.fraternity_account.tests import common as _account  # noqa: F401
from odoo.addons.fraternity_event.tests import common as _event  # noqa: F401
from odoo.addons.fraternity_library.tests import common as _library  # noqa: F401
from odoo.addons.fraternity_return.tests import common as _return  # noqa: F401

from .common import FraternityGrandCommon


@tagged("post_install", "-at_install", "fraternity_leaks")
class TestGrandLeaks(LeakMixin, FraternityGrandCommon):
    """The walk of the base with the accesses of a superior body."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        for factory in CANARY_FACTORIES:
            factory(cls)
        cls.env.flush_all()
        cls.env.invalidate_all()

    def _assert_no_leaks(self, user, allowed=(), **kwargs):
        leaks = [leak for leak in self._find_leaks(user, **kwargs) if not leak.startswith(tuple(allowed) or "\0")]
        self.assertFalse(leaks, "\n".join([f"{user.login} reads lodge B:", *leaks]))

    def test_lodge_b_finds_its_own(self):
        leaks = self._find_leaks(self.user_secretary_b)
        for model in ("fraternity.access.grant", "fraternity.access.grant.log", "fraternity.diploma", "fraternity.body.export", "fraternity.request", "fraternity.return"):
            self.assertTrue([leak for leak in leaks if leak.startswith(f"{model}(")], model)

    def test_lodge_a(self):
        for user in (self.user_secretary_a, self.user_treasurer_a, self.user_presiding_a):
            self._assert_no_leaks(user)

    def test_the_province_reads_only_its_own(self):
        self._assert_no_leaks(self.user_provincial)
        self._assert_no_leaks(self.user_provincial_supervision, all_companies=True)

    def test_supervision_reads_no_minutes_nor_candidates_without_a_reason(self):
        """It reads the rest of the lodge, and of these, not even the name."""
        leaks = self._find_leaks(self.user_grand_secretary_supervision, all_companies=True)
        self.assertTrue([leak for leak in leaks if leak.startswith("fraternity.membership(")])
        reserved = [leak for leak in leaks if leak.startswith(("fraternity.candidate", "fraternity.minutes"))]
        self.assertFalse(reserved, "\n".join(reserved))

    def test_the_treasurer_of_the_superior_body_reads_no_register(self):
        leaks = self._find_leaks(self.user_grand_treasurer_supervision, all_companies=True)
        for model in ("fraternity.membership(", "fraternity.member(", "fraternity.candidate(", "fraternity.minutes(", "fraternity.access.grant("):
            self.assertFalse([leak for leak in leaks if leak.startswith(model)], model)

    def test_references_and_buttons(self):
        for user in (self.user_provincial, self.user_secretary_a):
            found = self._find_open_references(user)
            self.assertFalse(found, "\n".join([f"{user.login}:", *found]))
            self.assertFalse(self._find_open_buttons(user, self._foreign_records()))
        for user in (self.user_grand_secretary_supervision, self.user_grand_treasurer_supervision, self.user_provincial_supervision):
            self.assertFalse(self._find_open_buttons(user, self._foreign_records()), user.login)

    def test_contact_of_the_superior_body(self):
        """A lodge reads it to pay, and changes nothing in it."""
        partner = self.grand.company_id.partner_id
        account = self.env["res.partner.bank"].create({"acc_number": "TEST0001", "partner_id": partner.id})
        for user in (self.user_treasurer_a, self.user_secretary_a):
            seen = self._as(partner, user)
            self.assertEqual(seen.name, partner.name)
            with self.assertRaises(AccessError):
                seen.write({"name": "Another"})
        with self.assertRaises(AccessError):
            self._as(account, self.user_treasurer_a).write({"acc_number": "TEST0002"})
        with self.assertRaises(AccessError):
            self._as(self.env["res.partner.bank"], self.user_treasurer_a).create({"acc_number": "TEST0003", "partner_id": partner.id})
        self.assertFalse(self._as(self.lodge_b.company_id.partner_id, self.user_treasurer_a).has_access("read"))
        child = self.env["res.partner"].with_company(self.grand.company_id).create({"name": "Desk", "parent_id": partner.id})
        self.assertFalse(self._as(child, self.user_treasurer_a).has_access("read"))
        partner.message_post(body="A note of the superior body")
        self.assertFalse(self._as(partner.message_ids, self.user_secretary_a)._filtered_access("read"))

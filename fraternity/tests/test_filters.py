from odoo.tests import tagged

from .common import FraternityCommon


@tagged("post_install", "-at_install")
class TestFilters(FraternityCommon):
    """The answer of a filter on lines depends only on what the user reads."""

    def test_numbers_of_hidden_lines(self):
        Member = self._as(self.env["fraternity.member"], self.user_secretary_a)
        own = self._membership(self.purser_a, self.lodge_a)
        hidden = self._membership(self.purser_a, self.lodge_b)

        def search(*condition):
            return Member.search([("id", "=", self.purser_a.id), condition])

        self.assertTrue(search("membership_ids", "in", own.ids))
        self.assertTrue(search("membership_ids", "=", own.id))
        self.assertFalse(search("membership_ids", "in", hidden.ids))
        self.assertFalse(search("membership_ids", "=", hidden.id))
        self.assertTrue(search("membership_ids", "not in", hidden.ids))
        self.assertTrue(search("membership_ids", "!=", False))
        self.assertFalse(search("membership_ids", "=", False))
        memberships = self._as(self.env["fraternity.membership"], self.user_secretary_a)
        self.assertFalse(memberships.search([("member_id.membership_ids", "in", hidden.ids)]))
        self.assertTrue(memberships.search([("member_id.membership_ids", "in", own.ids)]))

    def test_lines_that_are_all_hidden_do_not_exist(self):
        award = self.novice_a.award_ids
        self.env["ir.rule"].create(
            {"name": "x", "model_id": self.env["ir.model"]._get_id("fraternity.degree.award"), "domain_force": f"[('id', '!=', {award.id})]"}
        )
        Member = self._as(self.env["fraternity.member"], self.user_secretary_a)
        self.assertFalse(Member.search([("id", "=", self.novice_a.id), ("award_ids", "!=", False)]))
        self.assertTrue(Member.search([("id", "=", self.novice_a.id), ("award_ids", "=", False)]))
        self.assertTrue(Member.search([("id", "=", self.master_a.id), ("award_ids", "!=", False)]))

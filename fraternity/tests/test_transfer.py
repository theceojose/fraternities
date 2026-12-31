from odoo.exceptions import UserError, ValidationError
from odoo.tests import tagged

from .common import FraternityCommon


@tagged("post_install", "-at_install")
class TestTransfer(FraternityCommon):
    def setUp(self):
        super().setUp()
        self.origin = self._membership(self.novice_a, self.lodge_a)
        self.transfer = self._as(self.env["fraternity.transfer"], self.user_secretary_a).create(
            {"membership_id": self.origin.id, "destination_number": "34"}
        )

    def test_member_stays_until_accepted(self):
        there = self._as(self.transfer, self.user_secretary_b)
        self.assertFalse(there.search([("id", "=", there.id)]))  # a draft is only for the origin
        self.transfer.action_request()
        self.assertEqual(self.origin.state, "active")
        self.assertEqual(there.search([("id", "=", there.id)]).member_name, "Diego Norte Gil")
        with self.assertRaises(UserError):
            self.transfer.action_accept()  # the origin does not answer itself
        there.action_accept()
        self.assertEqual(self.origin.state, "ended")
        arrived = self._membership(self.novice_a, self.lodge_b)
        self.assertEqual((arrived.state, arrived.kind, arrived.number), ("active", "principal", "1004"))
        self.assertEqual(arrived.degree_id, self.degree_1)

    def test_refused(self):
        self.transfer.action_request()
        there = self._as(self.transfer, self.user_secretary_b)
        there.write({"answer": "Not now"})
        there.action_refuse()
        self.assertEqual(self.origin.state, "active")

    def test_unknown_destination(self):
        self.transfer.destination_number = "77"
        with self.assertRaises(ValidationError):
            self.transfer.action_request()

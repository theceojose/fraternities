"""Each record rule of the library, for each operation."""

from odoo.tests import tagged

from .common import LibraryCommon

EVERY = ("read", "write", "create", "unlink")


@tagged("post_install", "-at_install")
class TestLibraryWall(LibraryCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.receipts = cls.env["fraternity.document.receipt"]
        cls.summaries = cls.env["fraternity.document.summary"]

    def _of(self, model, document, body=None):
        domain = [("document_id", "=", document.id)] + ([("body_id", "=", body.id)] if body else [])
        return model.search(domain)

    def _assert_reads(self, user, records, expected, message=""):
        self.assertTrue(records, message)
        self.assertEqual(bool(self._allowed(records, user, "read")), expected, f"{user.login}: {records._name} {message}")

    def test_who_reads_a_document_in_each_state(self):
        for_all = self._create_document(self.grand, audience="below")
        self._assert_reads(self.user_secretary_a, for_all, False, "a draft of the superior body")
        self._assert_reads(self.user_grand, for_all, True)
        for_all.action_publish()
        self._assert_reads(self.user_secretary_a, for_all, True, "published")
        for_b = self._create_document(self.grand, audience="chosen", target_body_ids=[(6, 0, self.lodge_b.ids)])
        for_b.action_publish()
        self._assert_reads(self.user_secretary_a, for_b, False, "published for another")
        self._assert_reads(self.user_secretary_b, for_b, True)
        for_all.action_withdraw()
        self._assert_reads(self.user_secretary_a, for_all, False, "withdrawn")
        self._assert_reads(self.user_grand, for_all, True, "withdrawn")

    def test_only_the_own_drafts_change(self):
        draft, published = self._create_document(self.lodge_a), self._create_document(self.lodge_a)
        published.action_publish()
        foreign = self._create_document(self.lodge_b)
        for operation in ("write", "create", "unlink"):
            for document, expected in ((draft, True), (published, False), (foreign, False)):
                self.assertEqual(bool(self._allowed(document, self.user_secretary_a, operation)), expected, operation)

    def test_the_degree_for_each_operation(self):
        document = self._create_document(self.lodge_a, degree_id=self.degree_3.id)
        document.action_publish()
        below = self._create_portal_user(self.novice_a)
        for records in (self._of(self.receipts, document), self._of(self.summaries, document)):
            self.assertTrue(records)
            for operation in EVERY:
                self.assertTrue(self._allowed(records, self.user_secretary_a, operation), f"{records._name} {operation}")
                self.assertFalse(self._allowed(records, below, operation), f"{records._name} {operation}")
        self.assertFalse(self._allowed(document, below, "read"))
        draft = self._create_document(self.lodge_a, degree_id=self.degree_3.id)
        for operation in EVERY:
            self.assertTrue(self._allowed(draft, self.user_secretary_a, operation))
            self.assertFalse(self._allowed(draft, below, operation), operation)

    def test_receipts_name_the_members_only_to_their_body(self):
        document = self._create_document(self.grand, audience="below")
        document.action_publish()
        in_a, in_b = (self._of(self.receipts, document, body) for body in (self.lodge_a, self.lodge_b))
        for operation in EVERY:
            self.assertEqual(self._allowed(in_a, self.user_secretary_a, operation), in_a)
            self.assertFalse(self._allowed(in_b, self.user_secretary_a, operation), operation)
            self.assertFalse(self._allowed(in_a | in_b, self.user_grand, operation), "the publisher does not read names")
        document.action_withdraw()
        for operation in EVERY:
            self.assertFalse(self._allowed(in_a, self.user_secretary_a, operation), f"withdrawn above: {operation}")
        own = self._create_document(self.lodge_a)
        own.action_publish()
        own.action_withdraw()
        self._assert_reads(self.user_secretary_a, self._of(self.receipts, own), True, "withdrawn by the own body")

    def test_the_numbers_of_each_body(self):
        document = self._create_document(self.grand, audience="below")
        document.action_publish()
        in_a, in_b = (self._of(self.summaries, document, body) for body in (self.lodge_a, self.lodge_b))
        for operation in EVERY:
            self.assertEqual(self._allowed(in_a | in_b, self.user_grand, operation), in_a | in_b)
            self.assertEqual(self._allowed(in_a | in_b, self.user_secretary_a, operation), in_a, operation)
        document.action_withdraw()
        for operation in EVERY:
            self.assertFalse(self._allowed(in_a, self.user_secretary_a, operation), f"withdrawn above: {operation}")

    def test_the_receipt_of_a_blocked_member(self):
        document = self._create_document(self.lodge_a)
        document.action_publish()
        receipt = self._receipt(document, self.novice_a)
        self._move(self._membership(self.novice_a, self.lodge_a), "fraternity.movement_type_resignation")
        self.novice_a._block(self.today)
        self.assertTrue(receipt.exists())
        for operation in EVERY:
            self.assertFalse(self._allowed(receipt, self.user_secretary_a, operation), operation)

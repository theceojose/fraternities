from odoo.exceptions import AccessError
from odoo.tests import tagged

from odoo.addons.fraternity.tests.common import CANARY_FACTORIES
from odoo.addons.fraternity.tests.test_leaks import LeakMixin

from .common import LibraryCommon, _create_library_records

WORD = "Zzreservado"


@tagged("post_install", "-at_install")
class TestDegreeLeaks(LeakMixin, LibraryCommon):
    """Below the degree nobody learns that the document exists."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # The office of treasurer passes to somebody with the first degree.
        cls._install(cls.novice_a, cls.lodge_a, cls.office_treasurer, cls.today)
        cls.user_low = cls.access_treasurer_a.user_id
        cls.secret = cls._create_document(
            cls.grand, WORD, audience="below", summary=WORD, degree_id=cls.degree_3.id, needs_ack=True
        )
        cls.secret.action_publish()
        cls.secret_b = cls._create_document(cls.lodge_a, f"{WORD} of the lodge", degree_id=cls.degree_2.id)
        cls.secret_b.action_publish()
        cls.env.flush_all()
        cls.env.invalidate_all()

    def test_the_word_is_found_with_the_degree(self):
        found = self._find_leaks(self.user_secretary_a, WORD)
        for model in ("fraternity.document", "fraternity.document.receipt", "fraternity.document.summary", "ir.attachment"):
            self.assertTrue([leak for leak in found if leak.startswith(f"{model}(")], model)

    def test_nothing_below_the_degree(self):
        self.assertTrue(self.user_low.has_group("fraternity.group_treasurer"))
        self.assertEqual(self.user_low.fraternity_degree_ids, self.degree_1)
        self.assertFalse(self._find_leaks(self.user_low, WORD))
        self.assertFalse(self._find_leaks(self._create_portal_user(self.scribe_b), WORD), "The portal has no direct access")

    def test_no_count_and_no_file_below_the_degree(self):
        self.user_low.group_ids = [(4, self.env.ref("fraternity.group_presiding").id)]
        secrets = self.secret | self.secret_b
        for model in ("fraternity.document", "fraternity.document.receipt", "fraternity.document.summary"):
            records = self._as(self.env[model], self.user_low)
            self.assertEqual(records.search_count([]), 0, model)
            field = "category_id" if model == "fraternity.document" else "body_id"
            self.assertFalse(records._read_group([], [field], ["__count"]), model)
        self.assertFalse(self._as(self.env["fraternity.document"], self.user_low).name_search(WORD))
        attachments = secrets.attachment_ids
        Attachment = self._as(self.env["ir.attachment"], self.user_low)
        for domain in ([("id", "in", attachments.ids)], [("name", "ilike", WORD)], [("res_model", "=", "fraternity.document")]):
            self.assertFalse(Attachment.search(domain))
            self.assertEqual(Attachment.search_count(domain), 0)
        with self.assertRaises(AccessError):
            self._as(attachments, self.user_low).read(["name"])
        for record in (secrets, self._receipt(self.secret)):
            with self.assertRaises(AccessError):
                self._as(record, self.user_low).read(["display_name"])
        for method in ("action_publish", "action_open_receipts", "action_acknowledge"):
            with self.assertRaises(AccessError):
                getattr(self._as(self.secret, self.user_low), method)()

    def test_no_notice_below_the_degree(self):
        """Neither a message nor an activity names it, for anybody."""
        for model in ("mail.message", "mail.activity"):
            field = "body" if model == "mail.message" else "summary"
            self.assertFalse(self.env[model].search([(field, "ilike", WORD)]))
        self.assertFalse(self._receipt(self.secret, self.novice_a))

    def test_the_documents_of_lodge_b_are_in_the_common_leak_test(self):
        self.assertIn(_create_library_records, CANARY_FACTORIES)
        _create_library_records(self)
        self.env.flush_all()
        self.env.invalidate_all()
        found = self._find_leaks(self.user_secretary_b)
        for model in ("fraternity.document", "fraternity.document.receipt", "fraternity.document.summary", "ir.attachment"):
            self.assertTrue([leak for leak in found if leak.startswith(f"{model}(")], model)
        for user in (self.user_secretary_a, self.user_presiding_a, self.user_treasurer_a):
            leaks = self._find_leaks(user)
            # The users of the offices meet in the general channel of Odoo, by
            # the name of the office: that belongs to the base, not to here.
            leaks = [leak for leak in leaks if not leak.startswith("discuss.channel.member(")]
            self.assertFalse(leaks, user.login)

from datetime import date

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import Form, new_test_user, tagged

from odoo.addons.mail.tests.common import MailCase

from .common import LibraryCommon


@tagged("post_install", "-at_install")
class TestDocument(LibraryCommon, MailCase):
    def test_from_the_grand_body_to_two_lodges_and_back(self):
        """Closing test of the phase, with the user of each office."""
        self._create_portal_user(self.novice_a)
        self._create_portal_user(self.master_b)
        document = self._create_document(self.grand, user=self.user_grand, audience="below", needs_ack=True)
        as_a = self._as(self.env["fraternity.document"], self.user_secretary_a)
        self.assertFalse(as_a.search([("id", "=", document.id)]), "A draft is seen by nobody else")

        with self.mock_mail_gateway():
            document.action_publish()
        self.assertEqual(document.state, "published")
        self.assertEqual(document.published_by_id, self.user_grand)
        for user in (self.user_secretary_a, self.user_treasurer_a, self.user_presiding_a, self.user_secretary_b):
            self.assertTrue(self._as(document, user).has_access("read"), user.login)
            self.assertFalse(self._as(document, user).has_access("write"), user.login)
        # Four members in A and three memberships in B.
        self.assertEqual(document.reached_count, 7)
        self.assertEqual(self._receipt(document, self.novice_a).state, "notified")
        self.assertEqual(self._receipt(document, self.scribe_a).state, "pending")

        # The lodge delivers to those without portal, and answers.
        as_a = self._as(document, self.user_secretary_a)
        self.assertEqual(as_a.reached_count, 4)
        self.assertTrue(as_a.can_acknowledge)
        self._as(self._receipt(document, self.scribe_a), self.user_secretary_a).action_read_in_meeting()
        as_a.action_acknowledge()
        as_a.invalidate_recordset(["can_acknowledge"])
        self.assertFalse(as_a.can_acknowledge)
        document._register_member(self.novice_a.partner_id.user_ids, "acknowledged")

        self.env.flush_all()
        self.env.invalidate_all()
        summary = self._as(self.env["fraternity.document.summary"], self.user_grand).search([("document_id", "=", document.id)])
        lines = {line.body_id: line for line in summary}
        self.assertEqual(set(lines), {self.lodge_a, self.lodge_b})
        self.assertTrue(lines[self.lodge_a].body_acknowledged)
        self.assertFalse(lines[self.lodge_b].body_acknowledged)
        self.assertEqual((lines[self.lodge_a].reached_count, lines[self.lodge_a].read_count, lines[self.lodge_a].ack_count), (4, 2, 1))
        self.assertEqual((document.read_count, document.ack_count), (2, 1))
        # The grand secretary gets the numbers and no name; the supervisor, all.
        self.assertFalse(self._as(self.env["fraternity.document.receipt"], self.user_grand).search([("document_id", "=", document.id)]))
        supervised = self._as(self.env["fraternity.document.receipt"], self.user_supervisor, True)
        self.assertEqual(len(supervised.search([("document_id", "=", document.id), ("membership_id", "!=", False)])), 7)

    def test_one_neutral_email_per_person(self):
        self._create_portal_user(self.novice_a)
        self._create_portal_user(self.purser_a)  # member of both lodges
        document = self._create_document(self.grand, "Secret letter", user=self.user_grand, audience="below", degree_id=False)
        self.env["mail.mail"].search([]).unlink()  # the invitations of the officers
        with self.mock_mail_gateway():
            document.action_publish()
            queued = self.env["mail.mail"].search([("state", "=", "outgoing"), ("recipient_ids", "in", self.purser_a.partner_id.ids)])
            self.assertEqual(len(queued), 1, "Queued, not sent inside the click")
            self.assertFalse(queued.model or queued.res_id or queued.attachment_ids)
            self.env["mail.mail"].search([("state", "=", "outgoing")]).send()
        recipients = sorted(address for mail in self._mails for address in mail["email_to"])
        self.assertEqual(len(recipients), len(set(recipients)))
        self.assertEqual(len(recipients), 4, "Two members and the secretaries of two lodges")
        for mail in self._mails:
            for part in ("subject", "body", "body_alternative", "email_from", "reply_to", "headers", "attachments", "message_id"):
                content = str(mail.get(part) or "").lower()
                for word in ("secret letter", "lamp of", "great light", "lighthouse", "sparkbearer", "scribe ·", "fraternity"):
                    self.assertNotIn(word, content, part)
        self.assertEqual(len(self._receipt(document, self.purser_a)), 2, "One receipt in each lodge")

    def test_two_lodges_count_the_same_reading(self):
        user = self._create_portal_user(self.purser_a)
        document = self._create_document(self.grand, audience="below", needs_ack=True)
        document.action_publish()
        document._register_member(user, "read")
        self.assertEqual(self._receipt(document, self.purser_a).mapped("state"), ["read", "read"])
        document._register_member(user, "acknowledged")
        document._register_member(user, "read")
        self.assertEqual(self._receipt(document, self.purser_a).mapped("state"), ["acknowledged"] * 2)
        # By hand it counts only in the lodge that writes it down.
        other = self._create_document(self.grand, audience="below")
        other.action_publish()
        self._as(self._receipt(other, self.purser_a, self.lodge_a), self.user_secretary_a).action_delivered_by_hand()
        self.assertEqual(self._receipt(other, self.purser_a, self.lodge_a).state, "delivered")
        self.assertEqual(self._receipt(other, self.purser_a, self.lodge_b).state, "notified")

    def test_portal_open_in_one_lodge_only(self):
        """The other lodge does not learn it through its receipt."""
        user = self._create_portal_user(self.purser_a, self.lodge_a)
        document = self._create_document(self.grand, audience="below")
        document.action_publish()
        document._register_member(user, "read")
        self.assertEqual(self._receipt(document, self.purser_a, self.lodge_a).state, "read")
        self.assertEqual(self._receipt(document, self.purser_a, self.lodge_b).state, "pending")

    def test_audiences(self):
        province = self._create_body("Small Light", "P1", self.type_grand)
        province.parent_id = self.grand
        lodge_c = self._create_body("Lamp of the East", "56", self.type_lodge, province)

        def companies(**values):
            return self._create_document(self.grand, file=False, summary="x", **values).reader_company_ids

        self.assertEqual(companies(), self.grand.company_id)
        self.assertEqual(companies(audience="below"), (self.grand | province | self.lodge_a | self.lodge_b | lodge_c).company_id)
        self.assertEqual(companies(audience="branch", branch_id=province.id), (province | lodge_c).company_id)
        self.assertEqual(companies(audience="chosen", target_body_ids=[(6, 0, self.lodge_a.ids)]), self.lodge_a.company_id)
        for values in ({"audience": "branch"}, {"audience": "chosen"}):
            with self.assertRaises(ValidationError):
                companies(**values)

    def test_a_lodge_does_not_publish_for_others(self):
        for values in (
            {"audience": "chosen", "target_body_ids": [(6, 0, self.lodge_b.ids)]},
            {"audience": "branch", "branch_id": self.grand.id},
        ):
            with self.assertRaises(ValidationError):
                self._create_document(self.lodge_a, file=False, **values)
        # Nor in the name of another body.
        with self.assertRaises(AccessError):
            self._create_document(self.grand, user=self.user_secretary_a, file=False)
        document = self._create_document(self.lodge_a, user=self.user_secretary_a)
        with self.assertRaises(AccessError):
            document.body_id = self.grand

    def test_who_publishes(self):
        document = self._create_document(self.lodge_a, user=self.user_secretary_a)
        with self.assertRaises(AccessError):
            self._as(document, self.user_treasurer_a).action_publish()
        with self.assertRaises(AccessError):
            self._as(document, self.user_secretary_b).action_publish()
        with self.assertRaises(AccessError):
            document.state = "published"
        self._as(document, self.user_presiding_a).action_publish()
        self.assertEqual(document.state, "published")
        self.assertEqual(document.published_by_id, self.user_presiding_a)
        from_above = self._create_document(self.grand, user=self.user_grand, audience="below")
        from_above.action_publish()
        for action in ("action_withdraw", "action_new_version"):
            with self.assertRaises(AccessError):
                getattr(self._as(from_above, self.user_secretary_a), action)()
        empty = self._create_document(self.lodge_a, user=self.user_secretary_a, file=False)
        with self.assertRaises(UserError):
            empty.action_publish()

    def test_published_is_frozen_with_its_files(self):
        document = self._create_document(self.lodge_a, user=self.user_secretary_a)
        document.action_publish()
        attachment = document.attachment_ids
        for change in (
            lambda: document.write({"name": "Other"}),
            lambda: document.unlink(),
            lambda: attachment.write({"raw": b"other"}),
            lambda: attachment.unlink(),
            lambda: attachment.env["ir.attachment"].create({"name": "x", "raw": b"x", "res_model": document._name, "res_id": document.id}),
        ):
            with self.assertRaises(AccessError):
                change()

    def test_versions(self):
        document = self._create_document(self.lodge_a, user=self.user_secretary_a)
        document.action_publish()
        new = document.browse(document.action_new_version()["res_id"])
        self.assertEqual((new.version, new.state, new.attachment_ids.raw), (2, "draft", document.attachment_ids.raw))
        self.assertNotEqual(new.attachment_ids, document.attachment_ids)
        with self.assertRaises(UserError):
            document.action_new_version()
        new.name = "Letter seven, corrected"
        self.assertEqual(document.state, "published", "The old one stays until the new one is published")
        self._as(new, self.user_presiding_a).action_publish()
        self.assertEqual(document.state, "replaced")
        self.assertEqual(new.version_ids, document)

        above = self._create_document(self.grand, audience="below")
        above.action_publish()
        second = above.browse(above.action_new_version()["res_id"])
        second.action_publish()
        self.assertFalse(self._as(above, self.user_secretary_a).has_access("read"), "Old versions are only for the publisher")
        reader = self._as(second, self.user_secretary_a)
        self.assertTrue(reader.has_access("read"))
        self.assertFalse(reader.version_ids)

    def test_a_lodge_does_not_replace_what_the_superior_body_published(self):
        """With its series as a default, publishing here withdrew it there."""
        above = self._create_document(self.grand, user=self.user_grand, audience="below")
        above.action_publish()
        user = self.user_secretary_a
        [received] = self._rpc(user, "fraternity.document", "read", above.ids, ["series"])
        values = {"name": "x", "body_id": self.lodge_a.id, "category_id": self.category.id, "summary": "x"}
        context = {"default_series": received["series"], "default_version": 7, "default_published_by_id": user.id, "default_state": "published"}
        records = self._rpc(user, "fraternity.document", "create", [values, {**values, "name": "y"}], context=context)
        documents = self.env["fraternity.document"].browse(records)
        self.assertEqual(set(documents.mapped("state")), {"draft"})
        self.assertEqual(documents.mapped("version"), [1, 1])
        self.assertEqual(len(set(documents.mapped("series")) | {above.series}), 3)
        documents[0].sudo().series, documents[0].sudo().version = above.series, 7  # whatever way it came
        self.env.flush_all()
        self._rpc(user, "fraternity.document", "action_publish", records)
        self.assertEqual(above.state, "published")

    def test_withdrawn_is_hidden_from_everybody_else(self):
        document = self._create_document(self.grand, user=self.user_grand, audience="below")
        document.action_publish()
        receipt = self._receipt(document, self.novice_a)
        self.assertTrue(self._as(receipt, self.user_secretary_a).has_access("read"))
        document.action_withdraw()
        self.env.invalidate_all()
        self.assertFalse(self._as(document, self.user_secretary_a).has_access("read"))
        self.assertFalse(self._as(receipt, self.user_secretary_a).has_access("read"))
        self.assertFalse(self._as(self.env["fraternity.document.summary"], self.user_secretary_a).search([]))
        self.assertTrue(document.has_access("read"))

    def test_a_lodge_that_arrives_later_reads_what_was_published(self):
        document = self._create_document(self.grand, audience="below", needs_ack=True)
        document.action_publish()
        lodge = self._create_body("Lamp of the East", "56", self.type_lodge, self.grand)
        member = self._create_member("Zoilo Este Paz", lodge, "3001", (self.degree_1,))
        user = self._create_portal_user(member)
        self.env.flush_all()
        self.assertIn(lodge.company_id, document.reader_company_ids)
        self.assertIn(document, self.env["fraternity.document"].search(document._get_member_domain(user)))
        document._register_member(user, "read")
        self.assertEqual(self._receipt(document, member).state, "read")
        secretary = new_test_user(self.env, login="scribe.c", groups="fraternity.group_secretary", company_id=lodge.company_id.id)
        self._as(document, secretary).action_acknowledge()
        self.assertEqual(self._receipt(document, body=lodge).state, "acknowledged")

    def test_the_secretary_gets_those_who_arrived_later(self):
        document = self._create_document(self.lodge_a, degree_id=self.degree_2.id)
        document.action_publish()
        self.assertFalse(self._receipt(document, self.novice_a))
        self._give_degree(self.novice_a, self.lodge_a, self.degree_2, date(2024, 1, 1))
        action = self._as(document, self.user_secretary_a).action_open_receipts()
        receipts = self._as(self.env["fraternity.document.receipt"], self.user_secretary_a).search(action["domain"])
        self.assertIn(self.novice_a.name, receipts.mapped("member_name"))
        self.assertEqual(len(receipts), 4)

    def test_delivery_only_by_the_own_secretary_and_with_the_degree(self):
        document = self._create_document(self.grand, audience="below", degree_id=self.degree_3.id)
        document.action_publish()
        receipt = self._receipt(document, self.scribe_a)
        for user in (self.user_secretary_b, self.user_treasurer_a, self.user_presiding_a):
            with self.assertRaises(AccessError):
                self._as(receipt, user).action_delivered_by_hand()
        with self.assertRaises(AccessError):
            self._as(receipt, self.user_secretary_a).write({"state": "read"})
        award = self.scribe_a.award_ids.filtered(lambda a: a.degree_id == self.degree_3)
        as_secretary = self._as(self._receipt(document, self.purser_a, self.lodge_a), self.user_secretary_a)
        as_secretary.action_delivered_by_hand()
        # A degree cancelled by mistake afterwards: he may not receive it.
        self._give_degree(self.novice_a, self.lodge_a, self.degree_2, date(2024, 1, 1))
        late = self.env["fraternity.document.receipt"].create(
            {"document_id": document.id, "body_id": self.lodge_a.id, "membership_id": self._membership(self.novice_a, self.lodge_a).id}
        )
        with self.assertRaises(UserError):
            self._as(late, self.user_secretary_a).action_delivered_by_hand()
        self.assertTrue(award)

    def test_officers_only(self):
        user_officer = self._create_portal_user(self.master_a)
        user_member = self._create_portal_user(self.novice_a)
        document = self._create_document(self.grand, audience="below", officers_only=True)
        document.action_publish()
        self.assertEqual(len(document._get_reached_memberships()), 5)
        Document = self.env["fraternity.document"]
        self.assertIn(document, Document.search(Document._get_member_domain(user_officer)))
        self.assertNotIn(document, Document.search(Document._get_member_domain(user_member)))
        self.assertTrue(self._as(document, self.user_treasurer_a).has_access("read"))

    def test_suspended_member_does_not_read(self):
        user = self._create_portal_user(self.novice_a)
        document = self._create_document(self.lodge_a)
        document.action_publish()
        Document = self.env["fraternity.document"]
        self.assertIn(document, Document.search(Document._get_member_domain(user)))
        self._move(self._membership(self.novice_a, self.lodge_a), "fraternity.movement_type_suspension", reason="x")
        self.assertNotIn(document, Document.search(Document._get_member_domain(user)))

    def test_degree_above_ones_own(self):
        scribe = self.scribe_a.award_ids.filtered(lambda a: a.degree_id == self.degree_3)
        scribe.sudo().state = "cancelled"
        self._holders(self.degree_3)
        with self.assertRaises(UserError):
            self._create_document(self.lodge_a, user=self.user_secretary_a, file=False, degree_id=self.degree_3.id)

    def test_files_of_others_are_not_taken(self):
        document = self._create_document(self.lodge_a, user=self.user_secretary_a)
        other = self._create_document(self.lodge_b)
        loose = self.env["ir.attachment"].create({"name": "loose", "raw": b"x"})
        for attachment in (other.attachment_ids, loose):
            with self.assertRaises(AccessError):
                document.write({"attachment_ids": [(4, attachment.id)]})
        file = document.attachment_ids
        document.write({"attachment_ids": [(3, file.id)]})
        self.assertFalse(file.exists(), "A file taken out is not left behind")

    def test_files_never_public(self):
        attachment = self._create_document(self.lodge_a).attachment_ids
        with self.assertRaises(ValidationError):
            attachment.public = True
        with self.assertRaises(ValidationError):
            attachment.generate_access_token()

    def test_form_of_the_secretary(self):
        """The form as the secretary fills it in, with its defaults."""
        for user, body in ((self.user_secretary_a, self.lodge_a), (self.user_grand, self.grand)):
            with Form(self._as(self.env["fraternity.document"], user)) as form:
                form.name = "Typed in"
                form.category_id = self.category
                form.summary = "Text"
                if body == self.grand:
                    form.audience = "chosen"
                    form.target_body_ids.add(self.lodge_a)
            document = form.save()
            self.assertEqual(document.body_id, body)
            document.action_publish()
        self.assertEqual(Form(self._as(document, self.user_secretary_a)).name, "Typed in")

    def test_blocked_member_leaves_no_receipt(self):
        document = self._create_document(self.lodge_a)
        document.action_publish()
        receipt = self._receipt(document, self.novice_a)
        self._move(self._membership(self.novice_a, self.lodge_a), "fraternity.movement_type_resignation")
        self.novice_a._block(self.today)
        self.env.flush_all()
        self.assertFalse(self._as(receipt, self.user_secretary_a).has_access("read"))
        self.assertEqual(self._as(document, self.user_secretary_a).reached_count, 3)
        self.novice_a._purge()
        self.assertFalse(receipt.exists())


@tagged("post_install", "-at_install")
class TestSpanish(LibraryCommon):
    def test_the_labels_are_translated(self):
        self.env["res.lang"]._activate_lang("es_ES")
        self.env["ir.module.module"].search([("name", "=", "fraternity_library")])._update_translations(["es_ES"])
        Document = self.env["fraternity.document"].with_context(lang="es_ES")
        self.assertEqual(Document.fields_get(["degree_id"])["degree_id"]["string"], "Grado mínimo")
        self.assertEqual(self.category.with_context(lang="es_ES").name, "Circular")
        self.assertIn("Quién lo recibe", Document.get_view(view_type="form")["arch"])

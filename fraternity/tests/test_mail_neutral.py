from odoo.tests import tagged

from odoo.addons.mail.tests.common import MailCase

from .common import CANARY, FraternityCommon


@tagged("post_install", "-at_install")
class TestNeutralMail(FraternityCommon, MailCase):
    """No email that leaves names the lodge, the order or the degree."""

    def _reserved(self):
        return (
            "Lamp of the North",
            "Order of the Lighthouse",
            "Lightkeeper",
            "Sparkbearer",
            "Great Light of Testland",
            CANARY,
            "fraternity",
        )

    def _assert_neutral(self):
        self.assertTrue(self._mails, "No email was sent")
        for mail in self._mails:
            for part in ("subject", "body", "body_alternative", "email_from", "email_to", "email_cc", "reply_to", "references", "headers", "attachments"):
                # The links carry the name of the database: the guide asks for a neutral one.
                content = str(mail.get(part) or "").lower().replace(self.env.cr.dbname.lower(), "")
                for word in self._reserved():
                    self.assertNotIn(word.lower(), content, f"{part}: {content[:300]}")

    def test_message_in_a_membership(self):
        membership = self._membership(self.novice_a, self.lodge_a)
        with self.mock_mail_gateway():
            self._as(membership, self.user_secretary_a).message_post(
                body="Come to the Lamp of the North to become a Lightkeeper",
                subject="Lamp of the North",
                partner_ids=self.novice_a.partner_id.ids,
                message_type="comment",
                subtype_xmlid="mail.mt_comment",
                attachments=[("Lamp of the North.txt", b"x")],
            )
            self.env.flush_all()
        self._assert_neutral()

    def test_invitation_and_password_reset(self):
        user = self._create_portal_user(self.master_a)
        with self.mock_mail_gateway():
            user.with_context(no_reset_password=False).action_reset_password()
            self.user_secretary_a.with_context(create_user=True, no_reset_password=False).action_reset_password()
            user.with_context(create_user=True, no_reset_password=False).action_reset_password()
        self._assert_neutral()

    def test_message_from_another_model(self):
        with self.mock_mail_gateway():
            self.env["mail.mail"].create(
                {
                    "subject": "Lamp of the North n.º 12: fees",
                    "body_html": "<p>Dear Lightkeeper of the <b>Lamp of the North</b></p>",
                    "email_from": '"Lamp of the North 12" <office@example.com>',
                    "recipient_ids": [(4, self.master_a.partner_id.id)],
                    "attachment_ids": [(0, 0, {"name": "Lamp of the North.pdf", "raw": b"x"})],
                }
            ).send()
        self._assert_neutral()

    def test_contact_details_of_the_body(self):
        """Odoo writes them in the footer of its emails and in the invitation."""
        details = {"email": "desk@northlamp.example.com", "website": "https://northlamp.example.com", "phone": "+34 600 000 012"}
        self.lodge_a.company_id.write(details)
        with self.mock_mail_gateway():
            self.user_secretary_a.with_context(create_user=True, no_reset_password=False).action_reset_password()
            self.novice_a.partner_id.sudo().message_post(
                body="Hello", partner_ids=self.novice_a.partner_id.ids, message_type="comment", subtype_xmlid="mail.mt_comment"
            )
            self.env.flush_all()
        self._assert_neutral()
        for mail in self._mails:
            for word in ("northlamp", "600 000 012"):
                self.assertNotIn(word, f"{mail['body']} {mail.get('body_alternative')}")

    def test_names_in_the_addresses(self):
        """The name of an office is in "To", and its mailbox may be called like it."""
        server = self.env["ir.mail_server"]
        self.env["fraternity.office"].search([], limit=1).name = "Scribe"
        message = server._build_email__(
            '"Scribe · Lamp of the North" <scribe@example.com>',
            ['"Scribe · Lamp of the North n.º 12" <scribe@example.com>', "scribe.north@example.com"],
            "Notice",
            "<p>Sign in as scribe@example.com, Scribe</p><a href='https://example.com/web?login=scribe%40example.com'>x</a>",
            email_cc=['"Lamp of the North" <lamp@example.com>'],
            reply_to='"Lamp of the North" <scribe@example.com>',
            subtype="html",
        )
        self.assertEqual(message["From"], "Administración <scribe@example.com>")
        for header in ("To", "Cc", "Reply-To"):
            self.assertNotIn("Lamp of", message[header])
            self.assertNotIn("Scribe", message[header])
        self.assertIn("<scribe@example.com>", message["To"])
        self.assertIn("scribe.north@example.com", message["To"])
        body = message.get_body(("html",)).get_content()
        self.assertIn("scribe@example.com", body)
        self.assertIn("login=scribe%40example.com", body)
        self.assertNotIn("Scribe", body)

    def test_nobody_learns_who_else_receives_it(self):
        """Odoo writes in "To" the other people that a message notifies."""
        membership = self._membership(self.novice_a, self.lodge_a)
        partners = (self.novice_a | self.master_a).partner_id
        with self.mock_mail_gateway():
            self._as(membership, self.user_secretary_a).message_post(
                body="Hello", partner_ids=partners.ids, message_type="comment", subtype_xmlid="mail.mt_comment"
            )
            self.env.flush_all()
        self.assertEqual(len(self._mails), 2)
        for mail in self._mails:
            self.assertNotIn("X-Msg-To-Add", mail["headers"])

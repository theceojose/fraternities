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
            for part in ("subject", "body", "body_alternative", "email_from", "reply_to", "references", "headers", "attachments"):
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

from datetime import timedelta

from odoo.tests import tagged

from odoo.addons.mail.tests.common import MailCase

from .common import SECRET, FraternityEventCommon


@tagged("post_install", "-at_install")
class TestMeetingMail(FraternityEventCommon, MailCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["mail.mail"].search([]).unlink()  # invitations of the users

    def _assert_neutral(self, count=None):
        self.env.flush_all()
        self.env["mail.mail"].sudo().search([("state", "=", "outgoing")]).send()
        self.assertTrue(self._mails, "No email was sent")
        if count is not None:
            self.assertEqual(len(self._mails), count)
        words = ("Lamp", "North", "Lighthouse", "Lightkeeper", "Sparkbearer", "evening", "fraternity", "Quay", "Work", SECRET)
        for mail in self._mails:
            for part in ("subject", "body", "body_alternative", "email_from", "reply_to", "references", "headers", "attachments"):
                content = str(mail.get(part) or "").lower()
                for word in words:
                    self.assertNotIn(word.lower(), content, f"{part}: {content[:300]}")

    def _summoned(self):
        for member in (self.master_a, self.novice_a):
            self._create_portal_user(member, self.lodge_a)
        meeting = self._meeting(5, parts=[("Reading", None), (f"{SECRET} Work", self.degree_3)], meeting_place="Quay 5")
        meeting.action_summon()
        return meeting

    def test_summons_change_and_cancellation(self):
        with self.mock_mail_gateway():
            meeting = self._summoned()
            self._assert_neutral(count=2)
        self.assertEqual(sorted(mail["email_to"][0] for mail in self._mails), sorted(
            (self.master_a | self.novice_a).mapped("partner_id.email_formatted")))
        self.assertEqual(self._registration(meeting, self.master_a).notice, "email")
        self.assertEqual(self._registration(meeting, self.scribe_a).notice, "hand", "He has no access: tell him")
        with self.mock_mail_gateway():
            meeting.write({"date_begin": meeting.date_begin + timedelta(days=1), "date_end": meeting.date_end + timedelta(days=1)})
            self._assert_neutral(count=2)
        with self.mock_mail_gateway():
            meeting.action_cancel_meeting()
            self._assert_neutral(count=2)

    def test_templates_and_messages_of_the_application(self):
        meeting = self._summoned()
        registration = self._registration(meeting, self.master_a)
        with self.mock_mail_gateway():
            for xmlid in ("event.event_subscription", "event.event_reminder", "event.event_registration_mail_template_badge"):
                self.env.ref(xmlid).send_mail(registration.id, force_send=True, email_values={"email_to": "someone@example.com"})
            for record in (meeting.sudo(), registration.sudo()):
                record.message_post(
                    body=f"{SECRET} Work at the Lamp",
                    subject=meeting.name,
                    partner_ids=self.master_a.partner_id.ids,
                    subtype_xmlid="mail.mt_comment",
                    attachments=[("Lamp.txt", b"x")],
                )
            self._assert_neutral()

    def test_events_that_are_not_meetings(self):
        event = self.env["event.event"].create({"name": "Open day", "date_begin": "2030-01-01", "date_end": "2030-01-02"})
        mail = self.env["mail.mail"].create({"model": "event.event", "res_id": event.id, "subject": "Open day", "email_to": "a@example.com"})
        self.assertFalse(mail._fraternity_is_reserved())
        mail.res_id = self._meeting(5).id
        self.assertTrue(mail._fraternity_is_reserved())

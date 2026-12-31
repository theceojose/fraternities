from datetime import date

from odoo.tests import tagged
from odoo.tools import mute_logger

from odoo.addons.mail.tests.common import MailCase

from .common import FraternityAccountCommon


@tagged("post_install", "-at_install")
class TestMail(MailCase, FraternityAccountCommon):
    """What leaves by email or reaches the bank names neither lodge nor order."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.lodge_a.company_id.write({"email": "secretaria@lampofthenorth.example.com", "website": "https://lampofthenorth.example.com"})

    def _assert_neutral(self, *texts):
        for text in texts:
            for word in (self.lodge_a.name, self.lodge_a.company_id.name, self.order.name, self.degree_1.name, "lampofthenorth"):
                self.assertNotIn(word.lower(), str(text or "").lower())

    def test_reminder(self):
        self._issue(self.user_treasurer_a, date(2026, 1, 1), date(2026, 1, 31))
        self._pay(self._charges(self._membership(self.master_a, self.lodge_a)).move_id, 25.0)
        memberships = self._as(self.lodge_a.membership_ids, self.user_treasurer_a)
        queue = self.env.ref("mail.ir_cron_mail_scheduler_action")
        waiting = [("cron_id", "=", queue.id)]
        before = self.env["ir.cron.trigger"].search_count(waiting)
        with self.mock_mail_gateway():
            memberships.action_send_dues_reminder()
            self._new_mails.send()
        self.assertGreater(self.env["ir.cron.trigger"].search_count(waiting), before, "They leave now, not within the hour")
        self.assertEqual(len(self._mails), 3, "Whoever has paid gets none")
        for mail in self._mails:
            self._assert_neutral(mail["subject"], mail["body"], mail["email_from"], mail["reply_to"])
            self.assertIn("/my/invoices", mail["body"])
            self.assertFalse(mail["attachments"])
        with self.mock_mail_gateway():
            memberships.action_send_dues_reminder()
        self.assertFalse(self._new_mails, "One at most in the days set")
        self._membership(self.novice_a, self.lodge_a).sudo().dues_reminded_on = date(2020, 1, 1)
        with self.mock_mail_gateway():
            self.treasury_a.reminder_auto = True
            self.treasury_a._follow_up()
        self.assertEqual(self._new_mails.recipient_ids, self.novice_a.partner_id)

    @mute_logger("odoo.addons.account.models.account_move_send")
    def test_invoice_by_email(self):
        run = self._issue(self.user_treasurer_a, date(2026, 1, 1), date(2026, 1, 31))
        move = self._as(run.charge_ids.move_id.filtered(lambda m: m.partner_id == self.novice_a.partner_id), self.user_treasurer_a)
        with self.mock_mail_gateway():
            wizard = move.env["account.move.send.wizard"].with_context(active_model="account.move", active_ids=move.ids).create(
                {"sending_methods": ["email"]}
            )
            self._assert_neutral(wizard.subject, wizard.body)
            wizard.action_send_and_print()
        self.assertTrue(self._mails, "No email was sent")
        for mail in self._mails:
            self._assert_neutral(mail["subject"], mail["body"], mail["email_from"], mail["reply_to"])
            self.assertFalse(mail["attachments"], "The printed invoice has the name of the lodge")

    def test_payment_receipt(self):
        run = self._issue(self.user_treasurer_a, date(2026, 1, 1), date(2026, 1, 31))
        payment = self._pay(run.charge_ids[0].move_id, 25.0, self.user_treasurer_a)
        action = self.env.ref("account.account_send_payment_receipt_by_email_action")
        self.assertIn(str(self.env.ref("fraternity_account.mail_template_receipt").id), str(action.context))
        with self.mock_mail_gateway():
            payment.message_post_with_source(self.env.ref("fraternity_account.mail_template_receipt"), message_type="comment", partner_ids=payment.partner_id.ids)
        self.assertTrue(self._mails, "No email was sent")
        for mail in self._mails:
            self._assert_neutral(mail["subject"], mail["body"], mail["email_from"], mail["reply_to"])

    def test_bank_reference(self):
        run = self._issue(self.user_treasurer_a, date(2026, 1, 1), date(2026, 1, 31))
        move = run.charge_ids[0].move_id
        self._assert_neutral(move.payment_reference, move.name)
        payment = self._pay(move, 25.0, self.user_treasurer_a)
        self._assert_neutral(payment.memo, payment.payment_reference)
        self._assert_neutral(self.lodge_a.company_id.get_next_batch_payment_communication())
        with self.assertRaises(Exception):
            run.charge_ids[1].move_id.payment_reference = f"Dues {self.lodge_a.name}"

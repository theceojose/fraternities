from email.utils import formataddr

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError


class EventRegistration(models.Model):
    """A member in a meeting, or a visitor written down at the door.

    It keeps neither the contact nor the email of the member, so the emails
    and the tickets of the event application have nobody to go to.
    """

    _inherit = "event.registration"

    body_id = fields.Many2one(related="event_id.body_id", store=True, index=True)
    meeting_state = fields.Selection(related="event_id.meeting_state")
    meeting_date = fields.Date(related="event_id.meeting_date", store=True)
    membership_id = fields.Many2one(
        "fraternity.membership",
        string="Member",
        ondelete="restrict",
        index=True,
        domain="[('body_id', '=', body_id), ('can_attend', '=', True)]",
    )
    answer = fields.Selection(
        [("none", "No answer"), ("attend", "Will attend"), ("excuse", "Excused")], required=True, default="none", copy=False
    )
    answered_on = fields.Datetime(readonly=True, copy=False)
    excuse = fields.Char(string="Reason", copy=False, size=300)
    dinner = fields.Boolean(string="Stays for Dinner", copy=False)
    notice = fields.Selection(
        [("email", "By email"), ("hand", "Tell in person")],
        readonly=True,
        copy=False,
        help="Who has no portal access or no email receives no notice: print the summons.",
    )
    is_visitor = fields.Boolean(string="Visitor")
    visitor_body = fields.Char(string="Comes From", help="Name of the body of the visitor.")
    visitor_number = fields.Char(string="Visitor's Number")
    visitor_checked = fields.Boolean(string="Credentials Checked")
    result = fields.Selection(
        [("present", "Present"), ("excused", "Excused"), ("absent", "Absent"), ("pending", "Pending")],
        compute="_compute_result",
        store=True,
    )

    _membership_uniq = models.Constraint("UNIQUE(event_id, membership_id)", "This member is already in the list.")

    @api.depends("state", "answer", "event_id.meeting_state")
    def _compute_result(self):
        for registration in self:
            if registration.state == "done":
                registration.result = "present"
            elif registration.answer == "excuse":
                registration.result = "excused"
            else:
                registration.result = "absent" if registration.event_id.meeting_state == "held" else "pending"

    @api.constrains("event_id", "membership_id", "is_visitor")
    def _check_meeting(self):
        for registration in self.filtered("membership_id"):
            if registration.is_visitor:
                raise ValidationError(_("A member of the body is not a visitor."))
            if registration.membership_id.sudo().body_id != registration.event_id.body_id:
                raise ValidationError(_("The member and the meeting are of different bodies."))

    @api.model_create_multi
    def create(self, vals_list):
        # sudo: only to know whether it is a meeting; the rules check the rest.
        events = self.env["event.event"].sudo()
        prepared = []
        for vals in vals_list:
            event_id = vals.get("event_id") or self.env.context.get("default_event_id")
            if event_id and events.browse(event_id).body_id:
                vals = {key: value for key, value in vals.items() if key != "company_id"}
                vals.update(partner_id=False, email=False, phone=False, company_name=False, utm_campaign_id=False, utm_source_id=False, utm_medium_id=False)
                if vals.get("membership_id"):
                    membership = self.env["fraternity.membership"].browse(vals["membership_id"])
                    vals.update(name=membership.member_name, is_visitor=False)
                elif vals.get("is_visitor", self.env.context.get("default_is_visitor")):
                    vals.setdefault("state", "done")  # written down at the door
                else:
                    raise UserError(_("Choose a member of the body, or write down a visitor."))
            prepared.append(vals)
        registrations = super().create(prepared)
        registrations._check_not_closed()
        return registrations

    def write(self, vals):
        of_meetings = self.filtered("body_id")
        others = self - of_meetings
        result = super(EventRegistration, others).write(vals) if others else True
        if of_meetings:
            if not self.env.su and {"event_id", "membership_id"} & vals.keys():
                raise UserError(_("Remove the line and add the right one."))
            if {"state", "answer", "active"} & vals.keys():
                of_meetings._check_not_closed()
            vals = {key: value for key, value in vals.items() if key not in ("company_id", "partner_id", "email", "phone")}
            if "answer" in vals:
                vals["answered_on"] = fields.Datetime.now() if vals["answer"] != "none" else False
            super(EventRegistration, of_meetings).write(vals)
        return result

    def _check_not_closed(self):
        """The minutes say how many attended."""
        if not self.env.su and self.filtered(lambda r: r.body_id and r.meeting_state in ("held", "cancelled")):
            raise UserError(_("The attendance is closed: press “Correct Attendance” in the meeting first."))

    @api.ondelete(at_uninstall=False)
    def _unlink_except_held(self):
        if self.filtered(lambda r: r.body_id and r.meeting_state in ("held", "cancelled")):
            raise UserError(_("The attendance of a meeting already held is not deleted."))

    def action_set_undone(self):
        self.write({"state": "open", "date_closed": False})

    # Notice ----------------------------------------------------------------

    def _get_portal_user(self):
        """User of the member with access to this body, if any."""
        self.ensure_one()
        users = self.sudo().membership_id.member_id.partner_id.user_ids
        return users.filtered(lambda user: user.share and self.event_id.company_id in user.company_ids)[:1]

    def _send_neutral_notice(self):
        """Email that only says that there is something to read."""
        neutral = self.env["ir.config_parameter"].sudo().get_param("fraternity.neutral_name") or _("Administration")
        mails = []
        for registration in self.filtered(lambda r: r.membership_id and r.state != "cancel"):
            user = registration._get_portal_user()
            registration.notice = "email" if user.email else "hand"
            if not user.email:
                continue
            sender = registration.event_id.company_id.email or self.env.user.email_normalized
            text = self.env["mail.mail"].with_context(lang=user.lang)._fraternity_neutral_notice()
            values = {"subject": text["subject"], "body_html": text["body"], "recipient_ids": [(4, user.partner_id.id)], "auto_delete": True}
            if sender:
                values["email_from"] = formataddr((neutral, sender))
            mails.append(values)
        # sudo: an officer cannot write emails by hand; this text is fixed.
        self.env["mail.mail"].sudo().create(mails)
        if mails:
            self.env.ref("mail.ir_cron_mail_scheduler_action").sudo()._trigger()

    def _get_printed_agenda(self):
        """For the paper: also limited to what the user who prints may read."""
        self.ensure_one()
        parts = self.env["fraternity.meeting.part"].search([("event_id", "=", self.event_id.id)])
        return self.event_id._get_agenda(self.membership_id, parts)

    # Portal ----------------------------------------------------------------

    def _portal_answer(self, answer, excuse=False, dinner=False):
        """Answer of the member. The page has checked that it is his own."""
        self.ensure_one()
        if not self._can_answer():
            raise UserError(_("The time to answer is over: write to the secretary."))
        coming = answer == "attend"
        self.write(
            {
                "answer": "attend" if coming else "excuse",
                "excuse": False if coming else (excuse or "").strip()[:300],
                "dinner": bool(coming and dinner and self.event_id.has_dinner),
            }
        )

    def _can_answer(self):
        self.ensure_one()
        event = self.event_id
        return bool(
            event.meeting_state == "summoned"
            and self.state == "open"
            and self.membership_id.can_attend
            and event.date_begin > fields.Datetime.now()
            and (not event.answer_deadline or event.answer_deadline >= fields.Date.context_today(event._set_tz_context()))
        )

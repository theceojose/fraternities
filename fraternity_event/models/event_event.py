from datetime import timedelta

import pytz

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.fields import Domain
from odoo.tools import format_date

from odoo.addons.fraternity.models.base_guard import REFERENCE_MODELS

# Their names say when a body meets and who attends.
REFERENCE_MODELS.update({"event.event", "event.registration"})

# What the event application would tell in public, or fill in from a template.
EMPTY_ON_MEETINGS = ("organizer_id", "address_id", "description", "event_url", "event_type_id", "ticket_instructions")
# The system writes these on a meeting, whatever the user sends.
IMPOSED_ON_MEETINGS = {"name", "company_id", *EMPTY_ON_MEETINGS}


class EventEvent(models.Model):
    """A meeting of a body is an event with ``body_id``.

    The degree is in each part of the agenda and not here, because a meeting
    opens in the first degree and may move to another. So everything in this
    record can be read by any member of the body: the name is always the type
    and the date, and nobody types it.
    """

    _inherit = "event.event"

    body_id = fields.Many2one(
        "fraternity.body",
        string="Body",
        ondelete="restrict",
        index=True,
        copy=True,
        default=lambda self: self._default_body_id(),
        domain=lambda self: [("company_id", "in", self.env.companies.ids)],
    )
    order_id = fields.Many2one(related="body_id.order_id", string="Order")
    meeting_type_id = fields.Many2one("fraternity.meeting.type", ondelete="restrict", domain="[('order_id', '=', order_id)]")
    meeting_state = fields.Selection(
        [("draft", "In preparation"), ("summoned", "Summoned"), ("held", "Held"), ("cancelled", "Cancelled")],
        string="Meeting Status",
        default="draft",
        required=True,
        readonly=True,
        copy=False,
        index=True,
    )
    meeting_date = fields.Date(
        string="Meeting Day", compute="_compute_meeting_date", store=True, index=True, help="In the time zone of the meeting."
    )
    meeting_place = fields.Char(string="Place", compute="_compute_meeting_place", store=True, readonly=False, precompute=True)
    summoned_on = fields.Datetime(string="Summons Sent On", readonly=True, copy=False)
    answer_deadline = fields.Date(string="Answer Before", copy=False, help="Last day to answer in the portal.")
    has_dinner = fields.Boolean(string="With Dinner", help="The portal asks who stays for dinner.")
    part_ids = fields.One2many("fraternity.meeting.part", "event_id", string="Agenda", copy=True)
    member_registration_ids = fields.One2many(
        "event.registration", "event_id", string="Members Summoned", domain=[("is_visitor", "=", False)]
    )
    visitor_registration_ids = fields.One2many(
        "event.registration", "event_id", string="Visitors", domain=[("is_visitor", "=", True)]
    )
    minutes_ids = fields.One2many(
        "fraternity.minutes", "event_id", string="Minutes", groups="fraternity.group_secretary,fraternity.group_presiding"
    )
    short_notice = fields.Boolean(compute="_compute_short_notice")
    summoned_count = fields.Integer(string="Summoned", compute="_compute_meeting_counts")
    coming_count = fields.Integer(string="Coming", compute="_compute_meeting_counts")
    excused_count = fields.Integer(string="Excused", compute="_compute_meeting_counts")
    present_count = fields.Integer(string="Members Present", compute="_compute_meeting_counts")
    visitor_count = fields.Integer(string="Visitors Present", compute="_compute_meeting_counts")
    dinner_count = fields.Integer(string="For Dinner", compute="_compute_meeting_counts")
    quorum = fields.Integer(compute="_compute_meeting_counts", help="Members that the type of body asks for.")
    quorum_reached = fields.Boolean(compute="_compute_meeting_counts")

    # Defaults and computed fields ------------------------------------------

    @api.model
    def _default_body_id(self):
        # The context only fills in the form: the access rules do not look at it.
        if not self.env.context.get("fraternity_meeting"):
            return False
        return self.env["fraternity.body"].search([("company_id", "=", self.env.company.id)], limit=1)

    @api.model
    def default_get(self, fields_list):
        result = super().default_get(fields_list)
        if self.env.context.get("fraternity_meeting") and result.get("date_begin") and "date_end" in fields_list:
            result["date_end"] = fields.Datetime.to_datetime(result["date_begin"]) + timedelta(hours=2)
        return result

    @api.depends("date_begin", "date_tz")
    def _compute_meeting_date(self):
        for event in self:
            zone = pytz.timezone(event.date_tz or "UTC")
            event.meeting_date = event.date_begin and pytz.utc.localize(event.date_begin).astimezone(zone).date()

    @api.depends("body_id")
    def _compute_meeting_place(self):
        for event in self:
            event.meeting_place = event.meeting_place or event.body_id.meeting_place

    @api.depends("meeting_date", "meeting_type_id.notice_days", "summoned_on", "meeting_state")
    def _compute_short_notice(self):
        for event in self:
            days = event.meeting_type_id.notice_days
            sent = event.summoned_on and event.summoned_on.date() or fields.Date.context_today(event)
            event.short_notice = bool(
                days and event.meeting_date and event.meeting_state in ("draft", "summoned") and (event.meeting_date - sent).days < days
            )

    @api.depends("registration_ids.state", "registration_ids.answer", "registration_ids.dinner", "registration_ids.is_visitor")
    def _compute_meeting_counts(self):
        counts = {}
        for event, visitor, state, answer, dinner, count in self.env["event.registration"]._read_group(
            [("event_id", "in", self.ids)], ["event_id", "is_visitor", "state", "answer", "dinner"], ["__count"]
        ):
            values = counts.setdefault(event.id, dict.fromkeys(("summoned", "coming", "excused", "present", "visitor", "dinner"), 0))
            if visitor:
                values["visitor"] += count if state == "done" else 0
            else:
                values["summoned"] += count
                values["coming"] += count if answer == "attend" else 0
                values["excused"] += count if answer == "excuse" else 0
                values["present"] += count if state == "done" else 0
            values["dinner"] += count if dinner and answer != "excuse" else 0
        for event in self:
            values = counts.get(event._origin.id, {})
            event.summoned_count = values.get("summoned", 0)
            event.coming_count = values.get("coming", 0)
            event.excused_count = values.get("excused", 0)
            event.present_count = values.get("present", 0)
            event.visitor_count = values.get("visitor", 0)
            event.dinner_count = values.get("dinner", 0)
            event.quorum = event.body_id.type_id.quorum if event.meeting_type_id.needs_quorum else 0
            event.quorum_reached = event.present_count >= event.quorum

    # The emails, tickets and questions of the application stay out of meetings.

    @api.depends("body_id")
    def _compute_event_mail_ids(self):
        meetings = self.filtered("body_id")
        meetings.event_mail_ids = False
        super(EventEvent, self - meetings)._compute_event_mail_ids()

    @api.depends("body_id")
    def _compute_question_ids(self):
        meetings = self.filtered("body_id")
        meetings.question_ids = False
        super(EventEvent, self - meetings)._compute_question_ids()

    def _get_external_description(self):
        return "" if self.body_id else super()._get_external_description()

    def _get_ics_file(self, slot=False):
        """A calendar file is opened outside: it keeps the time and no more."""
        result = super(EventEvent, self.filtered(lambda event: not event.body_id))._get_ics_file(slot=slot)
        neutral = self.env["ir.config_parameter"].sudo().get_param("fraternity.neutral_name") or _("Administration")
        for meeting in self.filtered("body_id"):
            copy = self.new({"name": neutral, "date_begin": meeting.date_begin, "date_end": meeting.date_end, "date_tz": meeting.date_tz})
            copy.update({"address_id": False, "description": False, "event_url": False})
            result.update(dict.fromkeys(meeting.ids, *super(EventEvent, copy)._get_ics_file().values()))
        return result

    # Checks ----------------------------------------------------------------

    @api.constrains("body_id", "meeting_type_id")
    def _check_meeting_type(self):
        for event in self.filtered("body_id"):
            if not event.meeting_type_id:
                raise ValidationError(_("Choose the type of meeting."))
            if event.meeting_type_id.order_id != event.body_id.order_id:
                raise ValidationError(_("The type of meeting belongs to another order."))

    @api.constrains("answer_deadline", "date_begin")
    def _check_answer_deadline(self):
        for event in self.filtered("answer_deadline"):
            if event.answer_deadline > event.meeting_date:
                raise ValidationError(_("The last day to answer cannot be after the meeting."))

    _meeting_protected_fields = {"meeting_state", "summoned_on"}
    _meeting_frozen_fields = {"date_begin", "date_end", "date_tz", "meeting_type_id", "meeting_place"}

    def _check_meeting_protected(self, vals):
        if not self.env.su and self._meeting_protected_fields & vals.keys():
            raise AccessError(_("The status of a meeting changes with its buttons."))

    # CRUD ------------------------------------------------------------------

    @api.model_create_multi
    def create(self, vals_list):
        prepared = []
        for vals in vals_list:
            self._check_meeting_protected(vals)
            vals = dict(vals)
            if "body_id" not in vals and self.env.context.get("fraternity_meeting"):
                vals["body_id"] = self._default_body_id().id
            if vals.get("body_id"):
                # sudo: only to know the company, which the create rule then checks.
                body = self.env["fraternity.body"].sudo().browse(vals["body_id"])
                vals.update(dict.fromkeys(EMPTY_ON_MEETINGS, False), company_id=body.company_id.id, name=_("Meeting"))
                if vals.get("date_begin") and not vals.get("date_end"):
                    vals["date_end"] = fields.Datetime.to_datetime(vals["date_begin"]) + timedelta(hours=2)
            prepared.append(vals)
        events = super().create(self._with_protected_defaults(prepared, self._meeting_protected_fields))
        events.filtered("body_id")._set_meeting_name()
        return events

    def write(self, vals):
        self._check_meeting_protected(vals)
        if "body_id" in vals and self.filtered(lambda event: event.body_id.id != vals["body_id"]):
            raise UserError(_("A meeting does not move to another body: create it there."))
        meetings = self.filtered("body_id")
        if not self.env.su and self._meeting_frozen_fields & vals.keys():
            if meetings.filtered(lambda m: m.meeting_state in ("held", "cancelled")):
                raise UserError(_("The day, the type and the place of a meeting already held do not change."))
        others = self - meetings
        result = super(EventEvent, others).write(vals) if others else True
        if meetings:
            before = {meeting: (meeting.date_begin, meeting.meeting_place) for meeting in meetings}
            # The deadline that is the day of the meeting moves with it.
            same_day = meetings.browse()
            if {"date_begin", "date_tz"} & vals.keys() and "answer_deadline" not in vals:
                same_day = meetings.filtered(lambda m: m.answer_deadline and m.answer_deadline == m.meeting_date)
                super(EventEvent, same_day).write({"answer_deadline": False})
            super(EventEvent, meetings).write({key: value for key, value in vals.items() if key not in IMPOSED_ON_MEETINGS})
            if {"meeting_type_id", "date_begin", "date_tz"} & vals.keys():
                meetings._set_meeting_name()
            for meeting in same_day:
                super(EventEvent, meeting).write({"answer_deadline": meeting.meeting_date})
            changed = meetings.filtered(
                lambda m: m.meeting_state == "summoned" and before[m] != (m.date_begin, m.meeting_place)
            )
            changed._notify_change()
        return result

    def _set_meeting_name(self):
        """Type and date in each language. It must not say a degree."""
        for meeting in self:
            for lang, _label in self.env["res.lang"].get_installed():
                name = meeting.meeting_type_id.with_context(lang=lang).name or _("Meeting")
                day = format_date(self.env, meeting.meeting_date, lang_code=lang, date_format="d MMMM y")
                super(EventEvent, meeting.with_context(lang=lang)).write({"name": f"{name} · {day}"})

    @api.ondelete(at_uninstall=False)
    def _unlink_except_summoned(self):
        if self.filtered(lambda event: event.body_id and event.meeting_state != "draft"):
            raise UserError(_("A meeting that was summoned is not deleted: cancel it."))

    def unlink(self):
        drafts = self.filtered(lambda event: event.body_id and event.meeting_state == "draft")
        drafts.registration_ids.unlink()
        return super().unlink()

    def copy_data(self, default=None):
        if not self or self.filtered(lambda event: not event.body_id):
            return super().copy_data(default)
        # The secretary cannot read these models, and a meeting has none.
        empty = dict.fromkeys(("event_mail_ids", "event_slot_ids", "event_ticket_ids", "question_ids", "tag_ids"), False)
        return [
            {key: value for key, value in vals.items() if key not in empty}
            for vals in super().copy_data({**(default or {}), **empty})
        ]

    def copy_translations(self, new, excluded=()):
        # The new name is already in each language, and nothing else is translated.
        return None if self.body_id else super().copy_translations(new, excluded=excluded)

    def get_formview_id(self, access_uid=None):
        if len(self) == 1 and self.body_id:
            return self.env.ref("fraternity_event.event_event_view_form_meeting").id
        return super().get_formview_id(access_uid=access_uid)

    # Who may attend --------------------------------------------------------

    def _get_part_access(self):
        """What each part asks for, as ``{event id: [(degree, cited)]}``.

        sudo: the summons reaches whoever may attend, although the user who
        sends it lacks the degree. Nothing of it is shown.
        """
        parts = {event.id: [] for event in self}
        for part in self.env["fraternity.meeting.part"].sudo().search([("event_id", "in", self.ids)]):
            parts[part.event_id.id].append((part.degree_id, part.cited_ids))
        return parts

    def _is_open_to(self, membership, degrees, parts):
        """Whether some part is for somebody who holds ``degrees``."""
        return not parts or any(not degree or degree in degrees or membership in cited for degree, cited in parts)

    def _get_summoned_memberships(self):
        """Active members of the body with some part that they may attend."""
        self.ensure_one()
        parts = self._get_part_access()[self.id]
        memberships = self.env["fraternity.membership"].search([("body_id", "=", self.body_id.id), ("can_attend", "=", True)])
        return memberships.filtered(
            lambda m: self._is_open_to(m.sudo(), m.member_id._get_degrees(self.body_id.order_id), parts)
        )

    def _add_members(self):
        """Create the registrations that are missing.

        :return: the new ones
        """
        registrations = self.env["event.registration"]
        for meeting in self:
            listed = meeting.with_context(active_test=False).registration_ids.membership_id
            registrations |= registrations.create(
                [
                    {"event_id": meeting.id, "membership_id": membership.id}
                    for membership in meeting._get_summoned_memberships() - listed
                ]
            )
        return registrations

    # Steps -----------------------------------------------------------------

    def _check_is_meeting(self, *states):
        self.check_access("write")
        for event in self:
            if not event.body_id or event.meeting_state not in states:
                raise UserError(_("This step is not possible with the present status of the meeting."))

    def action_summon(self):
        """Summon the members, or those who were not in the first summons."""
        self._check_is_meeting("draft", "summoned")
        for meeting in self:
            if meeting.date_begin <= fields.Datetime.now():
                raise UserError(_("The meeting has already begun: record the attendance instead."))
            registrations = meeting._add_members()
            if meeting.meeting_state == "draft":
                registrations = meeting.member_registration_ids
                meeting.sudo().write(
                    {
                        "meeting_state": "summoned",
                        "summoned_on": fields.Datetime.now(),
                        "answer_deadline": meeting.answer_deadline or meeting.meeting_date,
                    }
                )
            registrations._send_neutral_notice()

    def action_prepare_list(self):
        """Attendance list of a meeting that was not summoned from here."""
        self._check_is_meeting("draft", "summoned")
        self._add_members()

    def action_held(self):
        self._check_is_meeting("draft", "summoned")
        for meeting in self:
            if meeting.date_begin > fields.Datetime.now():
                raise UserError(_("The meeting has not begun yet."))
            if not meeting.present_count:
                raise UserError(_("Mark first who is present."))
        self.sudo().write({"meeting_state": "held"})

    def action_correct_attendance(self):
        self._check_is_meeting("held")
        self.sudo().write({"meeting_state": "summoned"})

    def action_cancel_meeting(self):
        self._check_is_meeting("draft", "summoned")
        summoned = self.filtered(lambda meeting: meeting.meeting_state == "summoned")
        self.sudo().write({"meeting_state": "cancelled", "kanban_state": "cancel"})
        summoned.member_registration_ids._send_neutral_notice()

    def _notify_change(self):
        """Another day or place: whoever answered has to answer again."""
        registrations = self.member_registration_ids.filtered(lambda r: r.state != "done")
        registrations.write({"answer": "none", "dinner": False})
        registrations._send_neutral_notice()

    def action_prepare_minutes(self):
        """One draft for each degree of the agenda that the user can read."""
        self.ensure_one()
        self._check_is_meeting("held")
        Minutes = self.env["fraternity.minutes"]
        existing = Minutes.search([("event_id", "=", self.id), ("amends_id", "=", False)])
        by_degree = {}
        for part in self.env["fraternity.meeting.part"].search([("event_id", "=", self.id)]):
            by_degree.setdefault(part.degree_id, []).append(part.name)
        by_degree.setdefault(self.env["fraternity.degree"], [])
        for degree, titles in by_degree.items():
            if degree not in existing.mapped("degree_id") and (degree or not existing.filtered(lambda m: not m.degree_id)):
                Minutes.create(
                    {"event_id": self.id, "degree_id": degree.id, "content": Minutes._get_skeleton(self, titles, general=not degree)}
                )
        return self.action_open_minutes()

    def action_open_minutes(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Minutes"),
            "res_model": "fraternity.minutes",
            "view_mode": "list,form",
            "domain": [("event_id", "=", self.id)],
            "context": {"default_event_id": self.id},
        }

    def action_open_attendance(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Attendance"),
            "res_model": "event.registration",
            "view_mode": "list,form",
            "views": [
                (self.env.ref("fraternity_event.event_registration_view_list_meeting").id, "list"),
                (self.env.ref("fraternity_event.event_registration_view_form_meeting").id, "form"),
            ],
            "search_view_id": [self.env.ref("fraternity_event.event_registration_view_search_meeting").id, "search"],
            "domain": [("event_id", "=", self.id)],
            "context": {"default_event_id": self.id, "default_is_visitor": True},
        }

    def action_print_summons(self):
        self.ensure_one()
        return self.env.ref("fraternity_event.action_report_summons").report_action(self.member_registration_ids)

    # Content for one member ------------------------------------------------

    def _get_agenda(self, membership, parts):
        """Lines of ``parts`` that this member may read.

        Whoever is to receive a degree reads his citation and not the item.

        :return: list of dicts with title, text and content (HTML)
        """
        self.ensure_one()
        membership = membership.sudo()
        degrees = membership.member_id._get_degrees(membership.order_id)
        lines = []
        for part in parts:
            if part.degree_id and part.degree_id not in degrees and membership in part.cited_ids:
                lines.append({"title": _("You are cited"), "text": part.citation, "content": False})
            elif not part.degree_id or part.degree_id in degrees:
                lines.append({"title": part.name, "text": False, "content": part.content})
        return lines

    def _get_portal_agenda(self, membership, user):
        """sudo with the same condition as the record rule, plus his citations."""
        self.ensure_one()
        parts = self.env["fraternity.meeting.part"].sudo().search(
            [
                ("event_id", "=", self.id),
                "|",
                "|",
                ("degree_id", "=", False),
                ("degree_id.user_ids", "in", user.id),
                ("cited_ids", "in", membership.ids),
            ]
        )
        return self._get_agenda(membership, parts)

    @api.model
    def _get_portal_domain(self, memberships):
        """Meetings of the bodies of ``memberships`` that were summoned."""
        return Domain("body_id", "in", memberships.body_id.ids) & Domain("meeting_state", "in", ("summoned", "held", "cancelled"))

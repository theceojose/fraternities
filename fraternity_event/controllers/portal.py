import base64
import io
from datetime import timedelta

import qrcode

from odoo import fields
from odoo.addons.portal.controllers.portal import CustomerPortal
from odoo.addons.portal.controllers.portal import pager as portal_pager
from odoo.exceptions import UserError
from odoo.http import request, route
from odoo.tools.image import image_data_uri


class FraternityMeetingPortal(CustomerPortal):
    """Members have no permission on the models: each page uses sudo with a
    domain that starts at the partner of the user. What does not exist and what
    is forbidden get the same answer.
    """

    _past_per_page = 20

    def _get_meeting_memberships(self):
        """Memberships that open their body to this user."""
        user = request.env.user
        memberships = request.env["fraternity.membership"].sudo().search(
            [
                ("member_id.partner_id", "=", user.partner_id.id),
                ("company_id", "in", user.company_ids.ids),
                ("state", "in", ("active", "leave")),
                ("keeps_portal", "=", True),
                ("blocked", "=", False),
            ]
        )
        # A suspension in another lodge closes all of them.
        return memberships.filtered("standing_id.can_attend")

    def _get_meeting(self, event_id):
        """The meeting, the membership in its body and the registration."""
        memberships = self._get_meeting_memberships()
        Event = request.env["event.event"].sudo()
        event = Event.search(Event._get_portal_domain(memberships) & fields.Domain("id", "=", event_id), limit=1)
        if not event:
            raise request.not_found()
        membership = memberships.filtered(lambda m: m.body_id == event.body_id)[:1]
        registration = request.env["event.registration"].sudo().search(
            [("event_id", "=", event.id), ("membership_id", "=", membership.id)], limit=1
        )
        return event, membership, registration

    def _prepare_home_portal_values(self, counters):
        values = super()._prepare_home_portal_values(counters)
        if "fraternity_meeting_count" in counters:
            memberships = self._get_meeting_memberships()
            Event = request.env["event.event"].sudo()
            upcoming = Event._get_portal_domain(memberships) & fields.Domain("date_end", ">=", fields.Datetime.now())
            # Past meetings also open the page, so the card counts both.
            values["fraternity_meeting_count"] = (
                Event.search_count(upcoming) or Event.search_count(Event._get_portal_domain(memberships), limit=1)
            )
        return values

    @route(["/my/fraternity/meetings", "/my/fraternity/meetings/page/<int:page>"], type="http", auth="user", website=True)
    def portal_meetings(self, page=1, **kw):
        memberships = self._get_meeting_memberships()
        Event = request.env["event.event"].sudo()
        now = fields.Datetime.now()
        domain = Event._get_portal_domain(memberships)
        upcoming = Event.search(domain & fields.Domain("date_end", ">=", now), order="date_begin, id")
        past = domain & fields.Domain("date_end", "<", now) & fields.Domain("meeting_state", "=", "held")
        pager = portal_pager(url="/my/fraternity/meetings", total=Event.search_count(past), page=page, step=self._past_per_page)
        held = Event.search(past, order="date_begin desc, id desc", limit=self._past_per_page, offset=pager["offset"])
        registrations = request.env["event.registration"].sudo().search(
            [("event_id", "in", (upcoming | held).ids), ("membership_id", "in", memberships.ids)]
        )
        Minutes = request.env["fraternity.minutes"].sudo()
        minutes = Minutes.search(
            [*Minutes._get_portal_domain(memberships, request.env.user), ("event_id", "in", held.ids)]
        )
        today = fields.Date.context_today(Event)
        return request.render(
            "fraternity_event.portal_meetings",
            {
                "page_name": "fraternity_meetings",
                "upcoming": upcoming,
                "held": held,
                "registrations": {registration.event_id: registration for registration in registrations},
                "minutes": minutes.grouped("event_id"),
                "attendance": [
                    (membership, membership._get_attendance(today - timedelta(days=365), today)) for membership in memberships
                ],
                "pager": pager,
            },
        )

    def _render_meeting(self, event, membership, registration, error=False):
        user = request.env.user
        Minutes = request.env["fraternity.minutes"].sudo()
        code = False
        if registration and event.meeting_state == "summoned" and registration.state == "open":
            # In the page, because the address of an image stays in the logs.
            image = io.BytesIO()
            qrcode.make(registration.barcode, box_size=5).save(image, format="PNG")
            code = image_data_uri(base64.b64encode(image.getvalue()))
        return request.render(
            "fraternity_event.portal_meeting",
            {
                "page_name": "fraternity_meetings",
                "event": event,
                "registration": registration,
                "agenda": event._get_portal_agenda(membership, user),
                "minutes": Minutes.search([*Minutes._get_portal_domain(membership, user), ("event_id", "=", event.id)]),
                "code": code,
                "error": error,
            },
            headers={"Cache-Control": "no-store"},
        )

    @route("/my/fraternity/meetings/<int:event_id>", type="http", auth="user", website=True)
    def portal_meeting(self, event_id, **kw):
        return self._render_meeting(*self._get_meeting(event_id))

    @route("/my/fraternity/meetings/<int:event_id>/answer", type="http", auth="user", website=True, methods=["POST"])
    def portal_meeting_answer(self, event_id, answer=None, excuse=None, dinner=None, **kw):
        event, membership, registration = self._get_meeting(event_id)
        if not registration or answer not in ("attend", "excuse"):
            raise request.not_found()
        try:
            registration._portal_answer(answer, excuse=excuse, dinner=bool(dinner))
        except UserError as error:
            return self._render_meeting(event, membership, registration, error=str(error))
        return request.redirect(f"/my/fraternity/meetings/{event.id}")

    @route("/my/fraternity/minutes/<int:minutes_id>", type="http", auth="user", website=True)
    def portal_minutes(self, minutes_id, **kw):
        memberships = self._get_meeting_memberships()
        Minutes = request.env["fraternity.minutes"].sudo()
        minutes = Minutes.search([*Minutes._get_portal_domain(memberships, request.env.user), ("id", "=", minutes_id)], limit=1)
        if not minutes:
            raise request.not_found()
        return request.render(
            "fraternity_event.portal_minutes",
            {"page_name": "fraternity_meetings", "event": minutes.event_id, "minutes": minutes},
            headers={"Cache-Control": "no-store"},
        )

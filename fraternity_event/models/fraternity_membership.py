from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models


class FraternityMembership(models.Model):
    _inherit = "fraternity.membership"

    registration_ids = fields.One2many("event.registration", "membership_id", string="Attendance")
    attendance_rate = fields.Integer(
        string="Attendance (%)", compute="_compute_attendance", compute_sudo=True, help="In the last twelve months."
    )
    last_attendance = fields.Date(string="Last Attended", compute="_compute_attendance", compute_sudo=True)
    absence_warned_on = fields.Date(readonly=True, copy=False)

    @api.model_create_multi
    def create(self, vals_list):
        return super().create(self._with_protected_defaults(vals_list, {"absence_warned_on"}))

    def _compute_attendance(self):
        today = fields.Date.context_today(self)
        last = dict(
            self.env["event.registration"]._read_group(
                [("membership_id", "in", self.ids), ("state", "=", "done")], ["membership_id"], ["event_id:recordset"]
            )
        )
        for membership in self:
            membership.last_attendance = max(last.get(membership, self.env["event.event"]).mapped("meeting_date"), default=False)
            membership.attendance_rate = membership._get_attendance(today - relativedelta(years=1), today)["rate"]

    def _get_attendance(self, date_from, date_to):
        """Meetings held between two days that the member could attend.

        Only the types that count, held by this body while the member was
        active, and with some part of a degree that he held or was to receive.

        :return: dict with meetings, attended, excused and rate (percentage)
        """
        self.ensure_one()
        membership = self.sudo()  # counts only: see _get_part_access
        meetings = self.env["event.event"].sudo().search(
            [
                ("body_id", "=", membership.body_id.id),
                ("meeting_state", "=", "held"),
                ("meeting_type_id.counts_attendance", "=", True),
                ("meeting_date", ">=", date_from),
                ("meeting_date", "<=", date_to),
            ]
        )
        parts = meetings._get_part_access()
        registrations = {
            registration.event_id: registration
            for registration in self.env["event.registration"]
            .sudo()
            .search([("membership_id", "=", membership.id), ("event_id", "in", meetings.ids)])
        }
        awards = membership.member_id.award_ids.filtered(lambda a: a.state == "done" and a.order_id == membership.order_id)
        total = attended = excused = 0
        for meeting in meetings:
            registration = registrations.get(meeting)
            present = registration and registration.state == "done"
            if not present:
                day = meeting.meeting_date
                if membership._fold(day)["state"] != "active" or membership.standing_id._fold(day)["state"] != "active":
                    continue
                degrees = awards.filtered(lambda a, day=day: a.date <= day).degree_id._with_lower()
                if not meeting._is_open_to(membership, degrees, parts[meeting.id]):
                    continue
            total += 1
            attended += bool(present)
            excused += bool(registration and not present and registration.answer == "excuse")
        return {
            "meetings": total,
            "attended": attended,
            "excused": excused,
            "rate": round(100 * attended / total) if total else 0,
        }

    @api.model
    def _cron_daily(self):
        super()._cron_daily()
        self._warn_absences()

    @api.model
    def _warn_absences(self):
        """Leave a task to the secretary. The system decides nothing."""
        today = fields.Date.context_today(self)
        first_meetings = self.env["event.event"].sudo()._read_group(
            [("body_id", "!=", False), ("meeting_state", "=", "held")], ["body_id"], ["meeting_date:min"]
        )
        for body, first in first_meetings:
            months = body._get_root().absence_months
            if months <= 0:
                continue
            limit = today - relativedelta(months=months)
            for membership in self.sudo().search([("body_id", "=", body.id), ("can_attend", "=", True)]):
                # Before the first meeting in the system nobody knows who came.
                since = max(filter(None, (first, membership.state_since, membership.last_attendance)))
                if since > limit or (membership.absence_warned_on and membership.absence_warned_on > limit):
                    continue
                if since == membership.last_attendance:
                    since += relativedelta(days=1)
                attendance = membership._get_attendance(since, today)
                if not attendance["meetings"]:
                    continue
                membership._notify_officers(
                    "secretary",
                    _("%s months without attending: talk to the member and decide what to do.", months),
                    note=_(
                        "Meetings missed: %(missed)s, of them excused: %(excused)s.",
                        missed=attendance["meetings"],
                        excused=attendance["excused"],
                    ),
                )
                membership.absence_warned_on = today

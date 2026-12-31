from datetime import datetime, time, timedelta

from dateutil.relativedelta import relativedelta

from odoo.addons.fraternity.tests.common import FraternityCommon

# Only in what is reserved to the third degree.
SECRET = "Zzsecreto"


class FraternityEventCommon(FraternityCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.type_lodge.quorum = 3
        cls.rite_type = cls.env["fraternity.meeting.type"].create(
            {"name": "Mourning evening", "code": "mourning", "order_id": cls.order.id, "counts_attendance": False, "needs_quorum": False}
        )
        cls.companion_a = cls._create_member("Elias Norte Paz", cls.lodge_a, "1005", (cls.degree_1, cls.degree_2))

    @classmethod
    def _meeting(cls, days, body=None, parts=(), user=None, **values):
        """A meeting ``days`` from today at 19:00, prepared by the secretary."""
        body = body or cls.lodge_a
        user = user or (cls.user_secretary_a if body == cls.lodge_a else cls.user_secretary_b)
        events = cls.env["event.event"].with_user(user).with_context(allowed_company_ids=body.company_id.ids)
        return events.create(
            {
                "body_id": body.id,
                "meeting_type_id": cls.meeting_type.id,
                "date_begin": datetime.combine(cls.today + timedelta(days=days), time(19)),
                "date_tz": "UTC",
                "part_ids": [(0, 0, {"name": name, "degree_id": degree.id if degree else False}) for name, degree in parts],
                **values,
            }
        )

    @classmethod
    def _hold(cls, meeting, present):
        """Record who came to a meeting of the past."""
        meeting.action_prepare_list()
        meeting.member_registration_ids.filtered(lambda r: r.membership_id.member_id in present).action_set_done()
        meeting.action_held()
        return meeting

    @classmethod
    def _registration(cls, meeting, member):
        return meeting.registration_ids.filtered(lambda r: r.membership_id.member_id == member)

    @classmethod
    def _months_ago(cls, months):
        return -(cls.today - (cls.today - relativedelta(months=months))).days

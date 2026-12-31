from datetime import datetime

from odoo.exceptions import AccessError
from odoo.tests import new_test_user, tagged

from odoo.addons.fraternity.tests.common import CANARY, register_canary
from odoo.addons.fraternity.tests.test_leaks import LeakMixin

from .common import FraternityEventCommon


@register_canary
def _create_event_records(case):
    """Texts of lodge B in each model of the module."""
    env, body = case.env, case.lodge_b
    membership = case._membership(case.master_b, body)
    member_type = case.meeting_type
    past = env["event.event"].create(
        {
            "body_id": body.id,
            "meeting_type_id": member_type.id,
            "date_begin": datetime(2024, 1, 10, 19),
            "meeting_place": f"{CANARY} hall",
            "part_ids": [
                (0, 0, {"name": f"{CANARY} reading", "content": f"<p>{CANARY} details</p>"}),
                (0, 0, {"name": f"{CANARY} work", "degree_id": case.degree_3.id, "cited_ids": [(4, membership.id)], "citation": f"{CANARY} citation"}),
            ],
        }
    )
    past.action_prepare_list()
    past.registration_ids.write({"excuse": f"{CANARY} excuse", "state": "done"})
    env["event.registration"].create(
        {"event_id": past.id, "is_visitor": True, "name": f"{CANARY} visitor", "visitor_body": f"{CANARY} far", "visitor_number": f"{CANARY} 1"}
    )
    past.message_post(body=f"{CANARY} chatter")
    past.action_held()
    past.action_prepare_minutes()
    minutes = env["fraternity.minutes"].search([("event_id", "=", past.id)])
    minutes.write({"number": f"{CANARY} 1", "document": "eA==", "document_name": f"{CANARY}.pdf"})
    # Those of every degree too: without them only the rule on degrees is seen.
    env["fraternity.minutes.signature"].create(
        [
            {"minutes_id": one.id, "user_id": case.user_secretary_b.id, "signer": f"{CANARY} signer", "office": "Scribe", "content_hash": "x"}
            for one in minutes
        ]
    )


@tagged("post_install", "-at_install", "fraternity_leaks")
class TestAuxiliaryRules(LeakMixin, FraternityEventCommon):
    """Users with the groups of the event application, one in each lodge."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        groups = "event.group_event_manager"
        cls.manager_a = new_test_user(cls.env, "manager.a", groups, company_id=cls.lodge_a.company_id.id)
        cls.manager_b = new_test_user(cls.env, "manager.b", groups, company_id=cls.lodge_b.company_id.id)
        env = cls.env(user=cls.manager_b.id, context={"allowed_company_ids": cls.lodge_b.company_id.ids})
        _create_event_records(cls)
        template = cls.env.ref("event.event_subscription").id
        category = env["event.tag.category"].create({"name": f"{CANARY} category", "tag_ids": [(0, 0, {"name": f"{CANARY} tag"})]})
        env["event.stage"].create({"name": f"{CANARY} stage"})
        question = env["event.question"].create(
            {"title": f"{CANARY} question", "is_reusable": True, "answer_ids": [(0, 0, {"name": f"{CANARY} option"})]}
        )
        kind = env["event.type"].create(
            {
                "name": f"{CANARY} type",
                "event_type_ticket_ids": [(0, 0, {"name": f"{CANARY} ticket type"})],
                "event_type_mail_ids": [(0, 0, {"interval_type": "before_event", "template_ref": f"mail.template,{template}"})],
            }
        )
        event = env["event.event"].create(
            {
                "name": f"{CANARY} dinner",
                "event_type_id": kind.id,
                "date_begin": datetime(2030, 1, 1, 9),
                "date_end": datetime(2030, 1, 1, 18),
                "tag_ids": [(6, 0, category.tag_ids.ids)],
                "event_ticket_ids": [(0, 0, {"name": f"{CANARY} ticket"})],
                "question_ids": [(4, question.id)],
            }
        )
        registration = env["event.registration"].with_context(install_mode=True).create(
            {
                "event_id": event.id,
                "name": f"{CANARY} guest",
                "registration_answer_ids": [(0, 0, {"question_id": question.id, "value_answer_id": question.answer_ids.id})],
            }
        )
        slot_event = env["event.event"].create(
            {"name": f"{CANARY} fair", "date_begin": datetime(2030, 1, 1), "date_end": datetime(2030, 1, 3), "is_multi_slots": True}
        )
        slot = env["event.slot"].create({"event_id": slot_event.id, "date": "2030-01-02", "start_hour": 9, "end_hour": 10})
        cls.env.flush_all()  # the emails of an event are computed late
        mails = cls.env["event.mail"].search([("event_id", "in", (event | slot_event).ids)])
        cls.env["event.mail.registration"].create({"scheduler_id": mails[0].id, "registration_id": registration.id})
        cls.env["event.mail.slot"].create({"scheduler_id": mails[0].id, "event_slot_id": slot.id})
        cls.env.flush_all()
        cls.env.invalidate_all()

    def _found_models(self, user):
        return {leak.split("(")[0] for leak in self._find_leaks(user)}

    def test_each_model_is_covered(self):
        """If this fails the next test proves less than it seems."""
        expected = {name for name in self.env.registry if name.startswith("event.") and not self.env[name]._abstract and self.env[name]._auto}
        self.assertFalse(expected - self._found_models(self.manager_b))

    def test_no_model_of_events_shows_another_lodge(self):
        leaks = [leak for leak in self._find_leaks(self.manager_a) if leak.startswith(("event.", "fraternity.", "mail.", "ir.attachment"))]
        self.assertFalse(leaks, "\n".join(leaks))

    def test_each_rule_for_each_operation(self):
        """Whoever has the right to it today."""
        company = self.lodge_b.company_id
        for name, path in (
            ("event.mail", "event_id.company_id"),
            ("event.mail.registration", "registration_id.company_id"),
            ("event.mail.slot", "scheduler_id.event_id.company_id"),
            ("event.slot", "event_id.company_id"),
            ("event.registration.answer", "registration_id.company_id"),
            ("event.type", "fraternity_company_id"),
            ("event.type.mail", "event_type_id.fraternity_company_id"),
            ("event.type.ticket", "event_type_id.fraternity_company_id"),
            ("event.stage", "fraternity_company_id"),
            ("event.tag.category", "fraternity_company_id"),
            ("event.tag", "fraternity_company_id"),
            ("event.question", "fraternity_company_id"),
            ("event.question.answer", "question_id.fraternity_company_id"),
            ("fraternity.meeting.part", "company_id"),
            ("fraternity.minutes", "company_id"),
            ("fraternity.minutes.signature", "company_id"),
        ):
            records = self.env[name].with_context(active_test=False).search([(path, "=", company.id)])
            self.assertTrue(records, name)
            for operation in ("read", "write", "create", "unlink"):
                self.assertFalse(self._allowed(records, self.manager_a, operation), f"{name} {operation}")
                self.assertTrue(self._allowed(records, self.user_secretary_b, operation), f"{name} {operation}")
        # What the modules load has no company, and is for everybody.
        for record in (self.env.ref("event.event_stage_new"), self.env["event.type"].create({"name": "x", "fraternity_company_id": False})):
            self.assertTrue(self._allowed(record, self.manager_a, "read"))

    def test_the_degree_for_each_operation(self):
        reserved = {
            name: self.env[name].search([("company_id", "=", self.lodge_b.company_id.id), ("degree_id", "=", self.degree_3.id)])
            for name in ("fraternity.meeting.part", "fraternity.minutes")
        }
        minutes = reserved["fraternity.minutes"]
        reserved["fraternity.minutes.signature"] = self.env["fraternity.minutes.signature"].create(
            {"minutes_id": minutes.id, "user_id": self.manager_b.id, "signer": "x", "office": "x", "content_hash": "x"}
        )
        below = self._create_portal_user(self._create_member("Hugo Prueba", self.lodge_b, "2044", (self.degree_1,)))
        for name, records in reserved.items():
            self.assertTrue(records, name)
            for operation in ("read", "write", "create", "unlink"):
                self.assertFalse(self._allowed(records, below, operation), f"{name} {operation}")
                self.assertTrue(self._allowed(records, self.user_secretary_b, operation), f"{name} {operation}")

    def test_the_attendance_of_a_blocked_member(self):
        meeting = self._hold(self._meeting(-3), self.novice_a | self.scribe_a)
        registration = self._registration(meeting, self.novice_a)
        visitor = self.env["event.registration"].create({"event_id": meeting.id, "is_visitor": True, "name": "x"})
        self._move(self._membership(self.novice_a, self.lodge_a), "fraternity.movement_type_resignation")
        self.assertTrue(self._allowed(registration, self.user_secretary_a, "read"))
        self.novice_a._block(self.today)
        for operation in ("read", "write", "create", "unlink"):
            self.assertFalse(self._allowed(registration, self.user_secretary_a, operation), operation)
            self.assertTrue(self._allowed(visitor, self.user_secretary_a, operation), operation)

    def test_groups_of_events_do_not_open_the_reserved_part(self):
        for model in ("fraternity.meeting.part", "fraternity.minutes"):
            with self.assertRaises(AccessError):
                self.env[model].with_user(self.manager_b).search([])

    def test_supervisor_reads_meetings_and_not_minutes(self):
        self.assertTrue(self._as(self.env["event.event"], self.user_supervisor, all_companies=True).search([("body_id", "=", self.lodge_b.id)]))
        leaks = self._find_leaks(self.user_supervisor, all_companies=True)
        self.assertFalse([leak for leak in leaks if "minutes" in leak])

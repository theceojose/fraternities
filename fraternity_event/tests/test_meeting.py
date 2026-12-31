from datetime import datetime, timedelta

from psycopg2 import IntegrityError

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import Form, tagged
from odoo.tools import mute_logger

from .common import FraternityEventCommon


@tagged("post_install", "-at_install")
class TestMeeting(FraternityEventCommon):
    def test_secretary_prepares_a_meeting_from_the_menu(self):
        action = self.env["ir.actions.act_window"]._for_xml_id("fraternity_event.event_event_action_meetings")
        events = self._as(self.env["event.event"], self.user_secretary_a).with_context(**eval(action["context"]))
        self.lodge_a.meeting_place = "Quay 5"
        with Form(events, "fraternity_event.event_event_view_form_meeting") as form:
            self.assertEqual(form.body_id, self.lodge_a)
            form.meeting_type_id = self.meeting_type
            with form.part_ids.new() as part:
                part.name = "Reading"
            with form.part_ids.new() as part:
                part.name = "Work"
                part.degree_id = self.degree_3
        meeting = form.save()
        self.assertEqual(meeting.company_id, self.lodge_a.company_id)
        self.assertEqual(meeting.meeting_place, "Quay 5")
        self.assertEqual(meeting.date_end - meeting.date_begin, timedelta(hours=2))
        self.assertEqual(len(meeting.part_ids), 2)
        self.assertEqual(meeting.get_formview_id(), self.env.ref("fraternity_event.event_event_view_form_meeting").id)

    def test_views_open_for_each_role(self):
        meeting = self._meeting(5, parts=[("Reading", None)])
        meeting.action_summon()
        for user in (self.user_secretary_a, self.user_treasurer_a, self.user_presiding_a, self.user_supervisor):
            for kind in ("list", "calendar", "form", "search"):
                self._as(self.env["event.event"], user).get_view(
                    self.env.ref(f"fraternity_event.event_event_view_{kind}_meeting").id, kind
                )
            Form(self._as(meeting, user, all_companies=True), "fraternity_event.event_event_view_form_meeting")
            registration = self._as(meeting.registration_ids[:1], user, all_companies=True)
            Form(registration, "fraternity_event.event_registration_view_form_meeting")

    def test_name_is_always_type_and_date(self):
        self.env["res.lang"]._activate_lang("en_US")
        self.env["res.lang"]._activate_lang("es_ES")
        self.meeting_type.with_context(lang="es_ES").name = "Velada ordinaria"
        meeting = self._meeting(5, name="Raising of Diego", description="<p>Lightkeeper</p>", date_begin=datetime(2030, 3, 4, 19))
        self.assertEqual(meeting.with_context(lang="en_US").name, "Ordinary evening · March 4, 2030")
        self.assertEqual(meeting.with_context(lang="es_ES").name, "Velada ordinaria · 4 de marzo de 2030")
        self.assertFalse(meeting.description)
        meeting.write({"name": "Raising of Diego", "date_begin": datetime(2030, 3, 5, 19), "date_end": datetime(2030, 3, 5, 21)})
        self.assertEqual(meeting.with_context(lang="en_US").name, "Ordinary evening · March 5, 2030")
        self.assertNotIn("Raising", meeting.copy().name)

    def test_type_cannot_name_a_degree(self):
        with self.assertRaises(ValidationError):
            self.meeting_type.name = "Evening of the lightkeeper"

    def test_nothing_of_the_event_application(self):
        meeting = self._meeting(5)
        self.assertFalse(meeting.sudo().event_mail_ids)
        self.assertFalse(meeting.sudo().question_ids)
        self.assertFalse(meeting.sudo().event_ticket_ids)
        self.assertFalse(meeting.organizer_id | meeting.address_id)
        template = self.env.ref("event.event_subscription")
        with self.assertRaises(ValidationError):
            self.env["event.mail"].create(
                {"event_id": meeting.id, "interval_type": "after_sub", "interval_unit": "now", "template_ref": f"mail.template,{template.id}"}
            )

    def test_other_events_stay_as_they_were(self):
        event = self.env["event.event"].create({"name": "Open day", "date_begin": datetime(2030, 1, 1), "date_end": datetime(2030, 1, 2)})
        self.assertEqual(event.name, "Open day")
        self.assertTrue(event.event_mail_ids)
        registration = self.env["event.registration"].create({"event_id": event.id, "name": "Somebody", "email": "s@example.com"})
        self.assertEqual(registration.email, "s@example.com")
        with self.assertRaises(UserError):
            event.body_id = self.lodge_a

    def test_status_only_with_its_buttons(self):
        meeting = self._meeting(5)
        for values in ({"meeting_state": "held"}, {"summoned_on": datetime(2020, 1, 1)}):
            with self.assertRaises(AccessError):
                meeting.with_context(su=True, force=True).write(values)
        with self.assertRaises(AccessError):
            self._meeting(5, meeting_state="held")

    def test_summons_reaches_whoever_may_attend(self):
        self._move(self._membership(self.scribe_a, self.lodge_a), "fraternity.movement_type_leave")
        meeting = self._meeting(5, parts=[("Reading", None), ("Work", self.degree_3)])
        meeting.action_summon()
        summoned = meeting.registration_ids.membership_id.member_id
        self.assertEqual(summoned, self.master_a | self.purser_a | self.novice_a | self.companion_a)
        self.assertEqual(meeting.meeting_state, "summoned")
        self.assertEqual(meeting.answer_deadline, meeting.meeting_date)
        reserved = self._meeting(6, parts=[("Work", self.degree_3)])
        reserved.action_summon()
        self.assertEqual(reserved.registration_ids.membership_id.member_id, self.master_a | self.purser_a)

    def test_whoever_receives_a_degree_is_cited(self):
        meeting = self._meeting(5, parts=[("Work", self.degree_3)])
        meeting.part_ids.write({"cited_ids": [(4, self._membership(self.companion_a, self.lodge_a).id)], "citation": "Come at eight"})
        meeting.action_summon()
        self.assertIn(self.companion_a, meeting.registration_ids.membership_id.member_id)
        self.assertNotIn(self.novice_a, meeting.registration_ids.membership_id.member_id)
        with self.assertRaises(ValidationError):
            meeting.sudo().part_ids.cited_ids = self._membership(self.master_b, self.lodge_b)

    def test_second_summons_only_adds_those_missing(self):
        meeting = self._meeting(5)
        meeting.action_summon()
        count = len(meeting.registration_ids)
        late = self._create_member("Fermin Norte Luz", self.lodge_a, "1006", (self.degree_1,))
        meeting.action_summon()
        self.assertEqual(len(meeting.registration_ids), count + 1)
        self.assertTrue(self._registration(meeting, late))

    def test_one_registration_for_each_member(self):
        meeting = self._meeting(5)
        meeting.action_summon()
        with mute_logger("odoo.sql_db"), self.assertRaises(IntegrityError), self.env.cr.savepoint():
            meeting.registration_ids.create({"event_id": meeting.id, "membership_id": self._membership(self.master_a, self.lodge_a).id})
        with self.assertRaises(UserError):
            meeting.registration_ids.create({"event_id": meeting.id, "name": "Anybody", "email": "a@example.com"})
        with self.assertRaises(ValidationError):
            self.env["event.registration"].create({"event_id": meeting.id, "membership_id": self._membership(self.master_b, self.lodge_b).id})

    def test_registration_keeps_no_personal_data(self):
        meeting = self._meeting(5)
        meeting.action_summon()
        registration = self._registration(meeting, self.master_a)
        self.assertEqual(registration.name, self.master_a.name)
        self.assertFalse(registration.partner_id or registration.email or registration.phone)
        registration.write({"partner_id": self.master_a.partner_id.id, "email": "x@example.com"})
        self.assertFalse(registration.partner_id or registration.email)

    def test_code_at_the_door_and_quorum(self):
        meeting = self._meeting(0, date_begin=datetime.now() - timedelta(minutes=30), date_end=datetime.now() + timedelta(hours=1))
        meeting.action_prepare_list()
        scan = self._as(self.env["event.registration"], self.user_secretary_a)
        code = self._registration(meeting, self.master_a).barcode
        self.assertEqual(scan.register_attendee(code, meeting.id)["status"], "confirmed_registration")
        self.assertEqual(scan.register_attendee(code, meeting.id)["status"], "already_registered")
        # The screen that scans also opens the stock cards of the attendees.
        for xmlid in ("event.event_registration_view_kanban", "event.view_event_registration_form"):
            view = self.env.ref(xmlid)
            fields_shown = scan.get_view(view.id, view.type)["models"]["event.registration"]
            scan.search([("event_id", "=", meeting.id)], limit=2).web_read({name: {} for name in fields_shown})
        self.assertEqual((meeting.present_count, meeting.quorum, meeting.quorum_reached), (1, 3, False))
        self.env["event.registration"].with_env(meeting.env).create(
            [{"event_id": meeting.id, "is_visitor": True, "name": f"Visitor {n}", "visitor_body": "Far Lamp", "visitor_checked": True} for n in range(4)]
        )
        self.env.invalidate_all()
        self.assertEqual((meeting.visitor_count, meeting.quorum_reached), (4, False), "Visitors do not count for the quorum")
        (self._registration(meeting, self.novice_a) | self._registration(meeting, self.scribe_a)).action_set_done()
        self.env.invalidate_all()
        self.assertTrue(meeting.quorum_reached)
        meeting.action_held()
        self.assertEqual(self._registration(meeting, self.purser_a).result, "absent")
        with self.assertRaises(UserError):
            self._registration(meeting, self.purser_a).unlink()
        with self.assertRaises(UserError):
            meeting.date_begin = datetime(2020, 1, 1)
        with self.assertRaises(UserError):
            meeting.unlink()

    def test_treasurer_and_presiding_only_read(self):
        meeting = self._meeting(5, parts=[("Reading", None)])
        meeting.action_summon()
        for user in (self.user_treasurer_a, self.user_presiding_a, self.user_supervisor):
            seen = self._as(self.env["event.event"], user, all_companies=True).search([("body_id", "=", self.lodge_a.id)])
            self.assertEqual(seen, meeting)
            self.assertEqual(seen.summoned_count, 5)
            self.assertEqual(self._as(meeting.registration_ids[0], user, all_companies=True).answer, "none")
            for step in (lambda m: m.write({"has_dinner": True}), lambda m: m.action_summon(), lambda m: m.action_cancel_meeting()):
                with self.assertRaises(AccessError):
                    step(self._as(meeting, user))
            with self.assertRaises(AccessError):
                self._as(meeting.registration_ids[0], user).action_set_done()

    def test_the_menu_of_events_is_not_shown(self):
        for user in (self.user_secretary_a, self.user_treasurer_a, self.user_presiding_a, self.user_supervisor):
            menus = self.env["ir.ui.menu"].with_user(user)._visible_menu_ids()
            self.assertNotIn(self.env.ref("event.event_main_menu").id, menus)
            self.assertIn(self.env.ref("fraternity_event.menu_meetings").id, menus)

    def test_secretary_of_another_lodge(self):
        with self.assertRaises(AccessError):
            self._meeting(5, body=self.lodge_b, user=self.user_secretary_a)
        meeting = self._meeting(5, body=self.lodge_b)
        meeting.action_summon()
        for record in (meeting, meeting.registration_ids[:1]):
            with self.assertRaises(AccessError):
                self._as(record, self.user_secretary_a).read(["name"])
        with self.assertRaises(AccessError):
            self.env["fraternity.meeting.part"].with_user(self.user_secretary_a).create({"event_id": meeting.id, "name": "x"})
        code = meeting.registration_ids[0].barcode
        scan = self._as(self.env["event.registration"], self.user_secretary_a)
        self.assertEqual(scan.register_attendee(code, False), {"error": "invalid_ticket"})

    def test_supervision_cannot_have_an_event_group(self):
        with self.assertRaises(ValidationError):
            self.user_supervisor.group_ids += self.env.ref("event.group_event_registration_desk")

    def test_another_day_asks_again(self):
        meeting = self._meeting(5)
        meeting.action_summon()
        meeting.registration_ids.write({"answer": "attend"})
        self.assertTrue(meeting.registration_ids[0].answered_on)
        meeting.write({"date_begin": meeting.date_begin + timedelta(days=1), "date_end": meeting.date_end + timedelta(days=1)})
        self.assertEqual(set(meeting.registration_ids.mapped("answer")), {"none"})
        self.assertEqual(meeting.answer_deadline, meeting.meeting_date, "The deadline moves with the meeting")
        meeting.write({"date_begin": meeting.date_begin - timedelta(days=3), "date_end": meeting.date_end - timedelta(days=3)})
        self.assertEqual(meeting.answer_deadline, meeting.meeting_date)

    def test_paper_only_has_the_items_of_the_member(self):
        meeting = self._meeting(5, parts=[("Reading", None), ("Hidden work", self.degree_3)])
        meeting.action_summon()

        def paper(member, user):
            registration = self._registration(meeting, member)
            return str(self._as(self.env["ir.actions.report"], user)._render_qweb_html("fraternity_event.report_summons", registration.ids)[0])

        self.assertIn("Hidden work", paper(self.master_a, self.user_secretary_a))
        self.assertIn("Reading", paper(self.novice_a, self.user_secretary_a))
        self.assertNotIn("Hidden work", paper(self.novice_a, self.user_secretary_a))
        self._install(self.novice_a, self.lodge_a, self.office_secretary)
        self.env.flush_all()
        self.env.invalidate_all()
        self.assertNotIn("Hidden work", paper(self.master_a, self.user_secretary_a), "Whoever prints lacks the degree")

    def test_calendar_file_says_nothing(self):
        meeting = self._meeting(5)
        content = meeting._get_ics_file().get(meeting.id, b"").decode()
        self.assertIn("BEGIN:VEVENT", content)
        for word in ("evening", "Lamp", "North"):
            self.assertNotIn(word, content)

    def test_blocked_and_purged_member(self):
        meeting = self._hold(self._meeting(-10), self.novice_a | self.master_a)
        registration = self._registration(meeting, self.novice_a)
        self._move(self._membership(self.novice_a, self.lodge_a), "fraternity.movement_type_resignation")
        self.novice_a._block(self.today)
        self.env.flush_all()
        self.env.invalidate_all()
        self.assertFalse(self._as(self.env["event.registration"], self.user_secretary_a).search([("id", "=", registration.id)]))
        self.novice_a.with_context(active_test=False)._purge()
        self.assertNotIn("Diego", registration.sudo().name)
        self.assertFalse(registration.sudo().membership_id)
        self.assertEqual(meeting.sudo().present_count, 2)

    def test_defaults_do_not_choose_the_status(self):
        [record] = self._rpc(
            self.user_secretary_a,
            "event.event",
            "create",
            [{"body_id": self.lodge_a.id, "meeting_type_id": self.meeting_type.id, "date_begin": "2026-01-02 19:00:00"}],
            context={"default_meeting_state": "held", "default_summoned_on": "2020-01-01 00:00:00"},
        )
        meeting = self.env["event.event"].browse(record)
        self.assertEqual((meeting.meeting_state, meeting.summoned_on), ("draft", False))

    def test_the_attendance_is_closed_with_the_meeting(self):
        """The minutes already say how many came."""
        meeting = self._hold(self._meeting(-3), self.master_a | self.scribe_a)
        user, absent = self.user_secretary_a, self._registration(meeting, self.novice_a)
        for method, arguments in (
            ("write", [absent.ids, {"state": "done"}]),
            ("write", [absent.ids, {"answer": "excuse"}]),
            ("action_set_done", [absent.ids]),
            ("create", [[{"event_id": meeting.id, "is_visitor": True, "name": "Late visitor"}]]),
        ):
            with self.assertRaises(UserError), self.env.cr.savepoint():
                self._rpc(user, "event.registration", method, *arguments)
        self._rpc(user, "event.event", "action_correct_attendance", meeting.ids)
        self._rpc(user, "event.registration", "action_set_done", absent.ids)
        self.assertEqual(absent.result, "present")

    def test_the_number_of_a_meeting_does_not_give_its_name(self):
        there = self._meeting(5, body=self.lodge_b)
        there.action_prepare_list()
        for user in (self.user_secretary_a, self.user_presiding_a, self.user_treasurer_a):
            for model, field, record in (
                ("event.registration", "event_id", there),
                ("fraternity.meeting.part", "event_id", there),
                ("fraternity.minutes", "event_id", there),
            ):
                if not self._as(self.env[model], user).has_access("create"):
                    continue
                spec = {field: {"fields": {"display_name": {}}}}
                for arguments, context in (
                    (([], {field: record.id}, [field], spec), {}),
                    (([], {}, [], spec), {f"default_{field}": record.id}),
                ):
                    with self.assertRaises(AccessError), self.env.cr.savepoint():
                        self._rpc(user, model, "onchange", *arguments, context=context)

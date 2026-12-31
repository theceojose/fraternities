from odoo.http import Request
from odoo.tests import HttpCase, tagged

from .common import SECRET, FraternityEventCommon


@tagged("post_install", "-at_install")
class TestMeetingPortal(FraternityEventCommon, HttpCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.meeting = cls._meeting(5, parts=[("Reading", None), (f"{SECRET} item", cls.degree_3)], has_dinner=True, meeting_place="Quay 5")
        secret = cls.meeting.part_ids.filtered("degree_id")
        secret.write(
            {"content": f"<p>{SECRET} content</p>", "cited_ids": [(4, cls._membership(cls.companion_a, cls.lodge_a).id)], "citation": "Come at eight"}
        )
        cls.meeting.action_summon()
        cls.draft = cls._meeting(9)
        cls.other = cls._meeting(5, body=cls.lodge_b)
        cls.other.action_summon()
        cls.past = cls._hold(cls._meeting(-20, parts=[("Old reading", None), ("Old work", cls.degree_3)]), cls.master_a | cls.scribe_a)
        cls._hold(cls._meeting(-5), cls.master_a)
        cls.past.action_prepare_minutes()
        cls.minutes = cls.past.env["fraternity.minutes"].search([("event_id", "=", cls.past.id)])
        for minutes in cls.minutes:
            minutes.content = f"<p>{SECRET if minutes.degree_id else 'Plain'} minutes</p>"
        for member in (cls.novice_a, cls.master_a, cls.companion_a):
            user = cls._create_portal_user(member, cls.lodge_a)
            user.password = "a-long-password-1"
        # In both lodges, with the portal only in A.
        cls._create_portal_user(cls.purser_a, cls.lodge_a).password = "a-long-password-1"
        cls.env.flush_all()

    def _sign_in(self, member):
        self.authenticate(f"portal.{member.id}", "a-long-password-1")

    def _get(self, path, status=200):
        response = self.url_open(path)
        self.assertEqual(response.status_code, status, path)
        return response.text

    def _answer(self, meeting, **data):
        return self.url_open(
            f"/my/fraternity/meetings/{meeting.id}/answer", data={"csrf_token": Request.csrf_token(self), **data}
        )

    def test_novice(self):
        self._sign_in(self.novice_a)
        page = self._get("/my/fraternity/meetings")
        self.assertIn(f"/my/fraternity/meetings/{self.meeting.id}", page)
        self.assertNotIn(f"/my/fraternity/meetings/{self.draft.id}", page)
        self.assertNotIn(f"/my/fraternity/meetings/{self.other.id}", page)
        self.assertNotIn(self.degree_3.name, page)
        page = self._get(f"/my/fraternity/meetings/{self.meeting.id}")
        self.assertIn("Reading", page)
        self.assertIn("Quay 5", page)
        self.assertIn("data:image/png;base64", page)
        for word in (SECRET, "Come at eight", self.degree_3.name):
            self.assertNotIn(word, page)
        old = self._get(f"/my/fraternity/meetings/{self.past.id}")
        self.assertIn("Old reading", old)
        self.assertNotIn("Old work", old)

    def test_master_and_whoever_is_cited(self):
        self._sign_in(self.master_a)
        self.assertIn(f"{SECRET} content", self._get(f"/my/fraternity/meetings/{self.meeting.id}"))
        self._sign_in(self.companion_a)
        page = self._get(f"/my/fraternity/meetings/{self.meeting.id}")
        self.assertIn("Come at eight", page)
        self.assertNotIn(SECRET, page)

    def test_same_answer_for_forbidden_and_missing(self):
        self._sign_in(self.purser_a)
        pages = {
            self._get(f"/my/fraternity/meetings/{number}", 404).replace(str(number), "N")
            for number in (self.other.id, self.draft.id, 99999999)
        }
        self.assertEqual(len({page.split("<body")[0][:200] for page in pages}), 1)
        for minutes in (*self.minutes.ids, 99999999):
            self._get(f"/my/fraternity/minutes/{minutes}", 404)
        self.assertEqual(self._answer(self.other, answer="attend").status_code, 404)

    def test_answer(self):
        self._sign_in(self.novice_a)
        registration = self._registration(self.meeting, self.novice_a)
        self.assertEqual(self._answer(self.meeting, answer="attend", dinner="1", excuse="x").status_code, 200)
        self.env.invalidate_all()
        self.assertEqual((registration.answer, registration.dinner, registration.excuse), ("attend", True, False))
        self._answer(self.meeting, answer="excuse", dinner="1", excuse="A journey")
        self.env.invalidate_all()
        self.assertEqual((registration.answer, registration.dinner, registration.excuse), ("excuse", False, "A journey"))
        self.assertEqual(self._answer(self.meeting, answer="done").status_code, 404)
        # Nobody else's line has changed.
        self.assertEqual(set((self.meeting.registration_ids - registration).mapped("answer")), {"none"})
        self.meeting.write({"answer_deadline": self.today.replace(year=2020)})
        self.env.flush_all()
        self.assertIn("time to answer is over", self._answer(self.meeting, answer="attend").text)
        self.env.invalidate_all()
        self.assertEqual(registration.answer, "excuse")

    def test_minutes_only_approved_and_of_the_degree(self):
        self._sign_in(self.novice_a)
        general = self.minutes.filtered(lambda m: not m.degree_id)
        reserved = self.minutes - general
        self._get(f"/my/fraternity/minutes/{general.id}", 404)
        following = self.meeting.search([("body_id", "=", self.lodge_a.id), ("meeting_state", "=", "held"), ("id", "!=", self.past.id)])
        for minutes in self.minutes:
            minutes.action_read()
            minutes.approved_event_id = following
            minutes.action_approve()
        self.env.flush_all()
        self.assertIn("Plain minutes", self._get(f"/my/fraternity/minutes/{general.id}"))
        self._get(f"/my/fraternity/minutes/{reserved.id}", 404)
        page = self._get("/my/fraternity/meetings")
        self.assertIn(f"/my/fraternity/minutes/{general.id}", page)
        self.assertNotIn(f"/my/fraternity/minutes/{reserved.id}", page)
        self._sign_in(self.master_a)
        self.assertIn(f"{SECRET} minutes", self._get(f"/my/fraternity/minutes/{reserved.id}"))

    def test_whoever_leaves_or_is_suspended(self):
        self._sign_in(self.novice_a)
        self._move(self._membership(self.novice_a, self.lodge_a), "fraternity.movement_type_suspension", reason="x")
        self.env.flush_all()
        self._get(f"/my/fraternity/meetings/{self.meeting.id}", 404)
        # Suspended in B, where he has no portal: A closes too.
        self._sign_in(self.purser_a)
        self._get(f"/my/fraternity/meetings/{self.meeting.id}")
        self._move(self._membership(self.purser_a, self.lodge_b), "fraternity.movement_type_suspension", reason="x")
        self.env.flush_all()
        self._get(f"/my/fraternity/meetings/{self.meeting.id}", 404)

    def test_card(self):
        self._sign_in(self.novice_a)
        self.assertIn("/my/fraternity/meetings", self._get("/my/home"))
        counters = self.make_jsonrpc_request("/my/counters", {"counters": ["fraternity_meeting_count"]})
        self.assertEqual(counters["fraternity_meeting_count"], 1)
        stranger = self.env["res.partner"].create({"name": "Stranger", "email": "stranger@example.com"})
        self.env["res.users"].create(
            {"login": "stranger", "password": "a-long-password-1", "partner_id": stranger.id, "group_ids": [(6, 0, self.env.ref("base.group_portal").ids)]}
        )
        self.env.flush_all()
        self.authenticate("stranger", "a-long-password-1")
        counters = self.make_jsonrpc_request("/my/counters", {"counters": ["fraternity_meeting_count"]})
        self.assertEqual(counters["fraternity_meeting_count"], 0)
        self.assertIn("There are no meetings", self._get("/my/fraternity/meetings"))

    def test_without_signing_in(self):
        self.authenticate(None, None)
        for path in (f"/my/fraternity/meetings/{self.meeting.id}", "/my/fraternity/meetings"):
            self.assertIn("/web/login", self.url_open(path).url)
        self.assertNotIn("Lamp", self.url_open(f"/event/{self.meeting.id}/ics").text)

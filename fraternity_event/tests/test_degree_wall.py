"""What closes the phase: nobody below the degree learns of an item, by any way."""

from odoo.exceptions import AccessError
from odoo.tests import tagged

from odoo.addons.fraternity.tests.test_leaks import LeakMixin

from .common import SECRET, FraternityEventCommon


@tagged("post_install", "-at_install", "fraternity_leaks")
class TestDegreeWall(LeakMixin, FraternityEventCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.meeting = cls._meeting(-3, parts=[("Reading", None), ("Accounts", cls.degree_1), (f"{SECRET} item", cls.degree_3)])
        cls.secret = cls.meeting.part_ids.filtered(lambda part: part.degree_id == cls.degree_3)
        cls.secret.write(
            {
                "content": f"<p>{SECRET} content</p>",
                "citation": f"{SECRET} citation",
                "cited_ids": [(4, cls._membership(cls.companion_a, cls.lodge_a).id)],
            }
        )
        cls._hold(cls.meeting, cls.master_a | cls.scribe_a | cls.purser_a)
        cls.meeting.action_prepare_minutes()
        cls.minutes = cls.env["fraternity.minutes"].search([("event_id", "=", cls.meeting.id), ("degree_id", "=", cls.degree_3.id)])
        cls.minutes.write({"content": f"<p>{SECRET} minutes</p>", "number": f"{SECRET} 7", "document": "eA==", "document_name": f"{SECRET}.pdf"})
        cls.env["ir.attachment"].create({"name": f"{SECRET} file", "raw": b"x", "res_model": "fraternity.minutes", "res_id": cls.minutes.id})
        # From now on the secretary only has the first degree.
        cls._install(cls.novice_a, cls.lodge_a, cls.office_secretary)
        cls.env.flush_all()
        cls.env.invalidate_all()

    def _novice(self, model):
        return self._as(self.env[model], self.user_secretary_a)

    def test_the_secret_exists(self):
        """If this fails the tests below prove nothing."""
        models = {leak.split("(")[0].split(".display")[0] for leak in self._find_leaks(self.user_presiding_a, SECRET)}
        self.assertLessEqual({"fraternity.meeting.part", "fraternity.minutes"}, models)

    def test_no_model_shows_it(self):
        self.assertFalse(self._find_leaks(self.user_secretary_a, SECRET))
        self.assertFalse(self._find_leaks(self._create_portal_user(self.novice_a), SECRET))
        # Lower degrees and offices without a degree are not enough either.
        self._install(self.companion_a, self.lodge_a, self.office_treasurer)
        self.env.flush_all()
        self.env.invalidate_all()
        self.assertFalse(self._find_leaks(self.user_treasurer_a, SECRET))

    def test_sees_the_meeting_and_its_own_items(self):
        meeting = self._novice("event.event").search([("id", "=", self.meeting.id)])
        self.assertTrue(meeting.name)
        self.assertEqual(meeting.part_ids.mapped("name"), ["Reading", "Accounts"])
        spec = {"part_ids": {"fields": {"display_name": {}, "degree_id": {"fields": {"display_name": {}}}}}}
        self.assertEqual(len(meeting.web_read(spec)[0]["part_ids"]), 2)

    def test_search_group_and_export(self):
        self.user_secretary_a.group_ids += self.env.ref("base.group_allow_export")
        Part = self._novice("fraternity.meeting.part")
        everything = Part.search([])
        self.assertEqual(len(everything), 2)
        self.assertEqual(Part.search_count([]), 2)
        self.assertFalse(Part.search([("degree_id", "=", self.degree_3.id)]))
        self.assertFalse(Part.name_search(SECRET))
        groups = Part.formatted_read_group([], ["degree_id"], ["__count"])
        self.assertNotIn(self.degree_3.id, [group["degree_id"] and group["degree_id"][0] for group in groups])
        self.assertEqual(sum(group["__count"] for group in groups), 2)
        self.assertNotIn(SECRET, str(Part.formatted_read_group([], ["name"], ["__count"])))
        self.assertNotIn(SECRET, str(everything.export_data(["name", "content", "degree_id"])["datas"]))
        exported = self._novice("event.event").browse(self.meeting.id).export_data(["name", "part_ids/name", "part_ids/content"])
        self.assertIn("Reading", str(exported))
        self.assertNotIn(SECRET, str(exported))

    def test_filters_do_not_answer(self):
        """A filter on another model would say yes or no."""
        for model, path in (
            ("event.event", "part_ids"),
            ("event.registration", "event_id.part_ids"),
            ("fraternity.membership", "registration_ids.event_id.part_ids"),
        ):
            Model = self._novice(model)
            for field, value in (("name", SECRET), ("content", SECRET), ("citation", SECRET), ("display_name", SECRET)):
                self.assertFalse(Model.search([(f"{path}.{field}", "ilike", value)]), f"{model} {path}.{field}")
            self.assertFalse(Model.search([(f"{path}.degree_id", "=", self.degree_3.id)]))
            self.assertFalse(Model.search([(path, "in", self.secret.ids)]), f"{model} {path}")
            self.assertFalse(Model.search([(path, "=", self.secret.id)]), f"{model} {path}")
            self.assertFalse(Model.search([(path, "ilike", SECRET)]))
            # The same filter does find what he may read.
            self.assertTrue(Model.search([(f"{path}.name", "ilike", "Reading")]), model)
        self.assertFalse(self._novice("event.event").search([("minutes_ids.content", "ilike", SECRET)]))
        self.assertFalse(self._novice("event.event").search([("minutes_ids", "in", self.minutes.ids)]))

    def test_a_meeting_with_everything_reserved_looks_empty(self):
        self._install(self.scribe_a, self.lodge_a, self.office_secretary)
        meeting = self._meeting(4, parts=[(f"{SECRET} alone", self.degree_3)])
        self._install(self.novice_a, self.lodge_a, self.office_secretary)
        self.env.flush_all()
        self.env.invalidate_all()
        Event = self._novice("event.event")
        self.assertFalse(Event.search([("id", "=", meeting.id), ("part_ids", "!=", False)]))
        self.assertTrue(Event.search([("id", "=", meeting.id), ("part_ids", "=", False)]))
        self.assertFalse(Event.browse(meeting.id).part_ids)

    def test_reading_and_errors(self):
        for record in (self.secret, self.minutes):
            with self.debug_mode(), self.assertRaises(AccessError) as caught:
                self._as(record, self.user_secretary_a).read(["display_name"])
            self.assertNotIn(SECRET.lower(), str(caught.exception).lower())
            for step in (
                lambda r: r.write({"name": "x"} if "name" in r._fields else {"number": "x"}),
                lambda r: r.unlink(),
                lambda r: r.copy(),
            ):
                with self.assertRaises(AccessError):
                    step(self._as(record, self.user_secretary_a))

    def test_cannot_create_above_the_degree(self):
        with self.assertRaises(AccessError):
            self._novice("fraternity.meeting.part").create({"event_id": self.meeting.id, "name": "x", "degree_id": self.degree_3.id})
        with self.assertRaises(AccessError):
            self._novice("fraternity.minutes").create({"event_id": self.meeting.id, "degree_id": self.degree_3.id})

    def test_attachments_and_messages(self):
        Attachment = self._novice("ir.attachment")
        self.assertFalse(Attachment.search([("res_model", "in", ("fraternity.minutes", "fraternity.meeting.part")), ("name", "ilike", SECRET)]))
        found = self.env["ir.attachment"].sudo().search([("res_model", "=", "fraternity.minutes"), ("res_id", "=", self.minutes.id), ("res_field", "in", [False, "document"])])
        self.assertEqual(len(found), 2)
        for attachment in found:
            with self.assertRaises(AccessError):
                self._as(attachment, self.user_secretary_a).read(["name", "datas"])
        self.assertFalse(self._novice("mail.message").search([("body", "ilike", SECRET)]))
        self.assertFalse(self.env["mail.message"].sudo().search([("body", "ilike", SECRET)]))
        self.assertFalse(self.env["mail.tracking.value"].sudo().search([("new_value_char", "ilike", SECRET)]))

    def test_print_and_copy(self):
        copy = self._novice("event.event").browse(self.meeting.id).copy()
        self.assertEqual(copy.sudo().part_ids.sorted("id").mapped("name"), ["Reading", "Accounts"])

    def test_the_degree_opens_and_closes_it_at_once(self):
        """The rule ends in the users of the degree, so no cache keeps it."""
        portal = self._create_portal_user(self.companion_a)
        membership = self._membership(self.companion_a, self.lodge_a)
        meeting = self.meeting.sudo()
        self.assertNotIn(f"{SECRET} item", [line["title"] for line in meeting._get_portal_agenda(membership, portal)])
        self.assertIn(f"{SECRET} citation", [line["text"] for line in meeting._get_portal_agenda(membership, portal)])
        award = self._give_degree(self.companion_a, self.lodge_a, self.degree_3, self.today)
        self.env.flush_all()
        self.env.invalidate_all()
        self.assertIn(f"{SECRET} item", [line["title"] for line in meeting._get_portal_agenda(membership, portal)])
        award.state = "cancelled"
        self.env.flush_all()
        self.env.invalidate_all()
        self.assertNotIn(f"{SECRET} item", [line["title"] for line in meeting._get_portal_agenda(membership, portal)])

import base64
from datetime import date

from odoo.exceptions import ValidationError
from odoo.tests import HttpCase, tagged

from .common import FraternityCommon
from .test_import import ImportCommon


@tagged("post_install", "-at_install")
class TestInventedOrder(ImportCommon):
    """An order that works in another way, only with its catalogue.

    Two tracks, members without a local body, degrees received together,
    numbers of each body and a degree that requires one of another order.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.garden = env["fraternity.order"].create(
            {"name": "Order of the Garden", "code": "test_garden", "member_term": "Gardener", "body_term": "Orchard"}
        )
        order = {"order_id": cls.garden.id}
        Type = env["fraternity.body.type"]
        cls.type_see = Type.create({**order, "name": "High Garden", "code": "see", "level": "superior", "number_policy": "body"})
        cls.type_orchard = Type.create(
            {**order, "name": "Orchard", "code": "orchard", "number_policy": "body", "parent_type_ids": [(4, cls.type_see.id)]}
        )
        study, rite = env["fraternity.track"].create(
            [{**order, "name": "Lessons", "is_main": True, "sequence": 1}, {**order, "name": "Seasons", "is_main": False, "sequence": 2}]
        )
        Degree = env["fraternity.degree"]
        cls.lesson_1 = Degree.create({"name": "First Lesson", "track_id": study.id, "sequence": 1, "kind": "study"})
        cls.lesson_2 = Degree.create({"name": "Second Lesson", "track_id": study.id, "sequence": 2, "kind": "study"})
        cls.spring = Degree.create(
            {"name": "Spring", "track_id": rite.id, "sequence": 1, "prerequisite_degree_ids": [(4, cls.lesson_1.id)]}
        )
        cls.summer = Degree.create(
            {"name": "Summer", "track_id": rite.id, "sequence": 2, "prerequisite_degree_ids": [(4, cls.spring.id)]}
        )
        cls.autumn = Degree.create(
            {"name": "Autumn", "track_id": rite.id, "sequence": 3, "prerequisite_degree_ids": [(6, 0, (cls.summer | cls.degree_3).ids)]}
        )
        cls.see = cls._create_body("High Garden", "1", cls.type_see)
        cls.orchard = cls._create_body("Orchard of the Hill", "2", cls.type_orchard, cls.see)

    def _direct(self):
        candidate = self.env["fraternity.candidate"].create(
            {"name": "Rosa Prueba Flor", "email": "rosa@example.com", "body_id": self.see.id, "membership_kind": "direct"}
        )
        candidate.action_investigate()
        candidate.action_ballot()
        candidate.action_accept()
        candidate.write({"admission_date": self.today, "admission_degree_id": self.lesson_1.id})
        candidate.action_admit()
        return candidate.membership_id

    def _receive(self, membership, degrees):
        wizard = self.env["fraternity.award.wizard"].create(
            {"membership_ids": [(6, 0, membership.ids)], "degree_ids": [(6, 0, degrees.ids)]}
        )
        awards = self.env["fraternity.degree.award"].search(wizard.action_propose()["domain"])
        awards.action_approve()
        awards.action_done()
        return awards

    def test_member_without_a_local_body(self):
        membership = self._direct()
        self.assertEqual((membership.kind, membership.state, membership.body_id), ("direct", "active", self.see))
        # Later he also joins a local body, with another number.
        local = self._join(membership.member_id, self.orchard, "7", self.today, kind="secondary")
        membership._set_number("7")
        self.assertEqual((membership.number, local.number), ("7", "7"))
        self.assertEqual(membership.standing_id, local.standing_id)

    def test_degrees_received_together_in_two_tracks(self):
        membership = self._direct()
        awards = self._receive(membership, self.summer | self.spring)
        self.assertEqual(awards.mapped("state"), ["done", "done"])
        self.assertEqual(membership.degree_id, self.lesson_1, "Only the main track gives the degree of the member.")
        self._receive(membership, self.lesson_2)
        self.assertEqual(membership.degree_id, self.lesson_2)
        self.assertEqual(membership.member_id._get_degrees(self.garden), self.lesson_1 | self.lesson_2 | self.spring | self.summer)

    def test_degree_that_requires_one_of_another_order(self):
        membership = self._direct()
        self._receive(membership, self.spring | self.summer)
        with self.assertRaises(ValidationError):
            self._receive(membership, self.autumn)
        self._join(membership.member_id, self.lodge_a, "1900")
        self._give_degree(membership.member_id, self.lodge_a, self.degree_3, date(2024, 5, 5))
        self._receive(membership, self.autumn)
        self.assertIn(self.autumn, membership.member_id._get_degrees(self.garden))
        self.assertEqual(self._membership(membership.member_id, self.lodge_a).degree_id, self.degree_3)

    def test_list_with_its_own_degrees_and_numbers(self):
        self._create_member("Lirio Prueba Verde", self.orchard, "12")
        header = ["Full Name", "Member Number", "Kind of Membership", "First Lesson", "Second Lesson"]
        rows = [
            {"Full Name": "Jacinto Prueba Verde", "Member Number": "12", "Kind of Membership": "Direct", "First Lesson": "01/03/2019"},
            {"Full Name": "Narciso Prueba Azul", "Member Number": "13", "Kind of Membership": "direct", "Second Lesson": "2020-03-01"},
        ]
        content = self._csv(rows, header)
        loader = self.env["fraternity.member.loader"]
        memberships, requests, _debts = loader._load_file(self.see, base64.b64encode(content), "garden.csv")
        self.assertEqual(memberships.mapped("number"), ["12", "13"], "The number 12 of the orchard is another one.")
        self.assertFalse(requests)
        self.assertEqual(memberships.mapped("degree_id"), self.lesson_1 | self.lesson_2)
        self.assertEqual(memberships.mapped("kind"), ["direct", "direct"])
        self.assertFalse(loader._load_file(self.see, base64.b64encode(content), "garden.csv")[0])


@tagged("post_install", "-at_install")
class TestTemplateDownload(FraternityCommon, HttpCase):
    def test_download(self):
        self.user_secretary_a.password = "secretary.test"
        self.user_secretary_b.password = "secretary.test"
        wizard = self._as(self.env["fraternity.import.wizard"], self.user_secretary_a).create({"body_id": self.lodge_a.id})
        url = wizard.action_download_template()["url"]
        self.authenticate(self.user_secretary_a.login, "secretary.test")
        response = self.url_open(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content[:2], b"PK")
        self.authenticate(self.user_secretary_b.login, "secretary.test")
        self.assertEqual(self.url_open(url).status_code, 404)

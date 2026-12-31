import uuid

from dateutil.relativedelta import relativedelta

from odoo.exceptions import AccessError, ValidationError
from odoo.tests import tagged

from .common import ExchangeCommon


@tagged("post_install", "-at_install")
class TestRegister(ExchangeCommon):
    """What the Grand Lodge does with the return of a lodge with its own Odoo."""

    def setUp(self):
        super().setUp()
        self.peer, self.other = self._open_peer()
        self.gema = self._person("8001", "Gema Sur Paz")
        self.hugo = self._person("8002", "Hugo Sur Rey")

    def _receive(self, *lines, kind="movements", body=None, **values):
        names = {"movement": [], "degree": [], "officer": [], "count": [], "member": []}
        for name, line in lines:
            names[name].append(line)
        payload = self._return_payload(kind, **names, **values)
        self.env["fraternity.exchange.registry"]._validate("return", payload)
        record = self.env["fraternity.return"]._from_payload(payload, body or self.lodge_c)
        self.assertTrue(record.check_pending)
        record._check_register()
        self.assertFalse(record.check_pending)
        return record

    def _load(self):
        record = self._receive(
            ("movement", self._movement_line(self.gema)),
            ("movement", self._movement_line(self.hugo)),
            *(("degree", self._degree_line(self.gema, degree)) for degree in (self.degree_1, self.degree_2, self.degree_3)),
            ("degree", self._degree_line(self.hugo, self.degree_1)),
        )
        self.assertFalse(record.line_ids.filtered("error"), record.line_ids.mapped("error"))
        self._as(record, self.user_grand).action_accept()
        return record

    def _find(self, person):
        return self.env["fraternity.membership"].with_context(active_test=False).search([("uuid", "=", person["membership_uuid"])])

    def test_first_load(self):
        record = self._load()
        gema = self._find(self.gema)
        self.assertEqual((gema.body_id, gema.state, gema.number, gema.member_name), (self.lodge_c, "active", "8001", "Gema Sur Paz"))
        self.assertEqual((gema.member_id.uuid, gema.degree_id), (self.gema["member_uuid"], self.degree_3))
        self.assertTrue(record.line_ids[0].movement_id)
        message = self.peer.message_ids.filtered(lambda m: m.type == "return.answer")
        self.assertEqual((message.state, message.res_id), ("pending", record.id))

    def test_nothing_enters_before_it_is_accepted(self):
        record = self._receive(("movement", self._movement_line(self.gema)))
        self.assertFalse(self._find(self.gema))
        record._return("No")
        self.assertFalse(self._find(self.gema))

    def test_the_same_facts_twice_change_nothing(self):
        record = self._load()
        lines = [(line.kind, line.data) for line in record.line_ids]
        before = self.env["fraternity.movement"].search_count([("body_id", "=", self.lodge_c.id)])
        again = self._receive(*lines)
        again._accept()
        self.assertEqual(self.env["fraternity.movement"].search_count([("body_id", "=", self.lodge_c.id)]), before)
        self.assertEqual(len(self._find(self.gema).member_id.award_ids), 3)

    def test_the_number_of_somebody_else(self):
        """1001 is Arturo, of the lodge A."""
        record = self._receive(("movement", self._movement_line({**self.gema, "member_number": "1001"})))
        self.assertIn("belongs to another person", record.line_ids.error)
        with self.assertRaises(ValidationError):
            self._as(record, self.user_grand).action_accept()
        self.assertEqual(record.state, "sent")
        # What was found is already written when it is given back.
        wizard = self._as(self.env["fraternity.return.answer.wizard"], self.user_grand).create({"return_id": record.id})
        self.assertIn("belongs to another person", wizard.line_ids.error)

    def test_somebody_who_is_already_in_the_register(self):
        """By number and surname: one person, with a membership in each lodge."""
        person = self._person("1004", "Diego Norte Gil")
        record = self._receive(("movement", self._movement_line(person, membership_kind="secondary")))
        record._accept()
        membership = self._find(person)
        self.assertEqual(membership.member_id, self.novice_a)
        self.assertEqual((membership.state, membership.degree_id), ("active", self.degree_1))

    def test_a_second_principal_membership(self):
        person = self._person("1004", "Diego Norte Gil")
        record = self._receive(("movement", self._movement_line(person)))
        self.assertIn("principal", record.line_ids.error)

    def _admit(self, **values):
        code = self.type_admission.code
        return self._receive(("movement", self._movement_line(self.gema, code, str(self.day), **values)))

    def test_admission_with_the_number_that_was_given(self):
        record = self._admit()
        self.assertIn("was not given", record.line_ids.error)
        request = self.env["fraternity.request"]._from_payload(self._request_payload(), self.lodge_c)
        request._grant("GL-1", {"number": "8001"})
        self._as(record, self.user_grand).action_check_register()
        self.assertFalse(record.line_ids.error)
        record._accept()
        member = self._find(self.gema).member_id
        self.assertEqual((member.name, str(member.birth_date)), ("Gema Sur Paz", "1990-01-01"))

    def test_an_authorization_that_nobody_gave(self):
        self._load()
        line = self._movement_line(self.gema, "relight", str(self.day), authorization="GL-99")
        record = self._receive(("movement", line))
        self.assertIn("must be asked for", record.line_ids.error)
        payload = self._request_payload(kind="movement", subject_uuid=self.gema["member_uuid"], movement_type="relight")
        request = self.env["fraternity.request"]._from_payload(payload, self.lodge_c)
        request._grant("GL-99")
        record._check_register()
        self.assertFalse(record.line_ids.error)

    def test_impossible_movements(self):
        self._load()
        cases = {
            "not a member": self._movement_line(self._person("1", "Nobody Sur"), "resignation", str(self.day)),
            "does not exist": self._movement_line(self.gema, "invented", str(self.day)),
            "has not arrived": self._movement_line(self.gema, "resignation", str(self.today + relativedelta(days=3))),
            "is “Active”": self._movement_line(self.gema, "return", str(self.day)),
            "not in the register": self._movement_line(self.gema, "cancellation", str(self.day), reverses=str(uuid.uuid4())),
        }
        for text, line in cases.items():
            record = self._receive(("movement", line))
            self.assertIn(text, record.line_ids.error or "", text)

    def test_identifiers_of_somebody_else(self):
        """They are not guessed, and even so they open nothing."""
        self._load()
        membership = self._membership(self.master_a, self.lodge_a)
        award, movement = self.master_a.award_ids[0], membership.movement_ids[0]
        ours = {"membership_uuid": membership.uuid, "member_uuid": self.master_a.uuid}
        record = self._receive(
            ("movement", self._movement_line({**self.gema, **ours})),
            ("movement", self._movement_line(self.gema, "resignation", str(self.day), uuid=movement.uuid)),
            ("movement", self._movement_line(self.gema, "cancellation", str(self.day), reverses=movement.uuid)),
            ("degree", self._degree_line(self.gema, self.degree_1, uuid=award.uuid, cancelled=True)),
            ("degree", self._degree_line({**self.gema, **ours}, self.degree_study)),
        )
        self.assertEqual(len(record.line_ids.filtered("error")), 5, record.line_ids.mapped("error"))
        self.assertEqual((award.state, movement.state, membership.state), ("done", "done", "active"))

    def test_a_cancelled_movement(self):
        self._load()
        line = self._movement_line(self.gema, "resignation", str(self.day))
        self._receive(("movement", line))._accept()
        self.assertEqual(self._find(self.gema).state, "ended")
        self._receive(("movement", self._movement_line(self.gema, "cancellation", str(self.today), reverses=line["uuid"])))._accept()
        self.assertEqual(self._find(self.gema).state, "active")

    def test_a_degree_before_its_time(self):
        self._load()
        early = {"day": str(self.today), "initial_load": False}
        self._receive(("movement", self._movement_line(self.hugo, "leave", "2021-01-01", date_end="2021-02-01")))
        award = self._find(self.hugo).member_id.award_ids
        award.date = self.day
        record = self._receive(("degree", self._degree_line(self.hugo, self.degree_2, **early)))
        self.assertIn("months are required", record.line_ids.error)
        record = self._receive(("degree", self._degree_line(self.hugo, self.degree_2, dispensation="D-1", **early)))
        self.assertIn("months are required", record.line_ids.error, "nobody gave that dispensation")
        degree = self.env["fraternity.exchange.document"]._exchange_key(self.degree_2)
        payload = self._request_payload(kind="dispensation", subject_uuid=self.hugo["member_uuid"], degree=degree)
        self.env["fraternity.request"]._from_payload(payload, self.lodge_c)._grant("D-1")
        record._check_register()
        self.assertFalse(record.line_ids.error)
        record._accept()
        self.assertEqual(self._find(self.hugo).degree_id, self.degree_2)

    def _officer(self, person, office, day=None):
        return ("officer", {"uuid": str(uuid.uuid4()), **person, "office": office.code, "date": str(day or self.day), "date_end": None})

    def test_officers_replace_the_previous_ones(self):
        self._load()
        first = self._receive(self._officer(self.gema, self.office_presiding), self._officer(self.hugo, self.office_secretary), kind="officers")
        first._accept()
        terms = self.env["fraternity.office.term"].search([("body_id", "=", self.lodge_c.id), ("state", "=", "active")])
        self.assertEqual(terms.office_id, self.office_presiding | self.office_secretary)
        second = self._receive(self._officer(self.gema, self.office_secretary, self.today), kind="officers", rectifies=first.uuid)
        self.assertFalse(second.line_ids.error)
        second._accept()
        self.assertEqual(first.state, "rectified")
        terms = self.env["fraternity.office.term"].search([("body_id", "=", self.lodge_c.id), ("state", "=", "active")])
        self.assertEqual((terms.office_id, terms.membership_id), (self.office_secretary, self._find(self.gema)))

    def test_incompatible_offices(self):
        self._load()
        record = self._receive(self._officer(self.gema, self.office_presiding), self._officer(self.gema, self.office_treasurer), kind="officers")
        self.assertIn("incompatible", record.line_ids[1].error)
        record = self._receive(self._officer(self.hugo, self.office_presiding), kind="officers")
        self.assertIn("requires the degree", record.line_ids.error)

    def test_annual_return_against_the_register(self):
        self._load()
        line = {**self.gema, "membership_kind": "principal", "state": "leave", "degree": None, "date": None}
        record = self._receive(("count", {"category": "leave", "count": 1}), ("member", line), kind="annual")
        self.assertIn("In the register it is “Active”", record.line_ids[1].error)
        self.assertIn("Hugo Sur Rey", record.register_note)
        with self.assertRaises(ValidationError):
            self._as(record, self.user_grand).action_accept()

    def test_the_number_and_the_standing_of_the_register_go_down(self):
        self._load()
        self.env["fraternity.return"]._collect_register(self.peer)
        messages = self.peer.message_ids.filtered(lambda m: m.type == "register")
        self.assertEqual(len(messages), 1)
        messages.state = "acknowledged"
        self.env["fraternity.return"]._collect_register(self.peer)
        self.assertEqual(len(self.peer.message_ids.filtered(lambda m: m.type == "register")), 1, "only when it changes")
        # Another lodge suspends him in the order: the lodge learns that, and not why.
        membership = self._join(self._find(self.gema).member_id, self.lodge_a, kind="secondary")
        self._move(membership, "fraternity.movement_type_suspension", self.day, reason="Private words", date_end=self.today + relativedelta(months=1))
        self.env["fraternity.return"]._collect_register(self.peer)
        content = self.peer.message_ids.filtered(lambda m: m.type == "register").sorted("id")[-1].sudo().content
        self.assertIn('"standing":"restricted"', content)
        self.assertNotIn("Private words", content)

    def test_only_the_grand_lodge_answers(self):
        record = self._receive(("movement", self._movement_line(self.gema)))
        for user in (self.user_secretary_a, self.user_presiding_a, self.user_supervisor):
            with self.assertRaises(AccessError):
                self._rpc(user, "fraternity.return", "action_accept", record.ids)
            with self.assertRaises(AccessError):
                self._rpc(user, "fraternity.return", "action_check_register", record.ids)

    def test_consultation_copy(self):
        line = {
            "membership_uuid": self.gema["membership_uuid"], "name": "Gema Sur Paz", "number": "8001", "state": "active", "email": "gema@example.com",
            "phone": None, "street": None, "zip": None, "city": None, "balance": 25.0, "overdue": 0, "currency": "EUR",
        }
        payload = {"date": "2026-01-02 02:00:00", "members": [line]}
        self.env["fraternity.exchange.registry"]._validate("copy", payload)
        Snapshot = self.env["fraternity.peer.snapshot"]
        Snapshot._from_payload(payload, self.lodge_c)
        copies = Snapshot._from_payload(payload, self.lodge_c)
        self.assertEqual(self._as(Snapshot, self.user_grand).search([]), copies, "each copy replaces the previous one")
        self.assertFalse(self.env["res.partner"].search([("email", "=", "gema@example.com")]))
        self._load()
        member = self._find(self.gema).member_id
        self._receive(("movement", self._movement_line(self.gema, "resignation", str(self.day))))._accept()
        member._block(self.today)
        self.assertFalse(copies.exists(), "blocked data has no copy")
        self.assertFalse(Snapshot._from_payload(payload, self.lodge_c))

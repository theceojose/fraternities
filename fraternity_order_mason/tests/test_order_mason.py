import base64

from dateutil.relativedelta import relativedelta

from odoo.exceptions import ValidationError
from odoo.tests import tagged

from odoo.addons.fraternity.tests.common import FraternityCommon

M = "fraternity_order_mason."


@tagged("post_install", "-at_install")
class TestOrderMason(FraternityCommon):
    """The same invented jurisdiction, with the catalogue of the module."""

    @classmethod
    def _create_catalogue(cls):
        ref = cls.env.ref
        cls.order = ref(M + "order_masonry")
        cls.type_grand, cls.type_lodge = ref(M + "body_type_grand_lodge"), ref(M + "body_type_lodge")
        cls.degree_1, cls.degree_2, cls.degree_3 = (ref(M + f"degree_{name}") for name in ("apprentice", "fellowcraft", "master"))
        cls.office_presiding, cls.office_secretary, cls.office_treasurer = (
            ref(M + f"office_{name}") for name in ("worshipful_master", "secretary", "treasurer")
        )
        cls.meeting_type = ref(M + "meeting_type_ordinary")

    def _new(self, model, **values):
        return self._as(self.env[model], self.user_secretary_a).create(values)

    def _candidate(self, **values):
        candidate = self._new("fraternity.candidate", name="Emilio Prueba Luz", body_id=self.lodge_a.id, birth_date="1990-05-05", **values)
        candidate.action_investigate()
        candidate.action_ballot()
        candidate.action_accept()
        candidate.write({"admission_date": self.today - relativedelta(months=4), "admission_degree_id": self.degree_1.id})
        return candidate

    def _award(self, membership, degree, day, **values):
        award = self._new("fraternity.degree.award", membership_id=membership.id, degree_id=degree.id, date=day, **values)
        self._as(award, self.user_presiding_a).action_approve()
        award.action_done()
        return award

    def test_from_candidate_to_master(self):
        candidate = self._candidate()
        with self.assertRaises(ValidationError):  # the number goes before the ceremony
            candidate.action_admit()
        candidate._set_received_number("1500", "GL 15/2026")
        candidate.action_admit()
        membership = candidate.membership_id
        self.assertEqual(membership.movement_ids.type_id, self.env.ref(M + "movement_type_initiation"))
        self.assertEqual((membership.degree_id, membership.number), (self.degree_1, "1500"))
        since = candidate.admission_date
        with self.assertRaises(ValidationError):
            self._award(membership, self.degree_2, since + relativedelta(months=2))
        self._award(membership, self.degree_2, since + relativedelta(months=3))
        with self.assertRaises(ValidationError) as caught:
            self._award(membership, self.degree_3, self.today)
        self.assertIn("Gran Maestro", str(caught.exception))
        self._award(membership, self.degree_3, self.today, dispensation=True, dispensation_reason="Reason", dispensation_ref="GM 2/2026")
        self.assertEqual(membership.degree_id, self.degree_3)

    def test_each_step_uses_the_type_of_the_order(self):
        Type = self.env["fraternity.movement.type"]
        expected = {
            "admission": "initiation",
            "affiliation": "affiliation",
            "transfer_in": "transfer_in",
            "transfer_out": "transfer_out",
            "resignation": "resignation",
            "leave": "leave",
            "return": "return",
            "suspension": "suspension",
            "exclusion": "removal_debt",
            "expulsion": "expulsion",
            "reinstatement": "reinstatement",
            "death": "death",
        }
        for kind, name in expected.items():
            self.assertEqual(Type._find(kind, self.order), self.env.ref(M + f"movement_type_{name}"), kind)
        general = Type._available_for(self.order).filtered(lambda t: not t.order_id)
        self.assertEqual(set(general.mapped("kind")), {"initial", "cancellation"})

    def test_secondary_affiliation_is_only_reported(self):
        wizard = self._as(self.env["fraternity.affiliate.wizard"], self.user_secretary_b).create(
            {"body_id": self.lodge_b.id, "number": "1004", "surname": "Gil"}
        )
        wizard.action_affiliate()
        membership = self._membership(self.novice_a, self.lodge_b)
        self.assertEqual((membership.state, membership.kind), ("active", "secondary"))
        self.assertEqual(membership.movement_ids.type_id, self.env.ref(M + "movement_type_affiliation"))

    def test_transfer(self):
        transfer = self._new(
            "fraternity.transfer", membership_id=self._membership(self.novice_a, self.lodge_a).id, destination_number="34"
        )
        transfer.action_request()
        self._as(transfer, self.user_secretary_b).action_accept()
        self.assertEqual(self._membership(self.novice_a, self.lodge_a).state, "ended")
        self.assertEqual(self._membership(self.novice_a, self.lodge_b).state, "active")

    def _wait_and_authorize(self, movement):
        self.assertEqual(movement.state, "waiting")
        movement.write({"authorization_ref": "GM 5/2026", "authorization_date": self.today})
        movement.action_confirm()
        self.assertEqual(movement.state, "done")

    def _movement(self, membership, name, day=None, **values):
        movement = self._new(
            "fraternity.movement", membership_id=membership.id, type_id=self.env.ref(M + f"movement_type_{name}").id,
            date_effective=day or self.today, **values
        )
        movement.action_confirm()
        return movement

    def test_leaving_and_coming_back(self):
        membership = self._membership(self.novice_a, self.lodge_a)
        self._movement(membership, "resignation", self.today - relativedelta(months=1))
        self.assertEqual(membership.state, "ended")
        movement = self._movement(membership, "reinstatement")
        self.assertEqual(membership.state, "ended")
        self._wait_and_authorize(movement)
        self.assertEqual(membership.state, "active")

    def test_temporary_leave(self):
        membership = self._membership(self.novice_a, self.lodge_a)
        start = self.today - relativedelta(months=14)
        with self.assertRaises(ValidationError):
            self._movement(membership, "leave", start, date_end=start + relativedelta(months=13))
        self._movement(membership, "leave", start, date_end=start + relativedelta(months=12))
        self.assertEqual((membership.state, membership.bears_dues, membership.keeps_portal), ("leave", False, True))
        second = start + relativedelta(months=12)
        self._movement(membership, "leave", second, date_end=second + relativedelta(months=12))
        with self.assertRaises(ValidationError):
            self._movement(membership, "leave", date_end=self.today + relativedelta(months=6))
        self._movement(membership, "dormant")
        self.assertEqual((membership.state, membership.standing_id.sudo().state), ("ended", "dormant"))

    def test_expulsion_and_death_reach_the_other_lodge(self):
        in_a, in_b = self._membership(self.purser_a, self.lodge_a), self._membership(self.purser_a, self.lodge_b)
        movement = self._movement(in_a, "expulsion", reason="Reason")
        self.assertTrue(in_b.can_attend)
        self._wait_and_authorize(movement)
        self.assertEqual(in_a.state, "ended")
        self.assertFalse(in_b.can_attend)
        novice = self._membership(self.novice_a, self.lodge_a)
        self._movement(novice, "death")
        self.assertEqual((novice.state, novice.public_state), ("ended", "deceased"))

    def test_arrival_from_another_obedience(self):
        for name in ("affiliation_other", "regularization"):
            with self.subTest(name):
                wizard = self._new(
                    "fraternity.member.add.wizard", body_id=self.lodge_a.id, name=f"Emilio Prueba {name}", from_outside=True,
                    type_id=self.env.ref(M + f"movement_type_{name}").id, date_joined=self.today,
                    degree_line_ids=[(0, 0, {"degree_id": self.degree_3.id, "date": "2015-05-05"})],
                )
                request = self._as(self.env["fraternity.entry.request"], self.user_secretary_a).browse(wizard.action_add()["res_id"])
                self.assertEqual((request.state, request.authority), ("waiting", "Gran Maestro"))
                self.assertFalse(self.env["fraternity.member"].search([("name", "=", request.name)]))
                request.write({"authorization_ref": "GM 8/2026", "authorization_date": self.today})
                request.action_confirm()
                self.assertEqual((request.membership_id.state, request.membership_id.degree_id), ("active", self.degree_3))

    def test_one_office_in_each_lodge(self):
        """And another in another lodge, as somebody of both may have."""
        warden = self.env.ref(M + "office_senior_warden")
        term = self._new("fraternity.office.term", membership_id=self._membership(self.scribe_a, self.lodge_a).id, office_id=warden.id)
        with self.assertRaises(ValidationError):
            term.action_install()
        novice = self._new("fraternity.office.term", membership_id=self._membership(self.novice_a, self.lodge_a).id, office_id=warden.id)
        with self.assertRaises(ValidationError):  # he is not a master
            novice.action_install()
        self._install(self.purser_a, self.lodge_b, self.env.ref(M + "office_orator"))

    def test_list_in_spanish(self):
        """What a secretary writes, with the titles of the template."""
        self.env["res.lang"]._activate_lang("es_ES")
        loader = self.env["fraternity.member.loader"].with_context(lang="es_ES")
        titles = loader._get_columns(self.order)
        ended = dict(loader.env["fraternity.membership"]._fields["state"]._description_selection(loader.env))["ended"]
        header = [titles[key] for key in ("name", "number", "state", "state_date", "reason")] + ["Aprendiz", "MAESTRO"]
        row = ["Emilio Prueba Luz", "1600", ended, "30/06/2020", "transito al oriente eterno", "01/02/2001", "01/02/2003"]
        content = "\n".join((";".join(header), ";".join(row)))
        # It is read even if the user works in another language.
        loader = self.env["fraternity.member.loader"]
        membership = loader._load_file(self.lodge_a, base64.b64encode(content.encode()), "lista.csv")[0]
        self.assertEqual((membership.state, membership.public_state, membership.degree_id), ("ended", "deceased", self.degree_3))

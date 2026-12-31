"""What a user could do with the requests of his own browser.

Each case was possible before. ``_rpc`` calls as the web client does, so only
public methods and no superuser.
"""

from datetime import timedelta

from dateutil.relativedelta import relativedelta

from odoo import fields
from odoo.exceptions import AccessDenied, UserError, ValidationError
from odoo.tests import new_test_user, tagged

from .common import CANARY, FraternityCommon


@tagged("post_install", "-at_install")
class TestAttacks(FraternityCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.in_a = cls._membership(cls.novice_a, cls.lodge_a)
        cls.in_b = cls._membership(cls.master_b, cls.lodge_b)
        cls.resignation = cls.env.ref("fraternity.movement_type_resignation")

    def _refused(self, *args, error=UserError, **kwargs):
        with self.assertRaises(error) as caught, self.env.cr.savepoint():
            self._rpc(*args, **kwargs)
        self.env.invalidate_all()
        self.assertNotIn(CANARY.lower(), str(caught.exception).lower())
        return caught.exception

    # References to records of another body ----------------------------------

    def test_a_form_does_not_show_a_foreign_member(self):
        """Numbers are consecutive: this read the whole roll of the order."""
        spec = {"member_name": {}, "member_number": {}, "degree_history": {}}
        self._refused(
            self.user_secretary_a, "fraternity.transfer", "onchange", [], {"membership_id": self.in_b.id}, ["membership_id"], spec
        )

    def test_nobody_brings_a_foreign_member_to_his_body(self):
        """A pending membership opened the whole file of any person."""
        self._refused(
            self.user_secretary_a,
            "fraternity.membership",
            "create",
            [{"member_id": self.master_b.id, "body_id": self.lodge_a.id, "kind": "honorary"}],
        )

    def test_records_are_not_moved_to_another_body(self):
        user = self.user_secretary_a
        [draft] = self._rpc(
            user, "fraternity.movement", "create", [{"membership_id": self.in_a.id, "type_id": self.resignation.id}]
        )
        self._refused(user, "fraternity.movement", "write", [draft], {"membership_id": self.in_b.id})
        [award] = self._rpc(
            user, "fraternity.degree.award", "create", [{"membership_id": self.in_a.id, "degree_id": self.degree_2.id}]
        )
        self._refused(user, "fraternity.degree.award", "write", [award], {"membership_id": self.in_b.id})

    def test_calculated_fields_are_not_written(self):
        user, company = self.user_secretary_a, self.lodge_b.company_id
        for values in ({"can_attend": True}, {"number": "9999"}, {"degree_id": self.degree_3.id}, {"blocked": True}):
            self._refused(user, "fraternity.membership", "write", self.in_a.ids, values)
        for values in ({"company_id": self.lodge_a.company_id.id}, {"kind": "death"}, {"blocked": True}):
            self._refused(user, "fraternity.movement", "write", self.in_a.movement_ids.ids, values)
        self._refused(user, "fraternity.member", "write", self.purser_a.ids, {"company_ids": [(3, company.id)]})
        self._refused(user, "res.partner", "write", self.purser_a.partner_id.ids, {"fraternity_company_ids": [(3, company.id)]})
        self.assertIn(company, self.purser_a.company_ids)

    def test_an_identity_number_does_not_tell_who_is_a_member(self):
        self.master_b.partner_id.vat = "X1234567X"
        answer = self._rpc(
            self.user_secretary_a,
            "res.partner",
            "onchange",
            [],
            {"vat": "X1234567X"},
            ["vat"],
            {"same_vat_partner_id": {"fields": {"display_name": {}}}},
        )
        self.assertFalse(answer["value"].get("same_vat_partner_id"))
        partner = self.env["res.partner"].with_user(self.user_secretary_a).create({"name": "x", "vat": "X1234567X"})
        self.assertFalse(partner.same_vat_partner_id)

    def test_nobody_writes_to_the_members_of_another_body(self):
        user, partner = self.user_secretary_a, self.master_b.partner_id
        self._refused(user, "fraternity.membership", "message_subscribe", self.in_a.ids, partner_ids=partner.ids)
        self._refused(user, "fraternity.membership", "message_post", self.in_a.ids, body="x", partner_ids=partner.ids)
        self._refused(user, "fraternity.membership", "message_post", self.in_a.ids, body="x", author_id=partner.id)
        self._refused(user, "fraternity.membership", "message_notify", self.in_a.ids, body="x", partner_ids=partner.ids)
        for values in (
            {"channel_member_ids": [(0, 0, {"partner_id": partner.id})]},
            {"channel_partner_ids": [(4, partner.id)]},
            {"channel_partner_ids": [(6, 0, partner.ids)]},
        ):
            self._refused(user, "discuss.channel", "create", [{"name": "x", "channel_type": "group", **values}])
        [channel] = self._rpc(user, "discuss.channel", "create", [{"name": "x", "channel_type": "group"}])
        self._refused(user, "discuss.channel", "add_members", [channel], partner_ids=partner.ids)

    def test_the_secretary_writes_to_his_own_members(self):
        """The chatter failed: Odoo reads the contact of its robot."""
        membership = self._as(self.in_a, self.user_secretary_a)
        self.assertIsInstance(membership._message_get_suggested_recipients(no_create=True), list)
        partner = self.novice_a.partner_id
        self._rpc(self.user_secretary_a, "fraternity.membership", "message_post", self.in_a.ids, body="Hello", partner_ids=partner.ids)
        self.assertIn(partner, self.in_a.message_ids[:1].partner_ids)

    def test_a_channel_does_not_take_a_whole_group(self):
        """All the users of all the lodges would join it by themselves."""
        groups = [(4, self.env.ref("base.group_user").id)]
        self._refused(self.user_secretary_a, "discuss.channel", "create", [{"name": "x", "group_ids": groups}])
        [channel] = self._rpc(self.user_secretary_a, "discuss.channel", "create", [{"name": "x", "channel_type": "channel"}])
        self._refused(self.user_secretary_a, "discuss.channel", "write", [channel], {"group_ids": groups})

    def test_the_channel_of_all_the_users_stays_empty(self):
        """Reopening a user filled the archived channel of the whole company."""
        self.access_secretary_a.action_close()
        self.access_secretary_a.action_open()
        self.assertFalse(self.env.ref("mail.channel_all_employees").channel_member_ids)

    # Protected states -------------------------------------------------------

    def test_defaults_do_not_choose_a_state(self):
        """They come from the context, or from "Set as default"."""
        user = self.user_secretary_a
        cases = (
            ("fraternity.candidate", "state", "accepted", {"name": "x", "body_id": self.lodge_a.id}, "petition"),
            ("fraternity.movement", "state", "done", {"membership_id": self.in_a.id, "type_id": self.resignation.id}, "draft"),
            ("fraternity.degree.award", "state", "done", {"membership_id": self.in_a.id, "degree_id": self.degree_3.id}, "draft"),
            ("fraternity.office.term", "state", "active", {"membership_id": self.in_a.id, "office_id": self.office_secretary.id}, "draft"),
            ("fraternity.transfer", "state", "accepted", {"membership_id": self.in_a.id, "destination_number": "34"}, "draft"),
        )
        for model, field, value, values, expected in cases:
            [record] = self._rpc(user, model, "create", [values], context={f"default_{field}": value})
            self.assertEqual(self.env[model].browse(record)[field], expected, model)
            self._rpc(user, "ir.default", "set", model, field, value, True)
            [record] = self._rpc(user, model, "create", [values])
            self.assertEqual(self.env[model].browse(record)[field], expected, model)
        [candidate] = self._rpc(
            user, "fraternity.candidate", "create", [cases[0][3]], context={"default_blocked": True, "default_company_id": self.lodge_b.company_id.id}
        )
        candidate = self.env["fraternity.candidate"].browse(candidate)
        self.assertEqual((candidate.blocked, candidate.company_id), (False, self.lodge_a.company_id))

    def test_defaults_of_the_secretary_do_not_reach_the_new_member(self):
        user = self.user_secretary_a
        candidate = self.env["fraternity.candidate"].create(
            {"name": "Hugo Prueba", "body_id": self.lodge_a.id, "state": "accepted", "number": "1600", "admission_date": self.today}
        )
        self._rpc(user, "ir.default", "set", "res.partner", "comment", "note of the lodge", True)
        self._rpc(user, "fraternity.candidate", "action_admit", candidate.ids)
        self.assertFalse(candidate.membership_id.member_id.partner_id.comment)

    def test_a_default_value_does_not_create_an_administrator(self):
        """A default also applies where a method works as the superuser: a
        contact with a child contact with a user, and whoever added a member
        had an administrator of the whole system."""
        user = self.user_secretary_a
        login = {"name": "x", "login": "evil", "group_ids": [[6, 0, self.env.ref("base.group_system").ids]]}
        children = [[0, 0, {"name": "x", "user_ids": [[0, 0, login]]}]]
        self._refused(user, "ir.default", "set", "res.partner", "child_ids", children, True)
        self._refused(user, "ir.default", "set", "res.partner", "category_id", [[0, 0, {"name": "x"}]], True)
        self._rpc(user, "ir.default", "set", "res.partner", "category_id", [], True)  # choosing is allowed
        # And were it there, the contact of a member does not look at it.
        for field, value in (("child_ids", children), ("comment", "note of the lodge")):
            self.env["ir.default"].sudo().set("res.partner", field, value, user_id=user.id)
        [wizard] = self._rpc(
            user, "fraternity.member.add.wizard", "create", [{"name": "Hugo Prueba Sol", "date_joined": "2020-01-01", "number": "1700"}]
        )
        self._rpc(user, "fraternity.member.add.wizard", "action_add", [wizard])
        partner = self.env["fraternity.member"].search([("name", "=", "Hugo Prueba Sol")]).partner_id
        self.assertTrue(partner)
        self.assertFalse(partner.comment or partner.child_ids)
        self.assertFalse(self.env["res.users"].search([("login", "=", "evil")]))

    def test_a_filter_does_not_tell_who_uses_the_portal(self):
        portal = self._create_portal_user(self.purser_a, self.lodge_b)
        partner = self.purser_a.partner_id
        for user in (self.user_secretary_a, self.user_treasurer_a, self.user_presiding_a):
            for condition in (
                ("user_ids", "!=", False),
                ("user_ids", "in", portal.ids),
                ("user_ids.company_ids", "in", self.lodge_b.company_id.ids),
                ("user_ids", "any", [("company_ids", "in", self.lodge_b.company_id.ids)]),
                ("user_ids.login", "ilike", "portal"),
            ):
                self.assertFalse(self._rpc(user, "res.partner", "search", [("id", "=", partner.id), condition]), condition)
                members = [("id", "=", self.purser_a.id), ("partner_id", "any", [condition])]
                self.assertFalse(self._rpc(user, "fraternity.member", "search", members), condition)
            self.assertTrue(self._rpc(user, "res.partner", "search", [("id", "=", partner.id), ("user_ids", "=", False)]))
        # Whoever is not a member is found as always.
        officer = self.user_presiding_a.partner_id
        domain = [("id", "=", officer.id), ("user_ids.login", "=", self.user_presiding_a.login)]
        self.assertTrue(self._rpc(self.user_secretary_a, "res.partner", "search", domain))

    def test_a_filter_does_not_read_the_history_of_a_contact(self):
        """Letter by letter, it read what the secretary of another body wrote."""
        partner = self.purser_a.partner_id
        partner._message_log(body="Zzhistory of lodge B")
        partner.with_user(self.user_secretary_b).sudo().activity_schedule(
            "mail.mail_activity_data_todo", summary="Zzhistory", user_id=self.user_secretary_b.id
        )
        self.env.flush_all()
        for user in (self.user_secretary_a, self.user_presiding_a):
            for condition in (("message_ids.body", "ilike", "zzhist"), ("activity_ids.summary", "ilike", "zzhist")):
                domain = [("id", "=", partner.id), condition]
                self.assertFalse(self._rpc(user, "res.partner", "search", domain), condition)

    def test_a_recorded_movement_is_closed(self):
        movement = self._move(self.in_a, "fraternity.movement_type_leave", date_end=self.today)
        self._refused(self.user_secretary_a, "fraternity.movement", "write", movement.ids, {"authorization_ref": "x"})
        term = self.scribe_a.term_ids
        self._refused(self.user_secretary_a, "fraternity.office.term", "write", term.ids, {"date_start": "2001-01-01"})

    def test_a_requested_transfer_does_not_change_person(self):
        user = self.user_secretary_a
        [transfer] = self._rpc(
            user, "fraternity.transfer", "create", [{"membership_id": self.in_a.id, "destination_number": "34"}]
        )
        self._rpc(user, "fraternity.transfer", "action_request", [transfer])
        other = self._membership(self.master_a, self.lodge_a)
        self._refused(user, "fraternity.transfer", "write", [transfer], {"membership_id": other.id})
        self._refused(user, "fraternity.transfer", "write", [transfer], {"answer": "x"})
        self._rpc(user, "fraternity.transfer", "write", [transfer], {"reason": "Moves house"})

    def test_the_secretary_does_not_move_his_body(self):
        """Hanging from another body showed it; its number received its transfers."""
        for values in (
            {"parent_id": False},
            {"type_id": self.type_grand.id},
            {"number": "34"},
            {"company_id": self.lodge_b.company_id.id},
            {"member_number_mode": "auto"},
            {"retention_months": 0},
            {"state": "closed"},
        ):
            self._refused(self.user_secretary_a, "fraternity.body", "write", self.lodge_a.ids, values)
        self._rpc(self.user_secretary_a, "fraternity.body", "write", self.lodge_a.ids, {"meeting_place": "Hall 2"})

    def test_an_access_is_not_opened_by_hand(self):
        manager = new_test_user(
            self.env, login="manager.test", groups="fraternity.group_manager", company_id=self.lodge_a.company_id.id
        )
        self._refused(manager, "fraternity.access", "write", self.access_secretary_a.ids, {"user_id": manager.id})
        self._refused(manager, "fraternity.access", "write", self.access_secretary_a.ids, {"state": "closed"})
        # Whoever configures the system does not read who holds each office.
        self._refused(manager, "fraternity.access", "read", self.access_secretary_a.ids, ["member_id"])
        self._refused(manager, "fraternity.access", "read", self.access_secretary_a.ids, ["term_id"])

    # What the bodies of a shared member say of each other ------------------

    def test_a_shared_record_does_not_say_who_changed_it(self):
        self._rpc(self.user_secretary_b, "fraternity.member", "write", self.purser_a.ids, {"phone": "600 000 001"})
        self._rpc(
            self.user_secretary_b,
            "fraternity.movement",
            "action_confirm",
            self.env["fraternity.movement"].create(
                {
                    "membership_id": self._membership(self.purser_a, self.lodge_b).id,
                    "type_id": self.env.ref("fraternity.movement_type_suspension").id,
                    "reason": "x",
                }
            ).ids,
        )
        user = self.user_secretary_a
        in_a = self._membership(self.purser_a, self.lodge_a)
        self.assertEqual(in_a.public_state, "restricted")
        for record in (self.purser_a, self.purser_a.partner_id, self.purser_a.standing_ids, in_a):
            self._refused(user, record._name, "read", record.ids, ["write_uid"])
            self._refused(user, record._name, "search", [("write_uid", "=", self.user_secretary_b.id)])
        # Nor what changed in A by itself: his access as treasurer is paused.
        self.assertEqual(self.access_treasurer_a.state, "paused")
        for model in ("fraternity.access", "fraternity.office.term", "fraternity.movement", "mail.activity"):
            touched = ["|", ("create_uid", "=", self.user_secretary_b.id), ("write_uid", "=", self.user_secretary_b.id)]
            self.assertFalse(self._rpc(user, model, "search", touched), model)
        partner = self.purser_a.partner_id
        self.assertFalse(
            self._rpc(user, "mail.message", "search_read", [("model", "=", "res.partner"), ("res_id", "=", partner.id)], ["author_id"])
        )
        tasks = in_a.activity_ids.filtered(lambda a: a.user_id == user)
        self.assertTrue(tasks)
        self.assertFalse(tasks.create_uid & self.user_secretary_b)

    def test_a_shared_record_does_not_say_in_which_bodies(self):
        user, company = self.user_secretary_a, self.lodge_b.company_id
        portal = self._create_portal_user(self.purser_a)
        for record, name in (
            (self.purser_a, "company_ids"),
            (self.purser_a.standing_ids, "company_ids"),
            (self.purser_a.partner_id, "fraternity_company_ids"),
            (self.purser_a.partner_id, "fraternity_owner_company_id"),
            (self.grand, "visible_company_ids"),
        ):
            self._refused(user, record._name, "read", record.ids, [name])
            self._refused(user, record._name, "search_count", [(name, "in", company.ids)])
        self.assertFalse(self._rpc(user, "res.users", "search", [("id", "=", portal.id)]))
        self.assertFalse(self._rpc(user, "res.users", "search", [("company_ids", "in", company.ids), ("share", "=", True)]))

    def test_nothing_is_written_on_the_contact_of_a_member(self):
        user, partner = self.user_secretary_a, self.purser_a.partner_id
        for values in ({"comment": "<p>x</p>"}, {"active": False}, {"company_id": self.lodge_a.company_id.id}, {"ref": "x"}):
            self._refused(user, "res.partner", "write", partner.ids, values)
        self._refused(user, "fraternity.member", "write", self.purser_a.ids, {"active": False})
        self._refused(user, "res.partner", "message_post", partner.ids, body="x", message_type="notification")
        for model, record in (("res.partner", partner), ("fraternity.member", self.purser_a)):
            self._refused(user, "ir.attachment", "create", [{"name": "x", "res_model": model, "res_id": record.id}])
            attachment = self.env["ir.attachment"].create({"name": "x", "raw": b"x", "res_model": model, "res_id": record.id})
            self._refused(user, "ir.attachment", "read", attachment.ids, ["name"])
            for domain in ([("id", "=", attachment.id)], [("res_model", "=", model), ("res_id", "=", record.id)]):
                self.assertFalse(self._rpc(user, "ir.attachment", "search", domain))
        values = {"res_model_id": self.env["ir.model"]._get_id("res.partner"), "res_id": partner.id, "summary": "x"}
        self._refused(user, "mail.activity", "create", [values])
        # An ordinary contact works as always.
        [supplier] = self._rpc(user, "res.partner", "create", [{"name": "Candles Ltd", "comment": "Every June"}])
        self._rpc(user, "res.partner", "message_post", [supplier], body="x")
        self._rpc(user, "ir.attachment", "create", [{"name": "x", "res_model": "res.partner", "res_id": supplier}])
        self.assertTrue(self._rpc(user, "ir.attachment", "search", [("res_model", "=", "res.partner"), ("res_id", "=", supplier)]))

    def test_the_files_of_the_superior_body_are_its_own(self):
        user = self.user_secretary_a
        attachment = self.env["ir.attachment"].create(
            {"name": "x", "raw": b"x", "res_model": "fraternity.body", "res_id": self.grand.id}
        )
        self._refused(user, "ir.attachment", "read", attachment.ids, ["name"])
        self.assertFalse(self._rpc(user, "ir.attachment", "search", [("res_model", "=", "fraternity.body")]))

    def test_a_contact_with_notes_or_a_company_becomes_shared(self):
        partner = self.env["res.partner"].create({"name": "x", "comment": "<p>note</p>"})
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            self.env["fraternity.member"].create({"partner_id": partner.id})
        partner.write({"comment": False, "company_id": self.lodge_b.company_id.id, "user_id": self.user_secretary_b.id})
        self.env["fraternity.member"].create({"partner_id": partner.id})
        self.assertFalse(partner.company_id or partner.user_id)

    def test_whoever_left_for_another_body_is_not_followed(self):
        member = self.novice_a
        self._move(self.in_a, "fraternity.movement_type_resignation", self.today - relativedelta(months=2))
        self.assertIn(self.lodge_a.company_id, member.company_ids)  # somebody has to be able to block the data
        self._join(member, self.lodge_b, since=self.today - relativedelta(months=1))
        self._give_degree(member, self.lodge_b, self.degree_2, self.today)
        user = self.user_secretary_a
        self._refused(user, "fraternity.member", "read", member.ids, ["name"])
        [line] = self._rpc(
            user, "fraternity.membership", "read", self.in_a.ids, ["member_name", "degree_history", "degree_id", "public_state"]
        )
        self.assertEqual(line["member_name"], "Diego Norte Gil")
        self.assertIn(self.degree_1.name, line["degree_history"])
        self.assertNotIn(self.degree_2.name, line["degree_history"])
        self.assertEqual(line["degree_id"][0], self.degree_1.id)
        self.assertFalse(line["public_state"])
        in_b = self._membership(member, self.lodge_b)
        self.assertEqual((in_b.degree_id, in_b.public_state), (self.degree_2, "active"))

    def test_the_destination_forgets_a_transfer_that_was_refused(self):
        transfer = self.env["fraternity.transfer"].create({"membership_id": self.in_a.id, "destination_number": "34"})
        transfer.with_user(self.user_secretary_a).action_request()
        self.assertFalse(self.lodge_b.activity_ids.create_uid & self.user_secretary_a)
        self._rpc(self.user_secretary_b, "fraternity.transfer", "read", transfer.ids, ["member_name"])
        action = self._rpc(self.user_secretary_b, "fraternity.transfer", "action_refuse", transfer.ids)
        self.assertEqual(action["res_model"], "fraternity.transfer")
        self.assertFalse(self._rpc(self.user_secretary_b, "fraternity.transfer", "search", [("id", "=", transfer.id)]))

    def test_the_destination_does_not_learn_the_reasons_of_the_origin(self):
        transfer = self.env["fraternity.transfer"].create({"membership_id": self.in_a.id, "destination_number": "34"})
        transfer.action_request()
        self.env.ref("fraternity.movement_type_transfer_out").max_months = 3  # any reason of the body of origin
        error = self._refused(self.user_secretary_b, "fraternity.transfer", "action_accept", transfer.ids, error=ValidationError)
        self.assertIn("body of origin", str(error))
        self.assertNotIn("Write until", str(error))
        self.env.ref("fraternity.movement_type_transfer_out").max_months = 0
        self._rpc(self.user_secretary_b, "fraternity.transfer", "action_accept", transfer.ids)
        departure = self.in_a.movement_ids.filtered(lambda m: m.kind == "transfer_out")
        self.assertNotIn(self.user_secretary_b.partner_id, departure.message_partner_ids)

    def test_numbering_is_of_each_body(self):
        self.type_lodge.number_policy = "body"
        self.lodge_b._next_member_number()
        self.assertFalse(self._rpc(self.user_secretary_a, "ir.sequence", "search", [("id", "=", self.lodge_b.member_sequence_id.id)]))
        self._refused(self.user_secretary_a, "ir.sequence", "next_by_id", self.lodge_b.member_sequence_id.ids)

    def test_a_search_shared_with_everybody_stays_in_the_body(self):
        values = {"name": "Our seniors", "model_id": "res.partner", "user_ids": False}
        [shared] = self._rpc(self.user_secretary_a, "ir.filters", "create", [values])
        names = [line["name"] for line in self._rpc(self.user_treasurer_a, "ir.filters", "get_filters", "res.partner")]
        self.assertIn("Our seniors", names)
        self.assertFalse(self._rpc(self.user_secretary_b, "ir.filters", "search", [("id", "=", shared)]))

    # Finding people out ----------------------------------------------------

    def test_affiliation_does_not_allow_trying_numbers(self):
        wizard = self._as(self.env["fraternity.affiliate.wizard"], self.user_secretary_b)
        wizard = wizard.create({"body_id": self.lodge_b.id, "number": "1", "surname": "Norte"})
        self.addCleanup(wizard._get_attempts().clear)
        wizard._get_attempts().clear()
        for _attempt in range(wizard.MAX_ATTEMPTS):
            with self.assertRaises(ValidationError):
                wizard.action_affiliate()
        wizard.write({"number": "1004", "surname": "Gil"})
        with self.assertRaises(UserError) as caught:
            wizard.action_affiliate()
        self.assertIn("Too many attempts", str(caught.exception))

    def test_the_email_of_another_user_is_not_changed(self):
        """Whoever receives the link to set a password owns the access."""
        self._refused(self.user_secretary_a, "res.partner", "write", self.user_presiding_a.partner_id.ids, {"email": "x@example.com"})
        self._create_portal_user(self.novice_a)
        self._refused(self.user_secretary_a, "res.partner", "write", self.novice_a.partner_id.ids, {"email": "x@example.com"})
        self._refused(self.user_secretary_a, "fraternity.member", "write", self.novice_a.ids, {"email": "x@example.com"})

    def test_nobody_writes_expressions_in_a_template(self):
        """With them any user would read the whole database."""
        self.assertFalse(self.user_secretary_a.has_group("mail.group_mail_template_editor"))
        values = {
            "name": "x",
            "model_id": self.env["ir.model"]._get_id("fraternity.membership"),
            "subject": "{{ object.sudo().search([]).mapped('member_name') }}",
        }
        self._refused(self.user_secretary_a, "mail.template", "create", [values])

    # Supervision ------------------------------------------------------------

    def test_supervision_writes_nothing(self):
        """Not even as a follower, which gives Odoo's right to post."""
        user = self.user_supervisor
        self._refused(user, "fraternity.membership", "message_subscribe", self.in_a.ids, partner_ids=user.partner_id.ids)
        self._refused(user, "fraternity.membership", "message_post", self.in_a.ids, body="x")
        activity = {"res_model_id": self.env["ir.model"]._get_id("fraternity.membership"), "res_id": self.in_a.id}
        self._refused(user, "mail.activity", "create", [{**activity, "summary": "x"}])
        self._refused(user, "ir.attachment", "create", [{"name": "x", "res_model": "fraternity.membership", "res_id": self.in_a.id}])
        for model in self.env.registry:
            if model.startswith("fraternity.") and not self.env[model]._abstract and not self.env[model]._transient:
                for operation in ("create", "write", "unlink"):
                    self.assertFalse(self.env[model].with_user(user).has_access(operation), model)
        with self.assertRaises(ValidationError):
            user.group_ids |= self.env.ref("base.group_partner_manager")

    # Blocking and erasure --------------------------------------------------

    def test_blocked_data_is_hidden_in_every_corner(self):
        member, in_a, user = self.novice_a, self.in_a, self.user_secretary_a
        portal = self._create_portal_user(member)
        candidate = self.env["fraternity.candidate"].create(
            {"name": member.name, "email": member.email, "body_id": self.lodge_a.id, "state": "admitted", "membership_id": in_a.id}
        )
        for record in (in_a, candidate):
            self._rpc(user, record._name, "message_post", record.ids, body="About Diego", partner_ids=self.user_presiding_a.partner_id.ids)
            record.activity_schedule("mail.mail_activity_data_todo", summary="Diego", user_id=user.id)
        messages = in_a.message_ids | candidate.message_ids
        self._move(in_a, "fraternity.movement_type_resignation")
        [wizard] = self._rpc(user, "fraternity.block.wizard", "create", [{"member_id": member.id}])
        self._rpc(user, "fraternity.block.wizard", "action_block", [wizard])
        for reader in (user, self.user_presiding_a, self.user_supervisor):
            for model, ids in (
                ("fraternity.membership", in_a.ids),
                ("res.users", portal.ids),
                ("mail.message", messages.ids),
                ("mail.notification", messages.notification_ids.ids),
            ):
                domain = [("id", "in", ids)]
                self.assertFalse(self._rpc(reader, model, "search", domain, context={"active_test": False}), model)
            if self.env["fraternity.candidate"].with_user(reader).has_access("read"):
                self.assertFalse(
                    self._rpc(reader, "fraternity.candidate", "search", [("id", "=", candidate.id)], context={"active_test": False})
                )
        self.assertFalse(self.env["mail.activity"].search([("summary", "=", "Diego")]))
        # And then nothing is left, the sign-in and the entry file included.
        partner, login = member.partner_id, portal.login
        partner.message_post(body="x", author_id=partner.id, email_from='"Diego" <diego@example.com>')
        member.purge_date = self.today
        self.env["fraternity.member"]._gc_blocked()
        self.assertFalse(member.exists() or in_a.exists() or candidate.exists() or messages.exists())
        self.assertFalse(self.env["res.users"].with_context(active_test=False).search([("login", "=", login)]))

    def test_erasing_leaves_no_name_where_a_document_needs_the_contact(self):
        member = self.novice_a
        portal = self._create_portal_user(member)
        partner = member.partner_id
        partner.write({"state_id": self.env.ref("base.state_es_m").id, "function": "Baker", "ref": "77", "website": "https://example.com"})
        message = self.lodge_a.message_post(body="x", author_id=partner.id, email_from='"Diego Norte" <diego@example.com>')
        failed = self.env["mail.mail"].create({"subject": "x", "email_to": f'"Diego" <{partner.email}>', "state": "exception"})
        self._move(self.in_a, "fraternity.movement_type_resignation")
        member._block(self.today)
        self.env["res.partner.bank"].create({"acc_number": "TEST1", "partner_id": partner.id})
        self.patch(type(partner), "unlink", lambda records: (_ for _ in ()).throw(UserError("An invoice needs it")))
        member._purge()
        self.assertTrue(partner.exists())
        kept = partner.read(["name", "email", "phone", "city", "state_id", "country_id", "function", "ref", "website", "active"])[0]
        self.assertEqual(kept.pop("name"), "Erased")
        kept.pop("id")
        self.assertFalse(any(kept.values()), kept)
        self.assertFalse(message.email_from or failed.exists())
        self.assertFalse(portal.exists())

    def test_the_secretary_does_not_destroy_before_time(self):
        self._move(self.in_a, "fraternity.movement_type_resignation")
        [wizard] = self._rpc(
            self.user_secretary_a, "fraternity.block.wizard", "create", [{"member_id": self.novice_a.id, "purge_date": self.today}]
        )
        self._refused(self.user_secretary_a, "fraternity.block.wizard", "action_block", [wizard])

    def test_one_member_that_fails_does_not_keep_the_others(self):
        members = self.env["fraternity.member"]
        for member in (self.novice_a, self.scribe_a):
            self._move(self._membership(member, self.lodge_a), "fraternity.movement_type_resignation")
            members |= member
        members._block(self.today)
        Member = type(members)
        original = Member._purge
        failing = self.novice_a

        def _purge(records):
            if records == failing:
                raise UserError("It fails")
            return original(records)

        self.patch(Member, "_purge", _purge)
        with self.assertLogs("odoo.addons.fraternity.models.fraternity_member", "ERROR"):
            members._gc_blocked()
        self.assertEqual(members.exists(), failing)

    # Succession -------------------------------------------------------------

    def test_nothing_of_the_previous_holder_works(self):
        user = self.user_secretary_a
        partner = user.partner_id
        user.write({"password": "a-password-that-works-1", "totp_secret": "JBSWY3DPEHPK3PXP"})
        as_user = user.with_user(user)
        key = as_user.env["res.users.apikeys"].sudo()._generate("rpc", "script", fields.Datetime.now() + timedelta(days=1))
        device = as_user.env["auth_totp.device"].sudo()._generate("browser", "phone", fields.Datetime.now() + timedelta(days=1))
        self.env["mail.push.device"].create({"partner_id": partner.id, "endpoint": "https://push.example.com/1", "keys": "{}"})
        # The invitation of the test has the date of this same transaction.
        self.env.cr.execute("UPDATE res_users_log SET create_date = create_date - interval '1 day'")
        self.env.invalidate_all()
        partner.signup_prepare("signup")
        link = partner._generate_signup_token()
        self.assertEqual(partner._get_partner_from_token(link), partner)
        session = user._compute_session_token("sid")
        term = self.env["fraternity.office.term"].create({"membership_id": self.in_a.id, "office_id": self.office_secretary.id})
        term.action_install()
        self.env.invalidate_all()
        self.assertFalse(self.env["res.users.apikeys"]._check_credentials(scope="rpc", key=key))
        self.assertFalse(self.env["auth_totp.device"]._check_credentials(scope="browser", key=device))
        self.assertFalse(user.totp_secret)
        self.assertFalse(self.env["mail.push.device"].search([("partner_id", "=", partner.id)]))
        self.assertFalse(partner._get_partner_from_token(link))
        self.assertNotEqual(user._compute_session_token("sid"), session)
        with self.assertRaises(AccessDenied):
            as_user._check_credentials({"type": "password", "password": "a-password-that-works-1"}, {"interactive": True})

    def test_the_office_waits_while_its_holder_may_not_attend(self):
        """Another lodge suspended the treasurer: his access opened all the same."""
        access, user = self.access_treasurer_a, self.user_treasurer_a
        in_b = self._membership(self.purser_a, self.lodge_b)
        suspension = self._move(in_b, "fraternity.movement_type_suspension", reason="x")
        self.assertEqual((access.state, user.active), ("paused", False))
        with self.assertRaises(UserError):
            access.action_open()
        suspension.action_cancel()
        self.assertEqual((access.state, user.active), ("active", True))

    def test_whoever_leaves_the_body_leaves_the_office(self):
        in_a = self._membership(self.purser_a, self.lodge_a)
        self._move(in_a, "fraternity.movement_type_resignation")
        self.assertEqual((self.purser_a.term_ids.state, self.purser_a.term_ids.date_end), ("ended", self.today))
        self.assertEqual((self.access_treasurer_a.state, self.user_treasurer_a.active), ("closed", False))

    def test_an_installation_in_the_future_is_refused(self):
        term = self.env["fraternity.office.term"].create(
            {
                "membership_id": self._membership(self.master_a, self.lodge_a).id,
                "office_id": self.office_secretary.id,
                "date_start": self.today + relativedelta(days=1),
            }
        )
        with self.assertRaises(UserError):
            term.action_install()
        self.assertEqual(self.scribe_a.term_ids.state, "active")

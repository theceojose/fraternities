"""An invented jurisdiction, shared by the tests of every module.

Everything here is made up. Lodge B carries the word in ``CANARY`` in each
text that a person can write, and the leak test looks for it with the users of
lodge A. A module that adds models registers its own records of lodge B with
``register_canary``.
"""

from datetime import date

from dateutil.relativedelta import relativedelta

from odoo import fields
from odoo.fields import Domain
from odoo.service.model import call_kw
from odoo.tests import TransactionCase, new_test_user

CANARY = "Zzkanario"
CANARY_FACTORIES = []


def register_canary(factory):
    """Add a function ``factory(case)`` that creates records of lodge B."""
    if factory not in CANARY_FACTORIES:
        CANARY_FACTORIES.append(factory)
    return factory


class FraternityCommon(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # In English, whatever language the database has.
        cls.env = cls.env(
            context=dict(cls.env.context, lang="en_US", tracking_disable=True, no_reset_password=True, mail_create_nolog=True)
        )
        cls.today = fields.Date.today()
        cls._create_catalogue()
        cls._create_bodies()
        cls._create_people()
        cls._create_officers()
        cls.env.flush_all()

    # Catalogue -------------------------------------------------------------

    @classmethod
    def _create_catalogue(cls):
        cls.order = cls.env["fraternity.order"].create({"name": "Order of the Lighthouse", "code": "test_lighthouse"})
        Type = cls.env["fraternity.body.type"]
        cls.type_grand = Type.create({"name": "Great Light", "code": "grand", "order_id": cls.order.id, "level": "superior"})
        cls.type_lodge = Type.create(
            {"name": "Lamp", "code": "lodge", "order_id": cls.order.id, "level": "local", "parent_type_ids": [(4, cls.type_grand.id)]}
        )
        cls.track = cls.env["fraternity.track"].create({"name": "Main way", "order_id": cls.order.id})
        cls.side_track = cls.env["fraternity.track"].create({"name": "Study way", "order_id": cls.order.id, "is_main": False})
        Degree = cls.env["fraternity.degree"]
        cls.degree_1 = Degree.create({"name": "Sparkbearer", "track_id": cls.track.id, "sequence": 10})
        cls.degree_2 = Degree.create(
            {"name": "Flamebearer", "track_id": cls.track.id, "sequence": 20, "prerequisite_degree_ids": [(4, cls.degree_1.id)]}
        )
        cls.degree_3 = Degree.create(
            {"name": "Lightkeeper", "track_id": cls.track.id, "sequence": 30, "prerequisite_degree_ids": [(4, cls.degree_2.id)]}
        )
        cls.degree_study = Degree.create({"name": "Reader", "track_id": cls.side_track.id, "sequence": 10, "kind": "study"})
        cls.env["fraternity.degree.rule"].create(
            [
                {"degree_id": cls.degree_1.id, "needs_registration": True, "min_age": 18},
                {"degree_id": cls.degree_2.id, "min_months": 3, "dispensation_authority": "Great Keeper"},
                {"degree_id": cls.degree_3.id, "min_months": 3, "dispensation_authority": "Great Keeper"},
            ]
        )
        Office = cls.env["fraternity.office"]
        cls.office_presiding = Office.create(
            {"name": "Keeper", "code": "presiding", "order_id": cls.order.id, "access_role": "presiding", "min_degree_id": cls.degree_3.id}
        )
        cls.office_secretary = Office.create(
            {"name": "Scribe", "code": "secretary", "order_id": cls.order.id, "access_role": "secretary"}
        )
        cls.office_treasurer = Office.create(
            {
                "name": "Purser",
                "code": "treasurer",
                "order_id": cls.order.id,
                "access_role": "treasurer",
                "incompatible_office_ids": [(4, cls.office_presiding.id)],
            }
        )
        cls.meeting_type = cls.env["fraternity.meeting.type"].create(
            {"name": "Ordinary evening", "code": "ordinary", "order_id": cls.order.id}
        )

    @classmethod
    def _create_body(cls, name, number, body_type, parent=False, company=None):
        company = company or cls.env["res.company"].create({"name": f"{name} {number}"})
        return cls.env["fraternity.body"].create(
            {
                "name": name,
                "number": str(number),
                "type_id": body_type.id,
                "parent_id": parent.id if parent else False,
                "company_id": company.id,
            }
        )

    @classmethod
    def _create_bodies(cls):
        cls.grand = cls._create_body("Great Light of Testland", "0", cls.type_grand)
        cls.lodge_a = cls._create_body("Lamp of the North", "12", cls.type_lodge, cls.grand)
        cls.lodge_b = cls._create_body(f"{CANARY} Lamp", "34", cls.type_lodge, cls.grand)

    # People ----------------------------------------------------------------

    @classmethod
    def _create_member(cls, name, body, number, degrees=(), since=None, kind="principal", email=None):
        """A member with history, as the initial load leaves it."""
        since = since or date(2020, 1, 15)
        partner = cls.env["res.partner"].create({"name": name, "email": email or f"{name.split()[0].lower()}{number}@example.com"})
        member = cls.env["fraternity.member"].create({"partner_id": partner.id})
        cls._join(member, body, number, since, kind)
        for index, degree in enumerate(degrees):
            cls._give_degree(member, body, degree, since + relativedelta(months=6 * index))
        return member

    @classmethod
    def _join(cls, member, body, number=None, since=None, kind="principal"):
        membership = cls.env["fraternity.membership"].create({"member_id": member.id, "body_id": body.id, "kind": kind})
        if number:
            membership._set_number(str(number))
        movement = cls.env["fraternity.movement"].create(
            {
                "membership_id": membership.id,
                "type_id": cls.env.ref("fraternity.movement_type_initial").id,
                "date_effective": since or date(2020, 1, 15),
            }
        )
        movement.action_confirm()
        return membership

    @classmethod
    def _give_degree(cls, member, body, degree, day):
        membership = member.membership_ids.filtered(lambda m: m.body_id == body)
        return cls.env["fraternity.degree.award"].create(
            {"membership_id": membership.id, "degree_id": degree.id, "date": day, "state": "done", "initial_load": True}
        )

    @classmethod
    def _install(cls, member, body, office, day=None):
        membership = member.membership_ids.filtered(lambda m: m.body_id == body)
        term = cls.env["fraternity.office.term"].create(
            {"membership_id": membership.id, "office_id": office.id, "date_start": day or cls.today - relativedelta(months=2)}
        )
        term.action_install()
        return term

    @classmethod
    def _open_access(cls, body, office, login):
        access = cls.env["fraternity.access"].create({"body_id": body.id, "office_id": office.id, "login": login})
        access.action_open()
        return access

    @classmethod
    def _create_people(cls):
        degrees = (cls.degree_1, cls.degree_2, cls.degree_3)
        cls.master_a = cls._create_member("Arturo Norte Vega", cls.lodge_a, "1001", degrees)
        cls.scribe_a = cls._create_member("Benito Norte Sanz", cls.lodge_a, "1002", degrees)
        cls.purser_a = cls._create_member("Carlos Norte Rey", cls.lodge_a, "1003", degrees)
        cls.novice_a = cls._create_member("Diego Norte Gil", cls.lodge_a, "1004", degrees[:1])
        cls.master_b = cls._create_member(f"{CANARY}uno Sur", cls.lodge_b, "2001", degrees, email=f"{CANARY}1@example.com")
        cls.scribe_b = cls._create_member(f"{CANARY}dos Sur", cls.lodge_b, "2002", degrees, email=f"{CANARY}2@example.com")
        # The case that made access rules come first: he is treasurer in A
        # and only a member in B.
        cls._join(cls.purser_a, cls.lodge_b, kind="secondary")

    @classmethod
    def _create_officers(cls):
        cls._install(cls.master_a, cls.lodge_a, cls.office_presiding)
        cls._install(cls.scribe_a, cls.lodge_a, cls.office_secretary)
        cls._install(cls.purser_a, cls.lodge_a, cls.office_treasurer)
        cls._install(cls.master_b, cls.lodge_b, cls.office_presiding)
        cls._install(cls.scribe_b, cls.lodge_b, cls.office_secretary)
        cls.access_presiding_a = cls._open_access(cls.lodge_a, cls.office_presiding, "keeper.a@office.example.com")
        cls.access_secretary_a = cls._open_access(cls.lodge_a, cls.office_secretary, "scribe.a@office.example.com")
        cls.access_treasurer_a = cls._open_access(cls.lodge_a, cls.office_treasurer, "purser.a@office.example.com")
        cls.access_secretary_b = cls._open_access(cls.lodge_b, cls.office_secretary, f"{CANARY}.b@office.example.com")
        cls.user_presiding_a = cls.access_presiding_a.user_id
        cls.user_secretary_a = cls.access_secretary_a.user_id
        cls.user_treasurer_a = cls.access_treasurer_a.user_id
        cls.user_secretary_b = cls.access_secretary_b.user_id
        companies = (cls.grand | cls.lodge_a | cls.lodge_b).company_id
        cls.user_supervisor = new_test_user(
            cls.env,
            login="supervisor.test",
            groups="fraternity.group_supervisor",
            company_id=cls.grand.company_id.id,
            company_ids=[(6, 0, companies.ids)],
        )

    @classmethod
    def _create_portal_user(cls, member, bodies=None):
        companies = (bodies or member.membership_ids.body_id).company_id
        return new_test_user(
            cls.env,
            login=f"portal.{member.id}",
            groups="base.group_portal",
            partner_id=member.partner_id.id,
            company_id=companies[:1].id,
            company_ids=[(6, 0, companies.ids)],
        )

    @classmethod
    def _membership(cls, member, body):
        return member.membership_ids.filtered(lambda m: m.body_id == body)

    @classmethod
    def _as(cls, record, user, all_companies=False):
        companies = user.company_ids if all_companies else user.company_id
        return record.with_user(user).with_context(allowed_company_ids=companies.ids)

    @classmethod
    def _rpc(cls, user, model, method, *args, context=None, **kwargs):
        """Call a method as the browser of ``user`` does, without the context
        of the tests: tracking on, no superuser, only public methods."""
        context = {"lang": "en_US", "allowed_company_ids": user.company_ids.ids, **(context or {})}
        env = cls.env(user=user, context=context, su=False)
        result = call_kw(env[model], method, list(args), {**kwargs, "context": context})
        cls.env.flush_all()
        cls.env.invalidate_all()
        return result

    def _allowed(self, records, user, operation):
        """Records that the rules leave to ``user``, without looking at the rights
        of his group: another module may give them tomorrow."""
        rules = self.env["ir.rule"].with_user(user).with_context(allowed_company_ids=user.company_ids.ids)
        records = records.with_user(user).sudo().with_context(active_test=False)
        return records.search(rules._compute_domain(records._name, operation) & Domain("id", "in", records.ids))

    @classmethod
    def _holders(cls, degree):
        """Users that hold a degree, as the next request reads them."""
        cls.env.flush_all()
        cls.env.invalidate_all()
        return degree.user_ids

    @classmethod
    def _move(cls, membership, xmlid, day=None, **values):
        movement = cls.env["fraternity.movement"].create(
            {
                "membership_id": membership.id,
                "type_id": cls.env.ref(xmlid).id,
                "date_effective": day or cls.today,
                **values,
            }
        )
        movement.action_confirm()
        return movement

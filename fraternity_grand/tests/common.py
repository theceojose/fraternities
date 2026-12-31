from datetime import date

from odoo.tests import new_test_user

from odoo.addons.fraternity.tests.common import CANARY, FraternityCommon, register_canary


class FraternityGrandCommon(FraternityCommon):
    """A superior body with its officers, a province with a lodge, and lodges
    A and B, which hang directly from the superior body."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._create_superior_offices()
        cls._create_province()
        cls._create_grand_officers()
        cls.env.flush_all()
        cls.env.invalidate_all()

    @classmethod
    def _create_superior_offices(cls):
        cls.type_province = cls.env["fraternity.body.type"].create(
            {"name": "Lantern", "code": "province", "order_id": cls.order.id, "level": "intermediate", "parent_type_ids": [(4, cls.type_grand.id)]}
        )
        cls.type_lodge.parent_type_ids = [(4, cls.type_province.id)]
        Office = cls.env["fraternity.office"]

        def office(name, code, body_type):
            return Office.create({"name": name, "code": code, "order_id": cls.order.id, "body_type_ids": [(4, body_type.id)]})

        cls.office_grand_master = office("Great Keeper", "grand_master", cls.type_grand)
        cls.office_grand_secretary = office("Great Scribe", "grand_secretary", cls.type_grand)
        cls.office_grand_treasurer = office("Great Purser", "grand_treasurer", cls.type_grand)
        cls.office_provincial_secretary = office("Lantern Scribe", "provincial_grand_secretary", cls.type_province)

    @classmethod
    def _create_province(cls):
        cls.province = cls._create_body("Eastern Lantern", "P1", cls.type_province, cls.grand)
        cls.lodge_c = cls._create_body("Lamp of the Valley", "56", cls.type_lodge, cls.province)
        degrees = (cls.degree_1, cls.degree_2, cls.degree_3)
        cls.master_c = cls._create_member("Fermin Este Mora", cls.lodge_c, "3001", degrees)
        cls.scribe_c = cls._create_member("Gaspar Este Lira", cls.lodge_c, "3002", degrees)
        cls._install(cls.master_c, cls.lodge_c, cls.office_presiding)
        cls._install(cls.scribe_c, cls.lodge_c, cls.office_secretary)
        cls.user_presiding_c = cls._open_access(cls.lodge_c, cls.office_presiding, "keeper.c@office.example.com").user_id
        cls.user_secretary_c = cls._open_access(cls.lodge_c, cls.office_secretary, "scribe.c@office.example.com").user_id

    @classmethod
    def _create_grand_officers(cls):
        """Each one works in the superior body and reads the lodges, with two users."""
        degrees = (cls.degree_1, cls.degree_2, cls.degree_3)
        people = {}
        for key, name, body, office in (
            ("grand_master", "Hugo Alto Faro", cls.grand, cls.office_grand_master),
            ("grand_secretary", "Ivan Alto Luz", cls.grand, cls.office_grand_secretary),
            ("grand_treasurer", "Jaime Alto Sol", cls.grand, cls.office_grand_treasurer),
            ("provincial", "Kilian Alto Este", cls.province, cls.office_provincial_secretary),
        ):
            people[key] = cls._create_member(name, body, f"9{len(people)}01", degrees, kind="direct")
            cls._install(people[key], body, office)
            for kind in ("working", "supervision"):
                access = cls.env["fraternity.access"].create(
                    {"body_id": body.id, "office_id": office.id, "kind": kind, "login": f"{key}.{kind}@office.example.com"}
                )
                access.action_open()
                setattr(cls, f"access_{key}_{kind}", access)
                setattr(cls, f"user_{key}" + ("" if kind == "working" else "_supervision"), access.user_id)

    def _candidate(self, body, name="Lucas Nuevo Rio", state="petition"):
        candidate = self.env["fraternity.candidate"].create({"name": name, "email": f"{name.split()[0].lower()}@example.com", "body_id": body.id})
        candidate.state = state
        return candidate

    def _grant(self, user, body, subject="candidates", reason="A complaint about the investigation."):
        return self._as(self.env["fraternity.access.grant"], user, all_companies=True).create(
            {"body_id": body.id, "subject": subject, "reason": reason}
        )

    def _charter(self, user=None, **values):
        Charter = self._as(self.env["fraternity.charter"], user or self.user_grand_secretary)
        return Charter.create(
            {
                "reference": values.get("name", "Lamp of the Harbour"),
                "name": "Lamp of the Harbour",
                "number": "78",
                "type_id": self.type_lodge.id,
                "grantor_id": self.grand.id,
                "chart_template": "generic_coa",
                "secretary_login": "scribe.h@office.example.com",
                "treasurer_login": "purser.h@office.example.com",
                **values,
            }
        )


@register_canary
def _create_grand_records(case):
    """What the superior body and lodge B say to each other. Lodge A reads nothing."""
    env, body, grand = case.env, case.lodge_b, case.grand
    author = env["fraternity.visit"].create(
        {"author_body_id": grand.id, "body_id": body.id, "date": date(2026, 1, 9), "report": f"<p>{CANARY} visit</p>", "visitor": f"{CANARY} visitor", "shared": True}
    )
    author.action_deliver()
    env["fraternity.district"].create({"name": f"{CANARY} district", "body_id": grand.id, "member_body_ids": [(4, body.id)]})
    candidate = env["fraternity.candidate"].search([("body_id", "=", body.id)], limit=1)
    supervisor = new_test_user(
        env,
        login="supervisor.grant",
        groups="fraternity_grand.group_reserved_supervisor",
        company_id=grand.company_id.id,
        company_ids=[(6, 0, (grand | body).company_id.ids)],
    )
    grant = case._as(env["fraternity.access.grant"], supervisor, all_companies=True).create(
        {"body_id": body.id, "subject": "candidates", "reason": f"{CANARY} reason of the opening"}
    )
    case._rpc(supervisor, "fraternity.candidate", "read", candidate.ids, ["name"])
    assert grant.sudo().log_ids
    template = env["fraternity.diploma.template"].create({"name": "Diploma", "body_id": grand.id, "degree_ids": [(4, case.degree_1.id)]})
    award = case._membership(case.master_b, body).member_id.award_ids.filtered(lambda a: a.degree_id == case.degree_1)
    diploma = env["fraternity.diploma"]._issue(award)
    assert diploma.template_id == template
    env["fraternity.charter"].create(
        {"reference": f"{CANARY} charter", "name": f"{CANARY} future", "type_id": case.type_lodge.id, "grantor_id": grand.id, "secretary_login": f"{CANARY}.f@example.com"}
    )
    rate = env["fraternity.capita.rate"].create({"name": "Members", "body_id": grand.id, "amount": 10.0, "date_from": date(2026, 1, 1)})
    run = env["fraternity.capita.run"].create({"body_id": grand.id, "month": date(2026, 3, 1)})
    run.action_prepare()
    assert body in run.statement_ids.body_id
    run.sudo().state = "done"
    assert run.statement_ids.line_ids.rate_id == rate
    env["fraternity.body.export"].with_user(case.user_secretary_b).create({"body_id": body.id, "reason": f"{CANARY} leaves"})

from dateutil.relativedelta import relativedelta

from odoo.tests import new_test_user

from odoo.addons.fraternity.tests.common import CANARY, FraternityCommon, register_canary


class ReturnCommon(FraternityCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.user_grand = cls._create_officer_user("scribe.grand", cls.grand)
        # The register that every lodge had before is not news.
        cls.day = cls.today - relativedelta(days=5)
        cls.type_admission = cls.env["fraternity.movement.type"].create(
            {
                "name": "Lighting",
                "code": "lighting",
                "order_id": cls.order.id,
                "kind": "admission",
                "membership_state": "active",
                "authorization": "registration",
            }
        )
        cls.type_authorized = cls.env["fraternity.movement.type"].create(
            {
                "name": "Return of the lamp",
                "code": "relight",
                "order_id": cls.order.id,
                "kind": "other",
                "authorization": "authorization",
                "authority": "Great Keeper",
            }
        )

    @classmethod
    def _create_officer_user(cls, login, body, group="secretary"):
        return new_test_user(
            cls.env,
            login=login,
            groups=f"fraternity.group_{group}",
            company_id=body.company_id.id,
            company_ids=[(6, 0, body.company_id.ids)],
        )

    @classmethod
    def _create_candidate(cls, body, name="Elena Norte Paz", **values):
        return cls.env["fraternity.candidate"].create(
            {
                "name": name,
                "email": "elena@example.com",
                "phone": "600 000 001",
                "body_id": body.id,
                "birth_date": "1990-05-04",
                "occupation": "Baker",
                "state": "accepted",
                "admission_degree_id": cls.degree_1.id,
                "admission_date": cls.today,
                **values,
            }
        )

    @classmethod
    def _create_province(cls):
        """An intermediate body between the lodge A and the grand one."""
        body_type = cls.env["fraternity.body.type"].create(
            {
                "name": "Lantern",
                "code": "province",
                "order_id": cls.order.id,
                "level": "intermediate",
                "parent_type_ids": [(4, cls.type_grand.id)],
            }
        )
        cls.type_lodge.parent_type_ids += body_type
        cls.province = cls._create_body("Lantern of the Coast", "3", body_type, cls.grand)
        cls.lodge_a.parent_id = cls.province
        cls.user_province = cls._create_officer_user("scribe.province", cls.province)

    def _new_return(self, kind="movements", body=None, user=None, **values):
        body = body or self.lodge_a
        user = user or self.user_secretary_a
        record = self._as(self.env["fraternity.return"], user).create(
            {"type": kind, "body_id": body.id, "date_from": self.today - relativedelta(years=20), "date_to": self.today, **values}
        )
        record.action_collect()
        return record

    def _send_return(self, kind="movements", **values):
        record = self._new_return(kind, **values)
        self._as(record, self.user_presiding_a).action_approve()
        record.action_send()
        return record


@register_canary
def _create_return_records(case):
    """What lodge B asks for and declares: lodge A cannot read it."""
    env, body, member = case.env, case.lodge_b, case.master_b
    Request = env["fraternity.request"]
    request = Request.create({"body_id": body.id, "kind": "other", "subject_name": f"{CANARY} person", "reason": f"{CANARY} asks"})
    request.action_send()
    request._refuse(f"{CANARY} answer")
    Request.create({"body_id": body.id, "kind": "other", "subject_name": f"{CANARY} other", "reason": f"{CANARY} draft"})
    record = env["fraternity.return"].create(
        {"body_id": body.id, "type": "officers", "note": f"{CANARY} note", "date_from": case.today, "date_to": case.today}
    )
    record.action_collect()
    record.action_approve()
    record.action_send()
    record._return(f"{CANARY} reason", {record.line_ids[:1].id: f"{CANARY} mistake"})
    env["fraternity.return"].create({"body_id": body.id, "type": "annual", "note": f"{CANARY} draft"}).action_collect()
    assert member.name in record.line_ids.mapped("member_name")

from odoo.tests import tagged
from odoo.tools import mute_logger

from .common import FraternityCommon

# What tells one person from another, and nothing about his bodies.
OWN = {
    "id",
    "uuid",
    "self",
    "name",
    "display_name",
    "complete_name",
    "member_name",
    "number",
    "email",
    "email_formatted",
    "email_normalized",
    "partner_id",
    "commercial_partner_id",
    "member_id",
    "standing_id",
    "standing_ids",
    "membership_ids",
    "movement_ids",
    "award_ids",
}


@tagged("post_install", "-at_install")
class TestTwins(FraternityCommon):
    @mute_logger("odoo.models", "odoo.addons.base.models.ir_rule", "odoo.addons.base.models.ir_model")
    def test_the_member_of_two_bodies_looks_like_that_of_one(self):
        """Two members of A alike in everything, and one of them also in B,
        with the portal open there. No field and no filter may differ."""
        one = self._create_member("Gemelo Uno Paz", self.lodge_a, "1101", (self.degree_1,))
        two = self._create_member("Gemelo Dos Paz", self.lodge_a, "1102", (self.degree_1,))
        self._join(two, self.lodge_b, kind="secondary")
        portal = self._create_portal_user(two, self.lodge_b)
        self.env["mail.presence"]._try_update_presence(portal)
        self.assertFalse(portal.sudo().presence_ids)
        two.partner_id._message_log(body="Portal opened")
        self._membership(two, self.lodge_b).message_post(body="x", partner_ids=two.partner_id.ids)
        self.env.flush_all()
        self.env.invalidate_all()
        found = []
        for user in (self.user_secretary_a, self.user_treasurer_a, self.user_presiding_a):
            for first, second in (
                (one.partner_id, two.partner_id),
                (one, two),
                (one.standing_ids, two.standing_ids),
                (self._membership(one, self.lodge_a), self._membership(two, self.lodge_a)),
            ):
                for name in self._differences(self._as(first, user), self._as(second, user)):
                    found.append(f"{user.login}: {first._name}.{name}")
        self.assertFalse(found, "\n".join(found))

    def _differences(self, first, second):
        for field in first._fields.values():
            if field.name in OWN or field.name.startswith("avatar_") or not first._has_field_access(field, "read"):
                continue
            answers = [self._answer(lambda record=record, name=field.name: record.read([name])[0][name]) for record in (first, second)]
            if answers[0] != answers[1]:
                yield field.name
            if not (field.store or field.search):
                continue
            for operator in ("=", "!="):
                answers = [
                    self._answer(lambda record=record, condition=(field.name, operator, False): bool(record.search([("id", "=", record.id), condition])))
                    for record in (first, second)
                ]
                if answers[0] != answers[1]:
                    yield f"{field.name} {operator} False"

    def _answer(self, ask):
        try:
            with self.env.cr.savepoint():
                return ask()
        except Exception as error:  # noqa: BLE001 - some fields need another module, and both must fail alike
            return type(error)

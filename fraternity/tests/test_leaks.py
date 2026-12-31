"""Look for the texts of lodge B with every access of lodge A."""

import logging

from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged

from .common import CANARY, CANARY_FACTORIES, FraternityCommon, register_canary

_logger = logging.getLogger(__name__)

# Technical models that no request of a user reaches, or that Odoo filters in
# Python when they are read.
SKIPPED_MODELS = {"ir.model.fields.selection"}


@register_canary
def _create_base_records(case):
    env = case.env
    member, body = case.master_b, case.lodge_b
    membership = case._membership(member, body)
    membership.write({"note": f"<p>{CANARY} note</p>"})
    member.write({"birth_place": f"{CANARY} town", "occupation": f"{CANARY} trade", "city": f"{CANARY} city", "street": f"{CANARY} street", "phone": f"{CANARY} 600"})
    body.write({"meeting_place": f"{CANARY} place"})
    case._membership(case.purser_a, body).message_post(body=f"{CANARY} chatter", partner_ids=member.partner_id.ids)
    case._membership(case.purser_a, body).message_subscribe(member.partner_id.ids)
    membership.activity_schedule("mail.mail_activity_data_todo", summary=f"{CANARY} activity", user_id=case.user_secretary_b.id)
    case._move(case._membership(case.purser_a, body), "fraternity.movement_type_suspension", reason=f"{CANARY} reason")
    case._move(case._membership(case.purser_a, body), "fraternity.movement_type_lifting", reason=f"{CANARY} lifting")
    env["fraternity.candidate"].create(
        {"name": f"{CANARY} candidate", "email": f"{CANARY}c@example.com", "body_id": body.id, "report_ids": [(0, 0, {"content": f"{CANARY} report"})]}
    )
    env["fraternity.transfer"].create({"membership_id": membership.id, "destination_number": "12", "reason": f"{CANARY} message"})
    env["res.partner"].with_company(body.company_id).create({"name": f"{CANARY} supplier"})
    env["fraternity.affiliate.wizard"].with_user(case.user_secretary_b).create(
        {"body_id": body.id, "number": f"{CANARY} 7", "surname": f"{CANARY} surname"}
    )
    env["ir.attachment"].create({"name": f"{CANARY} file", "raw": b"x", "res_model": membership._name, "res_id": membership.id})


class LeakMixin:
    """Walk every model that a user may read and look for the canary."""

    def _readable_models(self, user):
        for name in sorted(self.env.registry):
            model = self.env[name].with_user(user)
            if model._abstract or not model._auto and not model._table_query and not model._table:
                continue
            if name in SKIPPED_MODELS or not model.has_access("read"):
                continue
            yield name

    def _find_leaks(self, user, word=CANARY, all_companies=False):
        leaks = []
        word = word.lower()
        for name in self._readable_models(user):
            model = self._as(self.env[name], user, all_companies).with_context(active_test=False)
            try:
                with self.env.cr.savepoint():
                    records = model.search([], limit=2000)
                    names = [
                        field.name
                        for field in model._fields.values()
                        if field.type in ("char", "text", "html", "selection", "many2one", "json", "properties", "reference", "many2many", "one2many")
                        and model._has_field_access(field, "read")
                        and (field.store or field.compute)
                        and field.type != "binary"
                    ]
                    leaks += self._scan(name, records, names, word)
            except (AccessError, UserError) as error:
                if word in str(error).lower():
                    leaks.append(f"{name}: error message")
        return leaks

    def _scan(self, name, records, names, word):
        leaks = []
        for field_name in ["display_name", *names]:
            field = records._fields[field_name]
            try:
                with self.env.cr.savepoint():
                    values = records.read([field_name])
            except Exception as error:  # noqa: BLE001 - a computed field may need a context
                if word in str(error).lower():
                    leaks.append(f"{name}.{field_name}: error message")
                continue
            for value in values:
                content = value[field_name]
                if field.type in ("many2many", "one2many"):
                    if not content:
                        continue
                    try:
                        with self.env.cr.savepoint():
                            content = [line["display_name"] for line in records.env[field.comodel_name].browse(content).read(["display_name"])]
                    except Exception:  # noqa: BLE001 - unreadable lines are not a leak
                        continue
                if word in str(content).lower():
                    leaks.append(f"{name}({value['id']}).{field_name}: {str(content)[:120]}")
                    break
        return leaks


@tagged("post_install", "-at_install", "fraternity_leaks")
class TestLeaks(LeakMixin, FraternityCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        for factory in CANARY_FACTORIES:
            factory(cls)
        cls.env.flush_all()
        cls.env.invalidate_all()

    def _assert_no_leaks(self, user):
        leaks = self._find_leaks(user)
        self.assertFalse(leaks, "\n".join([f"{user.login} reads lodge B:", *leaks]))

    def test_canary_is_found_by_its_own_lodge(self):
        """If this fails the test below proves nothing."""
        leaks = self._find_leaks(self.user_secretary_b)
        for model in ("fraternity.membership", "fraternity.candidate", "res.partner", "fraternity.movement", "mail.message"):
            self.assertTrue([leak for leak in leaks if leak.startswith(model)], model)

    def test_secretary(self):
        self._assert_no_leaks(self.user_secretary_a)

    def test_treasurer(self):
        self._assert_no_leaks(self.user_treasurer_a)

    def test_presiding(self):
        self._assert_no_leaks(self.user_presiding_a)

    def test_member_of_lodge_a(self):
        self._assert_no_leaks(self._create_portal_user(self.novice_a))

    def test_member_of_both_with_portal_only_in_a(self):
        self._assert_no_leaks(self._create_portal_user(self.purser_a, self.lodge_a))

"""Look for the texts of lodge B with every access of lodge A."""

import base64
import logging

from odoo.exceptions import AccessError, UserError
from odoo.tests import new_test_user, tagged
from odoo.tools import mute_logger

from odoo.addons.fraternity.models.base_guard import REFERENCE_MODELS

from .common import CANARY, CANARY_FACTORIES, FraternityCommon, register_canary

_logger = logging.getLogger(__name__)

# Technical models that no request of a user reaches, or that Odoo filters in
# Python when they are read.
SKIPPED_MODELS = {"ir.model.fields.selection"}
RELATIONS = {"many2many", "one2many"}


@register_canary
def _create_base_records(case):
    env = case.env
    member, body = case.master_b, case.lodge_b
    membership = case._membership(member, body)
    shared = case._membership(case.purser_a, body)
    membership.write({"note": f"<p>{CANARY} note</p>"})
    member.write({"birth_place": f"{CANARY} town", "occupation": f"{CANARY} trade", "city": f"{CANARY} city", "street": f"{CANARY} street", "phone": f"{CANARY} 600"})
    body.write({"meeting_place": f"{CANARY} place"})
    shared.message_post(body=f"{CANARY} chatter", partner_ids=member.partner_id.ids)
    shared.message_subscribe(member.partner_id.ids)
    membership.activity_schedule("mail.mail_activity_data_todo", summary=f"{CANARY} activity", user_id=case.user_secretary_b.id)
    env["fraternity.candidate"].create(
        {"name": f"{CANARY} candidate", "email": f"{CANARY}c@example.com", "body_id": body.id, "report_ids": [(0, 0, {"content": f"{CANARY} report"})]}
    )
    env["fraternity.transfer"].create({"membership_id": membership.id, "destination_number": "12", "reason": f"{CANARY} message"})
    env["res.partner"].with_company(body.company_id).create({"name": f"{CANARY} supplier"})
    env["fraternity.affiliate.wizard"].with_user(case.user_secretary_b).create(
        {"body_id": body.id, "number": f"{CANARY} 7", "surname": f"{CANARY} surname"}
    )
    env["ir.attachment"].create({"name": f"{CANARY} file", "raw": b"x", "res_model": membership._name, "res_id": membership.id})
    env["ir.default"].sudo().set("res.partner", "function", f"{CANARY} default", company_id=body.company_id.id)
    # What follows is done by the secretary of B himself, as his browser does:
    # Odoo writes his name in the records that both lodges share.
    user = case.user_secretary_b
    for xmlid, reason in (("suspension", "reason"), ("lifting", "lifting")):
        ids = case._rpc(
            user,
            "fraternity.movement",
            "create",
            [{"membership_id": shared.id, "type_id": env.ref(f"fraternity.movement_type_{xmlid}").id, "reason": f"{CANARY} {reason}"}],
        )
        case._rpc(user, "fraternity.movement", "action_confirm", ids)
    case._rpc(user, "fraternity.member", "write", case.purser_a.ids, {"phone": "600 111 222"})
    case._rpc(user, "res.partner", "write", case.purser_a.partner_id.ids, {"city": "Testville"})
    case._rpc(user, "ir.filters", "create", [{"name": f"{CANARY} search", "model_id": "res.partner", "domain": f"[('name', '=', '{CANARY}')]", "user_ids": False}])
    case._rpc(user, "mail.template", "create", [{"name": f"{CANARY} letter", "body_html": CANARY}])
    case._rpc(user, "mail.canned.response", "create", [{"source": f"{CANARY} short", "substitution": CANARY, "group_ids": [(4, env.ref("base.group_user").id)]}])
    case._rpc(user, "discuss.channel", "create", [{"name": f"{CANARY} channel", "channel_type": "channel", "group_public_id": env.ref("base.group_user").id}])


class LeakMixin:
    """Walk every model that a user may read and look for the canary."""

    def _readable_models(self, user, operation="read"):
        for name in sorted(self.env.registry):
            model = self.env[name].with_user(user)
            if model._abstract or not model._auto and not model._table_query and not model._table:
                continue
            if name in SKIPPED_MODELS or not model.has_access(operation):
                continue
            yield name

    @mute_logger("odoo.sql_db", "odoo.models")
    def _find_leaks(self, user, word=CANARY, all_companies=False):
        leaks = []
        word = word.lower()
        for name in self._readable_models(user):
            model = self._as(self.env[name], user, all_companies).with_context(active_test=False)
            # The newest ones: those of the test, whatever else there is.
            try:
                records = model.search([], limit=2000, order="id desc" if model._auto else None)
            except AccessError:
                raise
            except UserError:
                continue  # a model that refuses every search, as account.code.mapping
            names = [
                field.name
                for field in model._fields.values()
                if (field.store or field.compute) and model._has_field_access(field, "read")
            ]
            leaks += self._scan(name, records, names, word)
            leaks += self._search_canary(name, model, word)
        return leaks

    def _scan(self, name, records, names, word):
        leaks = []
        for field_name in names:
            for record, value in self._read_field(records, field_name, word, leaks):
                content = self._to_text(records._fields[field_name], value, records)
                if word in content.lower():
                    leaks.append(f"{name}({record}).{field_name}: {content[:120]}")
                    break
        return leaks

    def _read_field(self, records, field_name, word, leaks):
        """(id, value) of each record that the user can read.

        A calculated field may fail for one record. Then they are read one by
        one, so that this one does not hide the others.
        """
        try:
            with self.env.cr.savepoint():
                return [(line["id"], line[field_name]) for line in records.read([field_name])]
        except Exception:  # noqa: BLE001 - looked at below, record by record
            values = []
        for record in records:
            try:
                with self.env.cr.savepoint():
                    values += [(line["id"], line[field_name]) for line in record.read([field_name])]
            except Exception as error:  # noqa: BLE001
                if word in str(error).lower():
                    leaks.append(f"{records._name}({record.id}).{field_name}: error message")
        return values

    def _to_text(self, field, value, records):
        """What the browser receives, as a text where the canary can be found."""
        if not value:
            return ""
        if field.type in RELATIONS:
            lines = records.env[field.comodel_name].browse(value)
            return " ".join(line.display_name or "" for line in lines._filtered_access("read"))
        if field.type == "binary":
            try:
                return base64.b64decode(value).decode("latin-1")
            except (ValueError, TypeError):
                return str(value)
        return str(value)

    def _search_canary(self, name, model, word):
        """Reading is not the only way: a search that finds something also tells."""
        leaks = []
        for field in model._fields.values():
            if field.type not in ("char", "text", "html", "many2one") or not (field.store or field.search):
                continue
            if not model._has_field_access(field, "read"):
                continue
            try:
                with self.env.cr.savepoint():
                    found = model.search([(field.name, "ilike", word)], limit=1)
                    if found and model.search([(field.name, "ilike", "Qqnadie")], limit=1):
                        continue  # a model without a name answers the same to any word
            except Exception as error:  # noqa: BLE001 - some fields cannot be searched like this
                if word in str(error).lower().replace(f"'{word}'", ""):
                    leaks.append(f"{name}.{field.name}: error message of a search")
                continue
            if found:
                leaks.append(f"{name}({found.id}).{field.name}: found by a search")
        return leaks

    # What a user of lodge A may do to the records of lodge B ---------------

    def _foreign_records(self):
        """Model -> records of lodge B, of each model that has a company."""
        company = self.lodge_b.company_id
        foreign = {
            "res.partner": self.master_b.partner_id,
            "res.users": self.user_secretary_b,
            "res.company": company,
            "fraternity.member": self.master_b,
            "fraternity.standing": self.master_b.standing_ids,
        }
        for name in sorted(self.env.registry):
            model = self.env[name]
            if name in foreign or not (name.startswith("fraternity.") or name in REFERENCE_MODELS):
                continue
            if not model._abstract and not model._transient and "company_id" in model._fields:
                records = model.sudo().with_context(active_test=False).search([("company_id", "=", company.id)])
                if name == "ir.attachment":  # its company is that of whoever wrote it
                    records = model.sudo().search([("name", "=", f"{CANARY} file")])
                if name == "res.partner.bank":
                    records = model.sudo().search([("partner_id", "=", self.master_b.partner_id.id)])
                if records:
                    # First those that the test can recognise by their name.
                    foreign[name] = records.sorted(lambda r: CANARY.lower() not in (r.display_name or "").lower())
        return foreign

    def _find_open_references(self, user):
        """Fields where the number of a record of B gives its name."""
        foreign, found = self._foreign_records(), []
        for name in self._readable_models(user, "create"):
            for field in self.env[name]._fields.values():
                if field.type != "many2one" or field.comodel_name not in foreign:
                    continue
                values = {field.name: foreign[field.comodel_name][0].id}
                spec = {field.name: {"fields": {"display_name": {}}}, "display_name": {}}
                for how, args, context in (
                    ("onchange", ([], values, [field.name], spec), {}),
                    ("default", ([], {}, [], spec), {f"default_{field.name}": values[field.name]}),
                    ("create", ([values],), {}),
                ):
                    method = "create" if how == "create" else "onchange"
                    try:
                        with self.env.cr.savepoint():
                            answer = self._rpc(user, name, method, *args, context=context)
                            if how == "create":
                                answer = self._rpc(user, name, "read", answer, [field.name, "display_name"])
                    except AccessError:
                        continue
                    except Exception as error:  # noqa: BLE001 - another check may refuse it first
                        answer = error
                    if CANARY.lower() in str(answer).lower():
                        found.append(f"{name}.{field.name} ({how}): {answer}")
        return found

    def _find_open_buttons(self, user, records_by_model):
        """Buttons that ``user`` may press on records that are not his."""
        found = []
        for name, records in records_by_model.items():
            if not name.startswith("fraternity."):
                continue
            for method in sorted(name for name in dir(type(self.env[name])) if name.startswith("action_")):
                before = self._snapshot(records)
                try:
                    with self.env.cr.savepoint():
                        self._rpc(user, name, method, records[:1].ids)
                        if self._snapshot(records) != before:
                            found.append(f"{name}.{method}")
                        raise UserError("undo")
                except Exception:  # noqa: BLE001 - what matters is whether something changed
                    self.env.invalidate_all()
        return found

    def _snapshot(self, records):
        self.env.flush_all()
        self.env.cr.execute(f'SELECT * FROM "{records._table}" ORDER BY id')  # pylint: disable=sql-injection
        state = [self.env.cr.fetchall()]
        for table in ("mail_message", "mail_activity", "fraternity_movement", "fraternity_membership", "res_users"):
            self.env.cr.execute(f"SELECT count(*), max(id) FROM {table}")  # pylint: disable=sql-injection
            state.append(self.env.cr.fetchone())
        return state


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
        for model in (
            "fraternity.membership",
            "fraternity.candidate",
            "res.partner",
            "fraternity.movement",
            "mail.message",
            "mail.activity",
            "ir.attachment",
            "ir.filters",
            "mail.template",
            "mail.canned.response",
            "discuss.channel",
        ):
            self.assertTrue([leak for leak in leaks if leak.startswith(f"{model}(")], model)
            if model != "mail.activity":
                self.assertTrue([leak for leak in leaks if leak.startswith(f"{model}(") and "search" in leak], f"search in {model}")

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

    def test_supervisor_of_lodge_a_only(self):
        """A province supervises its lodges and not those of another."""
        user = new_test_user(
            self.env,
            login="province.test",
            groups="fraternity.group_supervisor",
            company_id=self.lodge_a.company_id.id,
            company_ids=[(6, 0, self.lodge_a.company_id.ids)],
        )
        self._assert_no_leaks(user)

    def test_the_number_of_a_record_does_not_give_its_name(self):
        """Odoo shows the name of a many2one to whoever could write it."""
        for user in (self.user_secretary_a, self.user_treasurer_a, self.user_presiding_a, self._create_portal_user(self.novice_a)):
            found = self._find_open_references(user)
            self.assertFalse(found, "\n".join([f"{user.login}:", *found]))

    def test_buttons_do_not_reach_the_other_lodge(self):
        found = self._find_open_buttons(self.user_secretary_a, self._foreign_records())
        found += self._find_open_buttons(self.user_presiding_a, self._foreign_records())
        self.assertFalse(found)

    def test_supervision_presses_no_button(self):
        found = self._find_open_buttons(self.user_supervisor, self._foreign_records())
        self.assertFalse(found)

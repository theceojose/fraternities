"""Who may do what, and that the screens open for whoever has their menu."""

from lxml import etree

from odoo.tests import new_test_user, tagged

from .common import FraternityCommon

ROLES = ("reader", "secretary", "treasurer", "presiding", "supervisor", "manager", "portal", "employee")
CATALOGUE = ("r", "r", "r", "r", "r", "rwcu", "", "")
SECRETARY = ("", "rwcu", "", "", "", "", "", "")
REGISTER = ("", "rwcu", "r", "r", "r", "", "", "")
MATRIX = {
    "fraternity.order": CATALOGUE,
    "fraternity.body.type": CATALOGUE,
    "fraternity.track": CATALOGUE,
    "fraternity.degree": CATALOGUE,
    "fraternity.degree.rule": CATALOGUE,
    "fraternity.office": CATALOGUE,
    "fraternity.movement.type": CATALOGUE,
    "fraternity.meeting.type": CATALOGUE,
    "fraternity.body": ("r", "rw", "r", "r", "r", "rwc", "", ""),
    "fraternity.member": ("", "rw", "r", "r", "r", "", "", ""),
    "fraternity.standing": ("", "r", "r", "r", "r", "", "", ""),
    "fraternity.membership": REGISTER,
    "fraternity.movement": REGISTER,
    "fraternity.degree.award": REGISTER,
    "fraternity.office.term": REGISTER,
    "fraternity.access": ("", "r", "", "", "r", "rwcu", "", ""),
    "fraternity.candidate": ("", "rwcu", "", "r", "", "", "", ""),
    "fraternity.candidate.report": ("", "rwcu", "", "r", "", "", "", ""),
    "fraternity.transfer": ("", "rwcu", "", "r", "r", "", "", ""),
    "fraternity.password.request": ("",) * 8,
    "fraternity.affiliate.wizard": SECRETARY,
    "fraternity.award.wizard": SECRETARY,
    "fraternity.block.wizard": SECRETARY,
    "fraternity.number.wizard": SECRETARY,
}


@tagged("post_install", "-at_install")
class TestAccessMatrix(FraternityCommon):
    def _user(self, role):
        group = {"portal": "base.group_portal", "employee": "base.group_user"}.get(role, f"fraternity.group_{role}")
        company = self.lodge_a.company_id
        return new_test_user(self.env, login=f"matrix.{role}", groups=group, company_id=company.id, company_ids=[(6, 0, company.ids)])

    def _rights(self, name, user):
        model = self.env[name].with_user(user)
        return "".join(op[0] for op in ("read", "write", "create", "unlink") if model.has_access(op))

    def test_rights_of_each_role(self):
        for index, role in enumerate(ROLES):
            user = self._user(role)
            for name, rights in MATRIX.items():
                self.assertEqual(self._rights(name, user), rights[index], f"{role} on {name}")
            # Other modules let more roles write contacts, and none delete them.
            self.assertNotIn("u", self._rights("res.partner", user), role)
        self.assertEqual(self._rights("res.partner", self.user_secretary_a), "rwc")
        admin = new_test_user(self.env, login="matrix.admin", groups="base.group_system")
        self.assertEqual(self._rights("fraternity.password.request", admin), "ru")

    def test_the_screens_open(self):
        """A field that the user may not read breaks the whole list."""
        menus = self.env["ir.ui.menu"].search([("id", "child_of", self.env.ref("fraternity.menu_root").id), ("action", "!=", False)])
        opened = set()
        for role in ("reader", "secretary", "treasurer", "presiding", "supervisor", "manager"):
            user = self._user(role)
            visible = self.env["ir.ui.menu"].with_user(user)._visible_menu_ids()
            for menu in menus.filtered(lambda m, visible=visible: m.id in visible and m.action._name == "ir.actions.act_window"):
                name = menu.action.res_model
                views = [(False, mode) for mode in menu.action.view_mode.split(",") if mode in ("list", "form", "kanban")]
                result = self._rpc(user, name, "get_views", views)["views"]
                for mode in result:
                    arch = etree.fromstring(result[mode]["arch"])
                    fields = [node.get("name") for node in arch.xpath("//field[not(ancestor::field)]")]
                    if self.env[name]._transient or mode == "form" and not self.env[name].with_user(user).search([], limit=1):
                        continue
                    self._rpc(user, name, "web_search_read", [], {field: {} for field in fields}, limit=5)
                    opened.add((role, name, mode))
        self.assertGreater(len(opened), 60)

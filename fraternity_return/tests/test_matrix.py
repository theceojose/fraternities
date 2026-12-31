from odoo.tests import tagged

from .common import ReturnCommon


@tagged("post_install", "-at_install")
class TestMatrix(ReturnCommon):
    """Each right of each access, and the wall between companies in each operation."""

    RIGHTS = {
        "fraternity.request": {"secretary": "rwcu", "presiding": "r", "treasurer": "", "supervisor": "r"},
        "fraternity.return": {"secretary": "rwcu", "presiding": "r", "treasurer": "", "supervisor": "r"},
        "fraternity.return.line": {"secretary": "r", "presiding": "r", "treasurer": "", "supervisor": "r"},
        "fraternity.request.answer.wizard": {"secretary": "rwcu", "presiding": "rwcu", "treasurer": "", "supervisor": ""},
        "fraternity.return.answer.wizard": {"secretary": "rwcu", "presiding": "rwcu", "treasurer": "", "supervisor": ""},
        "fraternity.return.answer.wizard.line": {"secretary": "rwcu", "presiding": "rwcu", "treasurer": "", "supervisor": ""},
    }
    OPERATIONS = {"r": "read", "w": "write", "c": "create", "u": "unlink"}

    def test_rights(self):
        users = {
            "secretary": self.user_secretary_a,
            "presiding": self.user_presiding_a,
            "treasurer": self.user_treasurer_a,
            "supervisor": self.user_supervisor,
        }
        portal = self._create_portal_user(self.novice_a)
        for model, rights in self.RIGHTS.items():
            for role, user in users.items():
                allowed = "".join(key for key, operation in self.OPERATIONS.items() if self.env[model].with_user(user).has_access(operation))
                self.assertEqual(allowed, rights[role], f"{model}, {role}")
            self.assertFalse(self.env[model].with_user(portal).has_access("read"), model)

    def _passes(self, record, user, operation):
        rules = self._as(self.env["ir.rule"], user, all_companies=True)
        return bool(record.filtered_domain(rules._compute_domain(record._name, operation)))

    def _assert_who(self, record, **expected):
        """Which operations the record rules leave to each user."""
        users = {"own": self.user_secretary_a, "other": self.user_secretary_b, "grand": self.user_grand, "supervisor": self.user_supervisor}
        self.env.flush_all()
        for name, user in users.items():
            allowed = "".join(key for key, operation in self.OPERATIONS.items() if self._passes(record.sudo(), user, operation))
            self.assertEqual(allowed, expected[name], f"{record._name} {record.state if 'state' in record else ''}, {name}")

    def test_the_wall_in_each_operation(self):
        """The rules alone: the rights are looked at above."""
        request = self.env["fraternity.request"].create({"body_id": self.lodge_a.id, "kind": "other", "reason": "Ours"})
        self._assert_who(request, own="rwcu", other="", grand="", supervisor="")
        request.action_send()
        self._assert_who(request, own="rwcu", other="", grand="r", supervisor="rwcu")
        record = self._new_return("officers")
        self._assert_who(record, own="rwcu", other="", grand="", supervisor="rwcu")
        self._assert_who(record.line_ids[0], own="rwcu", other="", grand="", supervisor="rwcu")
        # Known before it is sent, for whatever reason: it is still a draft.
        record.sudo().superior_body_id = self.grand
        self._assert_who(record, own="rwcu", other="", grand="", supervisor="rwcu")
        self._assert_who(record.line_ids[0], own="rwcu", other="", grand="", supervisor="rwcu")
        self._as(record, self.user_presiding_a).action_approve()
        record.action_send()
        self._assert_who(record, own="rwcu", other="", grand="r", supervisor="rwcu")
        self._assert_who(record.line_ids[0], own="rwcu", other="", grand="rwcu", supervisor="rwcu")

    def test_blocked_data(self):
        request = self._create_candidate(self.lodge_a)._open_requests(send=True).sudo()
        record = self._send_return("annual")
        line = record.sudo().line_ids.filtered(lambda l: l.member_number == "1004")
        self.env.flush_all()
        request.candidate_id.blocked = True
        line.membership_id.blocked = True
        self._assert_who(request, own="", other="", grand="", supervisor="")
        self._assert_who(line, own="", other="", grand="", supervisor="")

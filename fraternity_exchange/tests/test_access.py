import base64
import uuid

from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged

from .common import ExchangeCommon


@tagged("post_install", "-at_install")
class TestGrandSide(ExchangeCommon):
    """What the officers of the Grand Lodge do with a connected lodge."""

    def setUp(self):
        super().setUp()
        self.peer, self.other = self._open_peer()

    def test_file_asked_for_with_a_reason(self):
        File = self._as(self.env["fraternity.peer.file"], self.user_grand)
        record = File.create({"peer_id": self.peer.id, "kind": "candidate", "about": "S/2026/0001", "reason": "A complaint"})
        with self.assertRaises(UserError):
            record.write({"note": "x"})
        record.action_request()
        self.assertEqual((record.state, record.requested_by), ("requested", self.user_grand.name))
        with self.assertRaises(UserError):
            record.action_answer()
        with self.assertRaises(UserError):
            record.unlink()
        answer = {"uuid": record.uuid, "state": "answered", "note": None, "file_name": "f.html", "file": base64.b64encode(b"<html></html>").decode()}
        self.env["fraternity.peer.file"]._from_answer(answer, self.lodge_c)
        self.assertEqual((record.state, (record.expires - self.today).days), ("answered", 7))
        with self.assertRaises(UserError):
            self.env["fraternity.peer.file"]._from_answer(answer, self.lodge_c)
        record.sudo().expires = "2020-01-01"
        self.env["fraternity.peer.file"]._gc_expired()
        self.assertEqual((record.state, record.file), ("expired", False))

    def test_only_its_company_reads(self):
        self.env["fraternity.peer.snapshot"].create({"peer_id": self.peer.id, "membership_uuid": str(uuid.uuid4()), "name": "Gema"})
        for model in ("fraternity.peer", "fraternity.peer.snapshot"):
            self.assertTrue(self._as(self.env[model], self.user_grand).search([]))
            self.assertTrue(self._as(self.env[model], self.user_supervisor, all_companies=True).search([]))
            self.assertFalse(self._as(self.env[model], self.user_secretary_a).search([]))
        with self.assertRaises(AccessError):
            self._rpc(self.user_grand, "fraternity.peer.snapshot", "write", self.env["fraternity.peer.snapshot"].search([]).ids, {"name": "x"})
        with self.assertRaises(AccessError):
            self._rpc(self.user_grand, "fraternity.exchange.message", "create", [{"peer_id": self.peer.id}])

    def test_capitation_notice(self):
        Invoice = self._as(self.env["fraternity.peer.invoice"], self.user_grand)
        invoice = Invoice.create({"peer_id": self.peer.id, "name": "CAP/1", "line_ids": [(0, 0, {"name": "Active", "quantity": 2, "price": 5})]})
        invoice.action_send()
        self.assertEqual((invoice.state, invoice.amount), ("sent", 10))
        message = self.peer.message_ids.filtered(lambda m: m.type == "invoice")
        self.assertIn('"category":"Active"', message.sudo().content)
        with self.assertRaises(UserError):
            invoice.line_ids.quantity = 3
        with self.assertRaises(AccessError):
            Invoice.create({"peer_id": self.peer.id, "name": "CAP/2", "state": "received"})

    def test_a_connection_that_was_used_stays(self):
        with self.assertRaises(UserError):
            self._as(self.peer, self.user_grand).unlink()
        self._as(self.peer, self.user_grand).action_suspend()
        self._as(self.peer, self.user_grand).action_revoke()
        self.assertEqual((self.peer.state, self.peer.sudo().key_id.ids), ("revoked", []))
        with self.assertRaises(UserError):
            self._as(self.peer, self.user_grand).action_new_code()


@tagged("post_install", "-at_install")
class TestMatrix(ExchangeCommon):
    """Each right of each access, and the wall between companies in each operation."""

    # Rights to (read, write, create, unlink) of who works in the company.
    RIGHTS = {
        "fraternity.peer": {"secretary": "rwcu", "presiding": "r", "treasurer": "r", "supervisor": "r"},
        "fraternity.exchange.message": {"secretary": "r", "presiding": "r", "treasurer": "", "supervisor": "r"},
        "fraternity.exchange.nonce": {"secretary": "", "presiding": "", "treasurer": "", "supervisor": ""},
        "fraternity.peer.snapshot": {"secretary": "r", "presiding": "r", "treasurer": "", "supervisor": "r"},
        "fraternity.peer.file": {"secretary": "rwcu", "presiding": "rwcu", "treasurer": "", "supervisor": "r"},
        "fraternity.peer.invoice": {"secretary": "rwcu", "presiding": "r", "treasurer": "rwcu", "supervisor": "r"},
        "fraternity.peer.invoice.line": {"secretary": "rwcu", "presiding": "r", "treasurer": "rwcu", "supervisor": "r"},
        "fraternity.peer.connect": {"secretary": "rwcu", "presiding": "", "treasurer": "", "supervisor": ""},
        "fraternity.return.import.wizard": {"secretary": "rwcu", "presiding": "rwcu", "treasurer": "", "supervisor": ""},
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

    def test_not_even_an_administrator(self):
        peer, _other = self._open_peer()
        admin = self.env.ref("base.user_admin")
        admin.company_ids += self.grand.company_id
        rules = self._as(self.env["ir.rule"], admin, all_companies=True)
        other = peer.key_id.copy({"fraternity_exchange": False})
        for operation in self.OPERATIONS.values():
            domain = rules._compute_domain("certificate.key", operation)
            self.assertEqual((peer.key_id | other).filtered_domain(domain), other, operation)
            self.assertFalse(self.env["fraternity.exchange.nonce"].with_user(admin).has_access(operation))

    def test_the_wall_in_each_operation(self):
        peer, _other = self._open_peer("superior", self.lodge_b)
        peer.state = "draft"
        records = {
            "fraternity.peer": peer,
            "fraternity.peer.file": self.env["fraternity.peer.file"].create({"peer_id": peer.id, "about": "x", "reason": "x"}),
            "fraternity.peer.invoice": self.env["fraternity.peer.invoice"].create({"peer_id": peer.id, "name": "x", "line_ids": [(0, 0, {"name": "x", "quantity": 1, "price": 1})]}),
            "fraternity.exchange.message": self.Message.create({"peer_id": peer.id, "direction": "in", "uuid": "x", "type": "return"}),
            "fraternity.peer.snapshot": self.env["fraternity.peer.snapshot"].create({"peer_id": peer.id, "membership_uuid": "x"}),
        }
        records["fraternity.peer.invoice.line"] = records["fraternity.peer.invoice"].line_ids
        for name, record in records.items():
            rule = self.env["ir.rule"].with_user(self.user_secretary_a).with_context(allowed_company_ids=self.lodge_a.company_id.ids)
            for operation in self.OPERATIONS.values():
                domain = rule._compute_domain(name, operation)
                self.assertFalse(record.filtered_domain(domain), f"{name}, {operation}")
                own = self.env["ir.rule"].with_user(self.user_secretary_b).with_context(allowed_company_ids=self.lodge_b.company_id.ids)
                self.assertTrue(record.filtered_domain(own._compute_domain(name, operation)), f"{name}, {operation}")
            self.assertFalse(self._as(self.env[name], self.user_secretary_a).search([("id", "in", record.ids)]))


@tagged("post_install", "-at_install")
class TestLibrary(ExchangeCommon):
    """Only with the library installed."""

    def setUp(self):
        super().setUp()
        if "fraternity.document" not in self.env:
            self.skipTest("The library is not installed")
        self.Library = self.env["fraternity.exchange.library"]
        self.category = self.env["fraternity.document.category"].search([], limit=1)

    def _publish(self, **values):
        document = self.env["fraternity.document"].create(
            {"name": "Circular", "body_id": self.grand.id, "category_id": self.category.id, "audience": "below", "summary": "Read it", **values}
        )
        document.action_publish()
        return document

    def test_what_is_published_is_sent_once(self):
        document = self._publish(degree_id=self.degree_3.id)
        self._publish(name="Not for them", audience="chosen", target_body_ids=[(6, 0, self.lodge_a.ids)])
        peer, _other = self._open_peer()
        self.Library._collect_publications(peer)
        self.Library._collect_publications(peer)
        messages = peer.message_ids.filtered(lambda m: m.type == "publication")
        self.assertEqual(len(messages), 1)
        self.assertIn(self.env["fraternity.exchange.document"]._exchange_key(self.degree_3), messages.sudo().content)
        document.action_withdraw()
        self.Library._collect_publications(peer)
        self.assertEqual(len(peer.message_ids.filtered(lambda m: m.type == "publication")), 2)

    def _payload(self, **values):
        return {
            "uuid": str(uuid.uuid4()), "state": "published", "series": str(uuid.uuid4()), "version": 1, "title": "Circular", "summary": None, "category": None,
            "degree": None, "officers_only": False, "needs_ack": True, "files": [{"name": "a.txt", "content": base64.b64encode(b"text").decode()}], **values,
        }

    def test_it_reaches_the_lodge_with_its_degree(self):
        key = self.env["fraternity.exchange.document"]._exchange_key(self.degree_3)
        payload = self._payload(degree=key)
        self.env["fraternity.exchange.registry"]._validate("publication", payload)
        document = self.Library._from_publication(payload, self.lodge_a)
        self.assertEqual((document.state, document.degree_id, document.body_id), ("published", self.degree_3, self.grand))
        self.assertEqual(self.Library._from_publication(payload, self.lodge_a), document)
        receipts = self.env["fraternity.document.receipt"].search([("document_id", "=", document.id), ("membership_id", "!=", False)])
        self.assertNotIn(self.novice_a, receipts.membership_id.member_id)
        with self.assertRaises(UserError):
            self.Library._from_publication(self._payload(degree="unknown.degree"), self.lodge_a)
        peer, _other = self._open_peer("superior", self.lodge_a)
        receipts[0]._advance("read")
        self.Library._collect_receipts(peer)
        self.Library._collect_receipts(peer)
        messages = peer.message_ids.filtered(lambda m: m.type == "publication.receipts")
        self.assertEqual(len(messages), 1)
        self.assertIn(receipts[0].membership_id.uuid, messages.sudo().content)

    def test_receipts_come_back(self):
        document = self._publish()
        member = self._membership(self.master_a, self.lodge_a)
        foreign = self._membership(self.master_b, self.lodge_b)
        lines = [{"membership_uuid": m.uuid, "state": "read"} for m in (member, foreign)]
        self.Library._from_receipts({"uuid": document.uuid, "acknowledged": True, "members": lines}, self.lodge_a)
        receipts = self.env["fraternity.document.receipt"].search([("document_id", "=", document.id)])
        self.assertEqual(receipts.filtered(lambda r: r.membership_id == member).state, "read")
        self.assertNotIn(receipts.filtered(lambda r: r.membership_id == foreign).state, ("read", "acknowledged"))
        self.assertEqual(receipts.filtered(lambda r: r.body_id == self.lodge_a and not r.membership_id).state, "acknowledged")
        own = self._publish(audience="own")
        with self.assertRaises(UserError):
            self.Library._from_receipts({"uuid": own.uuid, "acknowledged": True, "members": []}, self.lodge_a)


@tagged("post_install", "-at_install")
class TestCapitation(ExchangeCommon):
    """Only with the module of the Grand Lodge installed."""

    def test_the_capitation_that_was_issued_goes_down(self):
        if "fraternity.capita.statement" not in self.env:
            self.skipTest("The module of the Grand Lodge is not installed")
        month = self.today.replace(day=1)
        rate = self.env["fraternity.capita.rate"].create({"name": "Members", "body_id": self.grand.id, "amount": 8.0})
        run = self.env["fraternity.capita.run"].create({"body_id": self.grand.id, "month": month})
        self.env["fraternity.capita.statement"].create(
            {"run_id": run.id, "body_id": self.lodge_c.id, "line_ids": [(0, 0, {"month": month, "rate_id": rate.id, "count": 5, "previous": 0})]}
        )
        peer, _other = self._open_peer()
        Invoice = self.env["fraternity.peer.invoice"]
        Invoice._collect(peer)
        self.assertFalse(Invoice.search([("peer_id", "=", peer.id)]), "a draft does not leave")
        run.sudo().state = "done"
        Invoice._collect(peer)
        Invoice._collect(peer)
        notice = Invoice.search([("peer_id", "=", peer.id)])
        self.assertEqual((notice.state, notice.amount, notice.line_ids.name), ("sent", 40.0, "Members"))
        # Issued by mistake, undone, and charged again.
        run.sudo().state = "cancelled"
        self.env.flush_all()
        again = run.create({"body_id": self.grand.id, "month": month})
        self.env["fraternity.capita.statement"].create(
            {"run_id": again.id, "body_id": self.lodge_c.id, "line_ids": [(0, 0, {"month": month, "rate_id": rate.id, "count": 4, "previous": 0})]}
        )
        again.sudo().state = "done"
        Invoice._collect(peer)
        Invoice._collect(peer)
        notices = Invoice.search([("peer_id", "=", peer.id)], order="id")
        self.assertEqual(notices.mapped("amount"), [40.0, 32.0, -40.0])
        self.assertEqual(len(peer.message_ids.filtered(lambda m: m.type == "invoice")), 3)

import logging
import time
from datetime import date

from odoo.tests import tagged

from .common import LibraryCommon

_logger = logging.getLogger(__name__)

BODIES, MEMBERS = 200, 30


@tagged("post_install", "-at_install", "-standard", "library_performance")
class TestPublishPerformance(LibraryCommon):
    """Publish for 200 invented lodges of 30 members.

    Run it with ``--test-tags library_performance``.
    """

    def test_publish(self):
        start = time.time()
        env = self.env
        companies = env["res.company"].create([{"name": f"Lamp {n} {n}"} for n in range(BODIES)])
        bodies = env["fraternity.body"].create(
            [
                {"name": f"Lamp {n}", "number": f"P{n}", "type_id": self.type_lodge.id, "parent_id": self.grand.id, "company_id": company.id}
                for n, company in enumerate(companies)
            ]
        )
        keys = [(body, n) for body in bodies for n in range(MEMBERS)]
        partners = env["res.partner"].create(
            [{"name": f"Person {body.number}-{n}", "email": f"p{body.number}.{n}@example.com"} for body, n in keys]
        )
        members = env["fraternity.member"].create([{"partner_id": partner.id} for partner in partners])
        memberships = env["fraternity.membership"].create(
            [{"member_id": member.id, "body_id": body.id} for (body, _n), member in zip(keys, members, strict=True)]
        )
        memberships.write({"state": "active", "date_start": date(2020, 1, 1)})
        memberships.standing_id.write({"state": "active"})
        env["fraternity.degree.award"].create(
            [
                {"membership_id": membership.id, "degree_id": self.degree_1.id, "date": date(2020, 1, 1), "state": "done", "initial_load": True}
                for membership in memberships
            ]
        )
        # Straight to the table: Odoo hashes a password and checks each user.
        portal = env.ref("base.group_portal").id
        env.flush_all()
        env.cr.execute(
            """
            WITH people AS (
                INSERT INTO res_users (login, partner_id, company_id, active, share, notification_type)
                SELECT 'perf.' || m.id, p.partner_id, m.company_id, true, true, 'email'
                  FROM fraternity_membership m JOIN fraternity_member p ON p.id = m.member_id
                 WHERE m.id = ANY(%s) RETURNING id, company_id
            ), companies AS (
                INSERT INTO res_company_users_rel (cid, user_id) SELECT company_id, id FROM people
            ), degrees AS (
                INSERT INTO fraternity_degree_user_rel (degree_id, user_id) SELECT %s, id FROM people
            )
            INSERT INTO res_groups_users_rel (gid, uid) SELECT %s, id FROM people
            """,
            [memberships.ids, self.degree_1.id, portal],
        )
        env.invalidate_all()
        _logger.info("Library performance: data ready in %.1f s", time.time() - start)

        document = self._create_document(self.grand, user=self.user_grand, audience="below", degree_id=False, needs_ack=True)
        self.env.flush_all()
        self.env.invalidate_all()
        start, queries = time.time(), env.cr.sql_log_count
        document.action_publish()
        self.env.flush_all()
        seconds, queries = time.time() - start, env.cr.sql_log_count - queries
        _logger.info("Library performance: published for %s members in %.1f s, %s queries", document.reached_count, seconds, queries)
        self.assertGreaterEqual(document.reached_count, BODIES * MEMBERS)
        self.assertGreaterEqual(env["mail.mail"].search_count([("state", "=", "outgoing")]), BODIES * MEMBERS)

        user = members[-1].partner_id.user_ids
        self.env.invalidate_all()
        start = time.time()
        found = env["fraternity.document"].search(document._get_member_domain(user))
        found[:1]._register_member(user, "read")
        self.env.flush_all()
        _logger.info("Library performance: a member finds and opens it in %.3f s", time.time() - start)
        self.assertEqual(self._receipt(document, members[-1]).state, "read")

        self.env.invalidate_all()
        start = time.time()
        summary = self._as(env["fraternity.document.summary"], self.user_grand).search([("document_id", "=", document.id)])
        self.assertEqual(sum(summary.mapped("read_count")), 1)
        _logger.info("Library performance: %s bodies counted in %.3f s", len(summary), time.time() - start)
        self.assertLess(seconds, 60)

from odoo import SUPERUSER_ID, models


class FraternityBody(models.Model):
    _inherit = "fraternity.body"

    def _get_authority(self):
        """Who answers the requests of this body, and who gives an opinion first.

        :return: the nearest superior body above, and the intermediate one in
            the way when it has a company, and so officers, of its own.
        """
        self.ensure_one()
        own = self.sudo()
        intermediate = own.browse()
        above = own.parent_id
        while above and above.level != "superior" and above.parent_id:
            if above.level == "intermediate" and not intermediate:
                intermediate = above
            above = above.parent_id
        if not above or above.company_id == own.company_id:
            return own.browse(), own.browse()
        if intermediate.company_id in (above.company_id, own.company_id):
            intermediate = own.browse()
        return above, intermediate

    def _next_reference(self, code, prefix):
        """Number of a document of the body, which has its own count.

        It does not start again each year: the ranges of a sequence have no
        company, and any officer would read how many documents a lodge has.
        """
        self.ensure_one()
        company = self.sudo().company_id
        # sudo: the sequences are not read by the officers, and this one is of
        # the company of the body, which the caller has checked.
        Sequence = self.env["ir.sequence"].sudo()
        if not Sequence.search_count([("code", "=", code), ("company_id", "=", company.id)], limit=1):
            Sequence.create(
                {
                    "name": code,
                    "code": code,
                    "company_id": company.id,
                    "prefix": f"{prefix}/%(year)s/",
                    "padding": 4,
                }
            )
        return Sequence.with_company(company).next_by_code(code)

    def _notify_role(self, role, summary):
        """Leave a task to the officers of the body, once. It names nobody."""
        # As the superuser: the task says who created it, and that would be
        # somebody of another body.
        for body in self.with_user(SUPERUSER_ID):
            for user in body._get_officer_users(role):
                if not body.activity_ids.filtered(lambda a, user=user: a.user_id == user and a.summary == summary):
                    body.with_context(mail_activity_quick_update=True).activity_schedule(
                        "mail.mail_activity_data_todo", summary=summary, user_id=user.id
                    )

    def _must_report_movements(self):
        """Hook: whether the superior body only knows what it is told.

        In the same database it reads the movements by itself.
        """
        return False

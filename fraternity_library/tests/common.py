from odoo.tests import new_test_user

from odoo.addons.fraternity.tests.common import CANARY, FraternityCommon, register_canary


@register_canary
def _create_library_records(case):
    """Documents of lodge B in every state, and one sent only to lodge B."""
    env = case.env
    category = env.ref("fraternity_library.category_circular")

    def create(body, name, **values):
        attachment = env["ir.attachment"].create({"name": f"{CANARY} {name}.txt", "raw": f"{CANARY} content".encode()})
        return env["fraternity.document"].create(
            {
                "name": f"{CANARY} {name}",
                "summary": f"{CANARY} summary",
                "body_id": body.id,
                "category_id": category.id,
                "attachment_ids": [(6, 0, attachment.ids)],
                **values,
            }
        )

    create(case.lodge_b, "draft")
    published = create(case.lodge_b, "published", needs_ack=True)
    published.action_publish()
    new = env["fraternity.document"].browse(published.action_new_version()["res_id"])
    new.action_publish()
    withdrawn = create(case.lodge_b, "withdrawn")
    withdrawn.action_publish()
    withdrawn.action_withdraw()
    create(case.grand, "from above", audience="chosen", target_body_ids=[(6, 0, case.lodge_b.ids)]).action_publish()


class LibraryCommon(FraternityCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.category = cls.env.ref("fraternity_library.category_circular")
        cls.user_grand = new_test_user(
            cls.env,
            login="grand.scribe",
            email="grand.scribe@office.example.com",
            groups="fraternity.group_secretary",
            company_id=cls.grand.company_id.id,
        )
        # With the module of the superior bodies, only this group publishes for them.
        grand_secretary = cls.env.ref("fraternity_grand.group_grand_secretary", raise_if_not_found=False)
        if grand_secretary:
            cls.user_grand.group_ids += grand_secretary

    @classmethod
    def _create_document(cls, body, name="Letter seven", user=None, file=True, **values):
        Document = cls.env["fraternity.document"]
        if user:
            Document = Document.with_user(user).with_context(allowed_company_ids=user.company_id.ids)
        document = Document.create({"name": name, "body_id": body.id, "category_id": cls.category.id, **values})
        if file:
            attachment = document.env["ir.attachment"].create(
                {"name": f"{name}.txt", "raw": f"Content of {name}".encode(), "res_model": Document._name, "res_id": 0}
            )
            document.attachment_ids = [(4, attachment.id)]
        cls.env.flush_all()  # as the end of a request does
        return document

    @classmethod
    def _receipt(cls, document, member=None, body=None):
        domain = [("document_id", "=", document.id)]
        domain += [("membership_id.member_id", "=", member.id)] if member else [("membership_id", "=", False)]
        domain += [("body_id", "=", body.id)] if body else []
        return cls.env["fraternity.document.receipt"].search(domain)

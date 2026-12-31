import uuid

from odoo import _, api, fields, models, tools
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.fields import Domain


class FraternityDocument(models.Model):
    """A document that a body publishes for itself or for those below it.

    It is stored once and never copied to each company. Who reads it comes
    from three things: the companies of the bodies it is addressed to, its
    state and its degree. The record rules check them for the officers, and
    ``_get_member_domain`` for the members, who have no access to the model.

    It has no chatter: every body that receives it would read the notes.
    """

    _name = "fraternity.document"
    _description = "Document"
    _inherit = ["fraternity.uuid.mixin"]
    _order = "published_date desc, id desc"

    name = fields.Char(string="Title", required=True)
    body_id = fields.Many2one(
        "fraternity.body",
        string="Published By",
        required=True,
        ondelete="restrict",
        index=True,
        default=lambda self: self.env["fraternity.body"].search([("company_id", "=", self.env.company.id)], order="id", limit=1),
    )
    company_id = fields.Many2one(related="body_id.company_id", store=True, index=True)
    order_id = fields.Many2one(related="body_id.order_id")
    category_id = fields.Many2one("fraternity.document.category", required=True, ondelete="restrict", index=True)
    summary = fields.Text()
    attachment_ids = fields.Many2many(
        "ir.attachment", "fraternity_document_attachment_rel", "document_id", "attachment_id", string="Files", copy=False
    )
    audience = fields.Selection(
        [
            ("own", "This body"),
            ("below", "This body and all those below it"),
            ("branch", "One body and all those below it"),
            ("chosen", "Chosen bodies"),
        ],
        string="Addressed To",
        required=True,
        default="own",
    )
    branch_id = fields.Many2one(
        "fraternity.body", string="Branch", ondelete="restrict", index=True, help="For example, a provincial grand lodge."
    )
    target_body_ids = fields.Many2many(
        "fraternity.body", "fraternity_document_body_rel", "document_id", "body_id", string="Bodies"
    )
    reader_company_ids = fields.Many2many(
        "res.company",
        "fraternity_document_company_rel",
        "document_id",
        "company_id",
        string="Companies That Read It",
        compute="_compute_reader_company_ids",
        store=True,
        compute_sudo=True,
        groups="base.group_system",
        help="Those of the bodies it is addressed to. A body added later to the tree enters by itself.",
    )
    officers_only = fields.Boolean(help="The members without an office do not see it.")
    degree_id = fields.Many2one(
        "fraternity.degree", string="Minimum Degree", ondelete="restrict", index=True, help="Nobody below it learns that the document exists."
    )
    needs_ack = fields.Boolean(string="Ask for Acknowledgement")
    state = fields.Selection(
        [("draft", "Draft"), ("published", "Published"), ("replaced", "Replaced"), ("withdrawn", "Withdrawn")],
        required=True,
        default="draft",
        readonly=True,
        copy=False,
        index=True,
    )
    version = fields.Integer(default=1, readonly=True, copy=False)
    series = fields.Char(default=lambda self: str(uuid.uuid4()), required=True, readonly=True, copy=False, index=True)
    version_ids = fields.Many2many("fraternity.document", string="Other Versions", compute="_compute_version_ids")
    published_date = fields.Date(string="Published On", readonly=True, copy=False)
    published_by_id = fields.Many2one("res.users", string="Approved By", readonly=True, copy=False)
    withdrawn_date = fields.Date(string="Withdrawn On", readonly=True, copy=False)

    is_publisher = fields.Boolean(compute="_compute_is_publisher")
    can_acknowledge = fields.Boolean(compute="_compute_can_acknowledge")
    reached_count = fields.Integer(string="Members", compute="_compute_counts")
    pending_count = fields.Integer(string="Not Delivered", compute="_compute_counts")
    read_count = fields.Integer(string="Read", compute="_compute_counts")
    ack_count = fields.Integer(string="Acknowledged", compute="_compute_counts")

    _series_version_uniq = models.Constraint("UNIQUE(series, version)", "There is already a newer version of this document.")

    _protected_fields = {"state", "version", "series", "published_date", "published_by_id", "withdrawn_date"}

    @api.depends(
        "audience",
        "body_id.company_id",
        "body_id.visible_company_ids",
        "branch_id.visible_company_ids",
        "target_body_ids.company_id",
    )
    def _compute_reader_company_ids(self):
        for document in self:
            if document.audience == "below":
                companies = document.body_id.visible_company_ids
            elif document.audience == "branch":
                companies = document.branch_id.visible_company_ids
            elif document.audience == "chosen":
                companies = document.target_body_ids.company_id
            else:
                companies = document.body_id.company_id
            document.reader_company_ids = companies

    @api.depends("series")
    def _compute_version_ids(self):
        # The record rules leave a reader with the published one only.
        for document in self:
            document.version_ids = self.search([("series", "=", document.series), ("id", "!=", document._origin.id)], order="version desc")

    @api.depends("company_id")
    @api.depends_context("allowed_company_ids")
    def _compute_is_publisher(self):
        for document in self:
            document.is_publisher = document.company_id in self.env.companies

    @api.depends("state", "needs_ack")
    @api.depends_context("uid", "allowed_company_ids")
    def _compute_can_acknowledge(self):
        for document in self:
            document.can_acknowledge = bool(document._get_bodies_to_acknowledge())

    @api.depends("state")
    @api.depends_context("uid", "allowed_company_ids")
    def _compute_counts(self):
        """The publisher counts every body; the others, only their own.

        sudo: the publisher has no access to the receipts of other companies,
        because they name their members. It gets the numbers and no name.
        """
        counts = {}
        documents = self._origin
        Receipt = self.env["fraternity.document.receipt"].sudo()
        base = Domain([("membership_id", "!=", False), ("blocked", "!=", True)])
        own = documents.filtered("is_publisher")
        for records, domain in (
            (own, Domain.TRUE),
            (documents - own, Domain("company_id", "in", self.env.companies.ids)),
        ):
            for document, state, count in Receipt._read_group(
                base & domain & Domain("document_id", "in", records.ids), ["document_id", "state"], ["__count"]
            ):
                counts[document.id, state] = count
        for document in self:
            def count(*states, key=document._origin.id):
                return sum(counts.get((key, state), 0) for state in states)

            document.pending_count = count("pending")
            document.ack_count = count("acknowledged")
            document.read_count = count("read", "acknowledged")
            document.reached_count = count("pending", "notified", "delivered", "read", "acknowledged")

    # Constraints ------------------------------------------------------------

    @api.constrains("audience", "body_id", "branch_id", "target_body_ids")
    def _check_audience(self):
        for document in self.sudo():
            if document.audience == "branch" and not document.branch_id:
                raise ValidationError(_("Choose the branch that receives the document."))
            if document.audience == "chosen" and not document.target_body_ids:
                raise ValidationError(_("Choose the bodies that receive the document."))
            targets = document.branch_id if document.audience == "branch" else document.target_body_ids
            if document.audience in ("branch", "chosen") and targets.filtered(
                lambda body, path=document.body_id.parent_path: not body.parent_path.startswith(path)
            ):
                raise ValidationError(_("A body only publishes for itself and for those below it."))

    @api.constrains("degree_id", "body_id")
    def _check_degree_order(self):
        for document in self.sudo():
            if document.degree_id and document.degree_id.order_id != document.body_id.order_id:
                raise ValidationError(_("The degree and the body must belong to the same order."))

    def _check_own_degree(self, vals):
        """Say it in plain words before the record rule refuses it."""
        degree = self.env["fraternity.degree"].browse(vals.get("degree_id") or [])
        if degree and not self.env.su and self.env.user not in degree.sudo().user_ids:
            raise UserError(_("You cannot reserve a document for a degree that you do not hold."))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not self.env.su and self._protected_fields & vals.keys():
                raise AccessError(_("A document is published and withdrawn with its buttons."))
            self._check_own_degree(vals)
        # One by one: each document begins a series of its own.
        vals_list = [self._with_protected_defaults([vals], self._protected_fields)[0] for vals in vals_list]
        documents = super().create(vals_list)
        documents._bind_attachments()
        return documents

    def write(self, vals):
        if not self.env.su and (self._protected_fields | {"body_id"}) & vals.keys():
            raise AccessError(_("A document is published and withdrawn with its buttons."))
        self._check_own_degree(vals)
        before = {document: document.attachment_ids for document in self} if "attachment_ids" in vals else {}
        result = super().write(vals)
        if "attachment_ids" in vals:
            self._bind_attachments()
            for document, attachments in before.items():
                # A file taken out by mistake must not stay readable.
                removed = attachments - document.attachment_ids
                removed.filtered(lambda a, document=document: a.res_model == self._name and a.res_id == document.id).unlink()
        return result

    @api.ondelete(at_uninstall=False)
    def _unlink_except_published(self):
        if self.filtered(lambda document: document.state != "draft"):
            raise UserError(_("A document that has been published is not deleted: withdraw it."))

    def _bind_attachments(self):
        """Every file belongs to one document, and so follows its permission."""
        for document in self:
            # sudo: the owner of each file is checked here, one by one.
            for attachment in document.sudo().attachment_ids:
                if attachment.res_model == self._name and attachment.res_id == document.id:
                    continue
                if attachment.type != "binary":
                    raise UserError(_("Attach a file, not a link."))
                if attachment.res_id or not (self.env.su or attachment.create_uid == self.env.user):
                    raise AccessError(_("This file belongs to another record: attach a copy."))
                attachment.write({"res_model": self._name, "res_id": document.id, "public": False, "access_token": False})

    # Audience ----------------------------------------------------------------

    def _get_target_bodies(self):
        """Bodies it is addressed to today."""
        self.ensure_one()
        document = self.sudo()
        if document.audience in ("below", "branch"):
            top = document.body_id if document.audience == "below" else document.branch_id
            bodies = document.env["fraternity.body"].search([("id", "child_of", top.id)], order="id")
        else:
            bodies = document.target_body_ids if document.audience == "chosen" else document.body_id
        return bodies.filtered(lambda body: body.state != "closed")

    def _get_audience_domain(self, bodies):
        """Documents addressed to any of these bodies."""
        above = {int(key) for path in bodies.mapped("parent_path") for key in path.split("/") if key}
        return Domain.OR(
            [
                Domain([("audience", "=", "own"), ("body_id", "in", bodies.ids)]),
                Domain([("audience", "=", "below"), ("body_id", "in", list(above))]),
                Domain([("audience", "=", "branch"), ("branch_id", "in", list(above))]),
                Domain([("audience", "=", "chosen"), ("target_body_ids", "in", bodies.ids)]),
            ]
        )

    @api.model
    def _get_portal_memberships(self, user):
        """Memberships that let this portal user read: the member may attend and
        that body has opened the portal for him."""
        return self.env["fraternity.membership"].sudo().search(
            [
                ("member_id.partner_id", "=", user.partner_id.id),
                ("can_attend", "=", True),
                ("blocked", "=", False),
                ("company_id", "in", user.sudo().company_ids.ids),
            ]
        )

    @api.model
    def _get_member_domain(self, user):
        """Documents that a member reads in the portal.

        The portal has no access to this model: its pages use sudo with this
        domain, which is the only door.
        """
        memberships = self._get_portal_memberships(user)
        if not memberships:
            return Domain.FALSE
        holding = memberships._get_holding_office()
        return Domain.AND(
            [
                Domain("state", "=", "published"),
                Domain("reader_company_ids", "in", memberships.company_id.ids),
                Domain("degree_id", "=", False) | Domain("degree_id.user_ids", "in", user.ids),
                (Domain("officers_only", "=", False) & self._get_audience_domain(memberships.body_id))
                | self._get_audience_domain(holding.body_id),
            ]
        )

    def _get_reached_memberships(self, domain=None):
        """Memberships that the document reaches, with or without the portal."""
        self.ensure_one()
        document = self.sudo()
        domain = Domain(domain or Domain.TRUE) & Domain(
            [("body_id", "in", document._get_target_bodies().ids), ("can_attend", "=", True), ("blocked", "=", False)]
        )
        if document.degree_id:
            degree = document.degree_id
            holding = document.env["fraternity.degree"].with_context(active_test=False).search(
                [("track_id", "=", degree.track_id.id), ("sequence", ">=", degree.sequence)]
            )
            domain &= Domain("member_id.award_ids", "any", [("state", "=", "done"), ("degree_id", "in", (degree | holding).ids)])
        memberships = document.env["fraternity.membership"].search(domain, order="id")
        return memberships._get_holding_office() if document.officers_only else memberships

    # Steps --------------------------------------------------------------------

    def _check_can_publish(self):
        """Hook: who approves for the body, for example the grand secretary."""
        if self.env.su:
            return
        user = self.env.user
        if not (user.has_group("fraternity.group_secretary") or user.has_group("fraternity.group_presiding")):
            raise AccessError(_("Only the presiding officer or the secretary publishes a document."))
        if self.filtered(lambda document: document.company_id not in self.env.companies):
            raise AccessError(_("The document belongs to another body."))

    def action_publish(self):
        self.check_access("read")
        self._check_can_publish()
        if self.filtered(lambda document: document.state != "draft"):
            raise UserError(_("Only a draft can be published."))
        if self.filtered(lambda document: not document.attachment_ids and not document.summary):
            raise UserError(_("Attach a file or write a summary first."))
        # sudo: a published document cannot be written by anybody, and the
        # receipts are those of other companies. The permission is checked above.
        documents = self.sudo()
        documents.write({"state": "published", "published_date": fields.Date.context_today(self), "published_by_id": self.env.uid})
        for document in documents:
            # Only its own versions: the series of a document can be read by whoever receives it.
            documents.search(
                [("series", "=", document.series), ("body_id", "=", document.body_id.id), ("state", "=", "published"), ("id", "!=", document.id)]
            ).write({"state": "replaced"})
        documents._distribute()
        return True

    def action_withdraw(self):
        self.check_access("read")
        self._check_can_publish()
        if self.filtered(lambda document: document.state != "published"):
            raise UserError(_("Only a published document can be withdrawn."))
        self.sudo().write({"state": "withdrawn", "withdrawn_date": fields.Date.context_today(self)})
        return True

    def action_new_version(self):
        """Prepare the text that will replace this one when it is published."""
        self.ensure_one()
        self.check_access("read")
        self._check_can_prepare()
        document = self.sudo()
        last = document.search([("series", "=", document.series)], order="version desc", limit=1)
        if last != document or document.state == "draft":
            raise UserError(_("There is already a newer version of this document."))
        new = document.copy({"name": document.name, "series": document.series, "version": document.version + 1})
        for attachment in document.attachment_ids:
            new.attachment_ids += attachment.copy({"res_id": new.id})
        return {
            "type": "ir.actions.act_window",
            "res_model": self._name,
            "res_id": new.id,
            "view_mode": "form",
        }

    def _check_can_prepare(self):
        if not self.env.su and (not self.env.user.has_group("fraternity.group_secretary") or not self.is_publisher):
            raise AccessError(_("Only the secretary of the body prepares a new version."))

    # Distribution --------------------------------------------------------------

    def _distribute(self):
        """Create the receipts and tell each person once.

        Everything goes in a few large queries: a circular of a grand lodge
        reaches thousands of members.
        """
        documents = self.sudo()
        partners = documents.env["res.partner"]
        vals_list = []
        now = fields.Datetime.now()
        for document in documents:
            memberships = document._get_reached_memberships()
            portal = documents._get_portal_companies(memberships.member_id.partner_id)
            for membership in memberships:
                partner = membership.member_id.partner_id
                notified = bool(partner.email) and membership.company_id.id in portal.get(partner.id, ())
                if notified:
                    partners |= partner
                vals_list.append(document._prepare_receipt(membership.body_id, membership, notified and now))
            bodies = document._get_target_bodies() - document.body_id
            secretaries = document._get_secretary_users(bodies)
            for body in bodies:
                user = secretaries.get(body.id)
                if user:
                    partners |= user.partner_id
                vals_list.append(document._prepare_receipt(body, None, user and now))
        documents.env["fraternity.document.receipt"].create(vals_list)
        documents._send_notice(partners - self.env.user.partner_id)

    def _prepare_receipt(self, body, membership=None, notified=False):
        return {
            "document_id": self.id,
            "body_id": body.id,
            "membership_id": membership.id if membership else False,
            "state": "notified" if notified else "pending",
            "notified_date": notified or False,
        }

    @api.model
    def _get_portal_companies(self, partners):
        """Contact -> companies where his body has opened the portal."""
        users = self.env["res.users"].sudo().search([("partner_id", "in", partners.ids), ("share", "=", True)])
        return {user.partner_id.id: set(user.company_ids.ids) for user in users}

    def _get_secretary_users(self, bodies):
        """Body -> user of its secretary, who hands it to those without portal."""
        accesses = self.env["fraternity.access"].sudo().search([("body_id", "in", bodies.ids), ("state", "=", "active")])
        accesses = accesses.filtered(lambda access: access._has_duty("secretary"))
        holders = self.sudo().degree_id.user_ids
        return {
            access.body_id.id: access.user_id for access in accesses if not self.sudo().degree_id or access.user_id in holders
        }

    @api.model
    def _send_notice(self, partners):
        """Queue one email per person, which does not say what it is about."""
        if not partners:
            return
        Mail = self.env["mail.mail"].sudo()
        neutral = self.env["ir.config_parameter"].sudo().get_param("fraternity.neutral_name") or _("Administration")
        address = self.env["ir.mail_server"]._get_default_from_address() or self.env.user.email
        sender = tools.formataddr((neutral, address)) if address else False
        vals_list = []
        for lang, group in partners.grouped("lang").items():
            notice = Mail.with_context(lang=lang)._fraternity_neutral_notice()
            vals_list += [
                {
                    "subject": notice["subject"],
                    "body_html": notice["body"],
                    "email_from": sender,
                    "reply_to": sender,
                    "author_id": False,
                    "recipient_ids": [(4, partner.id)],
                    "auto_delete": True,
                }
                for partner in group
            ]
        Mail.create(vals_list)
        self.env.ref("mail.ir_cron_mail_scheduler_action").sudo()._trigger()

    def _complete_receipts(self, memberships):
        """Receipts of members that arrived, or got the degree, afterwards."""
        self.ensure_one()
        Receipt = self.env["fraternity.document.receipt"].sudo()
        receipts = Receipt.search([("document_id", "=", self.id), ("membership_id", "in", memberships.ids)])
        missing = memberships - receipts.membership_id
        return receipts | Receipt.create([self._prepare_receipt(membership.body_id, membership) for membership in missing])

    def _register_member(self, user, state):
        """The member reads or acknowledges in the portal.

        A member of two lodges has a receipt in each, and reads once: it counts
        in all those that have opened the portal for him.
        """
        self.ensure_one()
        memberships = self._get_reached_memberships([("id", "in", self._get_portal_memberships(user).ids)])
        self._complete_receipts(memberships)._advance(state)

    def _get_member_receipts(self, user, states):
        """Receipts of this portal user, in the bodies that let him in."""
        return self.env["fraternity.document.receipt"].sudo().search(
            [
                ("document_id", "in", self.ids),
                ("membership_id", "in", self._get_portal_memberships(user).ids),
                ("state", "in", states),
            ]
        )

    def _read_by(self, user):
        return self & self._get_member_receipts(user, ("read", "acknowledged")).document_id

    def _is_acknowledged_by(self, user):
        return bool(self._get_member_receipts(user, ("acknowledged",)))

    # Buttons ---------------------------------------------------------------------

    def _get_bodies_to_acknowledge(self):
        """Own bodies of the user that still have to acknowledge the document."""
        self.ensure_one()
        user = self.env.user
        none = self.env["fraternity.body"]
        if not self.needs_ack or self.state != "published":
            return none
        if not (user.has_group("fraternity.group_secretary") or user.has_group("fraternity.group_presiding")):
            return none
        # sudo: only to know whether the own body has answered.
        bodies = self._get_target_bodies().filtered(lambda body: body.company_id in self.env.companies) - self.sudo().body_id
        done = self.env["fraternity.document.receipt"].sudo().search(
            [("document_id", "=", self._origin.id), ("membership_id", "=", False), ("state", "=", "acknowledged")]
        )
        return bodies - done.body_id

    def action_acknowledge(self):
        """The secretary or the presiding officer answers for the body."""
        self.check_access("read")
        for document in self:
            bodies = document._get_bodies_to_acknowledge()
            if not bodies:
                raise UserError(_("There is nothing to acknowledge in this document."))
            # sudo: nobody writes the receipts by hand. The body is one's own.
            Receipt = self.env["fraternity.document.receipt"].sudo()
            receipts = Receipt.search(
                [("document_id", "=", document.id), ("membership_id", "=", False), ("body_id", "in", bodies.ids)]
            )
            receipts |= Receipt.create([document._prepare_receipt(body) for body in bodies - receipts.body_id])
            receipts._advance("acknowledged")
        return True

    def action_open_receipts(self):
        """Members of the own body, with those who arrived later."""
        self.ensure_one()
        self.check_access("read")
        if self.state == "published" and self.env.user.has_group("fraternity.group_secretary"):
            self._complete_receipts(self._get_reached_memberships([("company_id", "in", self.env.companies.ids)]))
        return {
            "type": "ir.actions.act_window",
            "name": _("Members"),
            "res_model": "fraternity.document.receipt",
            "view_mode": "list",
            "domain": [("document_id", "=", self.id), ("membership_id", "!=", False)],
            "context": {"search_default_missing": self.state == "published"},
        }

    def action_open_summary(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Bodies"),
            "res_model": "fraternity.document.summary",
            "view_mode": "list",
            "domain": [("document_id", "=", self.id)],
        }


class FraternityMembership(models.Model):
    _inherit = "fraternity.membership"

    def _get_holding_office(self):
        """Those of these memberships that hold an office of their body now."""
        terms = self.env["fraternity.office.term"].sudo().search([("membership_id", "in", self.ids), ("state", "=", "active")])
        return self & terms.membership_id.with_env(self.env)

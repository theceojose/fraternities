import contextlib

from odoo import _, api, fields, models
from odoo.exceptions import AccessDenied, ValidationError


class ResUsers(models.Model):
    _inherit = "res.users"

    fraternity_access_ids = fields.One2many("fraternity.access", "user_id", string="Office", groups="base.group_system")
    fraternity_degree_ids = fields.Many2many(
        "fraternity.degree",
        "fraternity_degree_user_rel",
        "user_id",
        "degree_id",
        string="Degrees Held",
        compute="_compute_fraternity_degree_ids",
        store=True,
        compute_sudo=True,
        copy=False,
        groups="base.group_system",
        help="Content reserved to a degree looks at this relation.",
    )
    fraternity_is_reader = fields.Boolean(
        compute="_compute_fraternity_degree_ids", store=True, compute_sudo=True, copy=False, groups="base.group_system"
    )

    @api.depends(
        "active",
        "group_ids",
        "partner_id.fraternity_member_ids.award_ids.state",
        "partner_id.fraternity_member_ids.award_ids.degree_id",
        "partner_id.fraternity_member_ids.standing_ids.can_attend",
        "fraternity_access_ids.member_id",
        "fraternity_access_ids.state",
        "fraternity_access_ids.member_id.award_ids.state",
        "fraternity_access_ids.member_id.award_ids.degree_id",
        "fraternity_access_ids.member_id.standing_ids.can_attend",
    )
    def _compute_fraternity_degree_ids(self):
        supervisor = self.env.ref("fraternity.group_supervisor", raise_if_not_found=False)
        every_degree = None
        for user in self:
            degrees = self.env["fraternity.degree"]
            holders = user.fraternity_access_ids.filtered(lambda a: a.state == "active").member_id
            if supervisor and supervisor in user.all_group_ids and not holders:
                # Set up by hand, without an officer whose degrees are known.
                if every_degree is None:
                    every_degree = degrees.with_context(active_test=False).search([])
                degrees = every_degree
                user.fraternity_is_reader = True
            else:
                members = user.partner_id.fraternity_member_ids | holders
                user.fraternity_is_reader = bool(members)
                for standing in members.standing_ids.filtered("can_attend"):
                    degrees |= standing.member_id._get_degrees(standing.order_id)
            user.fraternity_degree_ids = degrees

    @api.model
    def _get_fraternity_writer_groups(self):
        """Groups that write: whoever has one works in a single company."""
        groups = self.env["res.groups"]
        for xmlid in ("fraternity.group_secretary", "fraternity.group_treasurer", "fraternity.group_presiding"):
            groups |= self.env.ref(xmlid, raise_if_not_found=False) or groups
        return groups

    @api.model
    def _get_fraternity_forbidden_for_supervisor(self):
        """Groups that a supervisor, who reads every company, cannot have."""
        groups = self._get_fraternity_writer_groups()
        return groups | self.env.ref("base.group_partner_manager")

    @api.constrains("group_ids", "company_ids", "active")
    def _check_fraternity_scope(self):
        writers = self._get_fraternity_writer_groups()
        supervisor = self.env.ref("fraternity.group_supervisor", raise_if_not_found=False)
        for user in self.sudo().filtered("active"):
            if user._is_superuser_or_admin():
                continue
            if user.all_group_ids & writers and len(user.company_ids) > 1:
                raise ValidationError(_("The user of an office works in one company only: “%s”.", user.login))
            if supervisor and supervisor in user.all_group_ids:
                if user.all_group_ids & self._get_fraternity_forbidden_for_supervisor():
                    raise ValidationError(
                        _("A supervision access only reads: use another access to work in the superior body (“%s”).", user.login)
                    )

    @contextlib.contextmanager
    def _assert_can_auth(self, user=None):
        """Take the same time whether the address has an account or not.

        Checking a password takes some tenths of a second on purpose, and Odoo
        skips it when there is no user: the clock would tell who is a member.
        """
        with super()._assert_can_auth(user=user):
            try:
                yield
            except AccessDenied:
                # A text is the login that somebody typed; a number, a known user.
                if isinstance(user, str) and not self._fraternity_has_password(user):
                    self._crypt_context().hash("the time of checking a password")
                raise

    def _fraternity_has_password(self, login):
        user = self.sudo().search(self._get_login_domain(login), limit=1)
        self.env.cr.execute("SELECT 1 FROM res_users WHERE id = %s AND COALESCE(password, '') != ''", [user.id or 0])
        return bool(self.env.cr.fetchone())

    def _is_superuser_or_admin(self):
        self.ensure_one()
        return self.id in (self.env.ref("base.user_root").id, self.env.ref("base.user_admin", raise_if_not_found=False).id)

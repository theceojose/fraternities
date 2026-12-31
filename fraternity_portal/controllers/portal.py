from odoo import _
from odoo.exceptions import AccessDenied, UserError
from odoo.http import request, route
from odoo.tools import email_normalize

from odoo.addons.portal.controllers.portal import CustomerPortal


class FraternityPortal(CustomerPortal):
    """Pages of the member. Other modules inherit this class.

    Portal users have no rights on the ``fraternity.*`` models. Each page starts
    from ``_fraternity_memberships()``, and whatever it reads with ``sudo()``
    keeps to those memberships.
    """

    # Helpers for every module --------------------------------------------------

    def _fraternity_memberships(self):
        """Memberships of the signed-in member, where the portal is open."""
        user = request.env.user
        # sudo: limited to the contact of the user and to the companies that
        # his bodies have opened for him.
        return (
            request.env["fraternity.membership"]
            .sudo()
            .search(
                [
                    ("member_id.partner_id", "=", user.partner_id.id),
                    ("company_id", "in", user.company_ids.ids),
                    ("state", "not in", ("pending", "ended")),
                    ("blocked", "=", False),
                ]
            )
        )

    def _fraternity_get_memberships(self, membership_id=None):
        """The same, or 404: somebody who is not a member, and a wrong id."""
        memberships = self._fraternity_memberships()
        if membership_id is not None:
            memberships = memberships.filtered(lambda m: m.id == membership_id)
        if not memberships:
            raise request.not_found()
        return memberships

    def _fraternity_render(self, template, values=None, title=False):
        """Render a page of the member; ``title`` ends the breadcrumbs."""
        return request.render(
            template,
            {
                **self._prepare_portal_layout_values(),
                "page_name": "fraternity",
                "fraternity_title": title,
                **(values or {}),
            },
            headers={
                "Cache-Control": "no-store",
                "Referrer-Policy": "same-origin",
                "X-Frame-Options": "SAMEORIGIN",
                "Content-Security-Policy": "frame-ancestors 'self'",
            },
        )

    # Home ----------------------------------------------------------------------

    @route()
    def home(self, **kw):
        response = super().home(**kw)
        memberships = self._fraternity_memberships()
        # A card with a counter is in the page even when it is hidden, so it
        # is not sent at all to somebody who is not a member.
        response.qcontext["fraternity_home"] = bool(memberships)
        memberships._portal_seen()
        return response

    # Membership ----------------------------------------------------------------

    def _prepare_fraternity_values(self, memberships):
        """Values of /my/fraternity. Other modules add those of their cards."""
        return {
            "memberships": memberships,
            "contact": request.env.user.partner_id,
            "entries": {membership.id: self._prepare_fraternity_entry(membership) for membership in memberships},
            "fraternity_can_enable_totp": "auth_totp_portal" in request.env["ir.module.module"]._installed()
            and not request.env.user.totp_enabled,
        }

    def _prepare_fraternity_entry(self, membership):
        """Degrees and offices of a membership.

        A degree conferred by a body without the portal is shown without the
        body, as the other secretaries see it.
        """
        awards = membership.member_id.award_ids.filtered(
            lambda a: a.state == "done" and a.order_id == membership.order_id
        )
        companies = request.env.user.company_ids
        return {
            "degrees": [
                {
                    "name": award.degree_id.name,
                    "date": award.date,
                    "body": award.body_id.display_name if award.company_id in companies else False,
                }
                for award in awards.sorted("date")
            ],
            "terms": membership.env["fraternity.office.term"].search(
                [("membership_id", "=", membership.id), ("state", "in", ("active", "ended"))]
            ),
        }

    @route("/my/fraternity", type="http", auth="user", website=True, methods=["GET"])
    def fraternity(self, **kw):
        memberships = self._fraternity_get_memberships()
        memberships._portal_seen()
        return self._fraternity_render(
            "fraternity_portal.portal_my_fraternity", self._prepare_fraternity_values(memberships)
        )

    # Card ----------------------------------------------------------------------

    @route(
        ["/my/fraternity/card", "/my/fraternity/card/<int:membership_id>"],
        type="http",
        auth="user",
        website=True,
        methods=["GET"],
    )
    def fraternity_card(self, membership_id=None, **kw):
        membership = self._fraternity_get_memberships(membership_id)[0]
        return self._fraternity_render(
            "fraternity_portal.portal_my_card",
            {"membership": membership, "memberships": self._fraternity_memberships(), "qr": membership._get_portal_card_qr()},
            title=_("Card"),
        )

    @route("/my/fraternity/card/<int:membership_id>/renew", type="http", auth="user", website=True, methods=["POST"])
    def fraternity_card_renew(self, membership_id, **kw):
        membership = self._fraternity_get_memberships(membership_id)
        # A card that the secretary cancelled is only given back by him.
        if membership.has_portal_card:
            membership._portal_renew_token()
        return request.redirect(f"/my/fraternity/card/{membership.id}")

    # Email ---------------------------------------------------------------------

    def _fraternity_email_page(self, **values):
        proposals = self._fraternity_get_memberships().filtered("portal_proposed_email")
        return self._fraternity_render(
            "fraternity_portal.portal_my_email",
            {"contact": request.env.user.partner_id, "proposals": proposals, **values},
            title=_("Email address"),
        )

    @route("/my/fraternity/email", type="http", auth="user", website=True, methods=["GET", "POST"])
    def fraternity_email(self, email="", password="", **kw):
        self._fraternity_get_memberships()
        if request.httprequest.method == "GET":
            return self._fraternity_email_page()
        user = request.env.user
        address = email_normalize(email)
        if not address:
            return self._fraternity_email_page(email=email, error=_("Write a valid email address."))
        if address == email_normalize(user.partner_id.email or "") and address == user.login:
            return self._fraternity_email_page(email=email, error=_("This is already your address."))
        Users = request.env["res.users"]
        try:
            with Users._assert_can_auth(user=user.login):  # after some mistakes it waits, as the page to sign in
                Users._check_credentials({"login": user.login, "password": password, "type": "password"}, {"interactive": True})
        except AccessDenied:
            return self._fraternity_email_page(email=email, error=_("The password is not correct."))
        try:
            user._fraternity_request_email(address)
        except UserError as error:
            return self._fraternity_email_page(email=email, error=str(error))
        return self._fraternity_email_page(sent=True)

    @route("/my/fraternity/email/dismiss/<int:membership_id>", type="http", auth="user", website=True, methods=["POST"])
    def fraternity_email_dismiss(self, membership_id, **kw):
        self._fraternity_get_memberships(membership_id).write({"portal_proposed_email": False})
        return request.redirect("/my/fraternity/email")

    @route(
        "/my/email/confirm/<string:token>", type="http", auth="user", website=True, methods=["GET", "POST"]
    )
    def fraternity_email_confirm(self, token, **kw):
        """The link shows a button: a mail filter that opens it changes nothing."""
        self._fraternity_get_memberships()
        user = request.env.user
        address = user._fraternity_read_email_token(token)
        if not address:
            return self._fraternity_email_page(error=_("The link is not valid or has expired. Ask for another one."))
        if request.httprequest.method == "GET":
            return self._fraternity_render(
                "fraternity_portal.portal_email_confirm", {"address": address}, title=_("Email address")
            )
        try:
            user._fraternity_change_email(token)
        except UserError as error:
            return self._fraternity_email_page(error=str(error))
        # The other sessions end; this one goes on, as when the password changes.
        request.session.session_token = user._compute_session_token(request.session.sid)
        return self._fraternity_email_page(changed=True)

    # Check of a card ----------------------------------------------------------

    @route("/fraternity/check/<string:token>", type="http", auth="public", website=True, sitemap=False)
    def fraternity_card_check(self, token, **kw):
        """Page that the QR of a card opens, for officers with a session.

        Everybody else gets the 404 of any other address, whether the card
        exists or not. There is a single exit, so that not even the traceback
        of the debug mode tells one case from the other.
        """
        membership = request.env["fraternity.membership"]._find_by_card(token, request.env.user)
        if not membership:
            raise request.not_found()
        return self._fraternity_render("fraternity_portal.portal_card_check", {"membership": membership})

    # Contact data: the form of the portal, without the name and the email ------

    def _is_fraternity_contact(self, partner):
        user = request.env.user
        return partner == user.partner_id and bool(partner.sudo().fraternity_member_ids)

    def _prepare_address_form_values(self, partner_sudo, *args, **kwargs):
        values = super()._prepare_address_form_values(partner_sudo, *args, **kwargs)
        values["fraternity_locked"] = self._is_fraternity_contact(partner_sudo)
        return values

    def _needs_address(self):
        """A member may correct the phone without giving the address."""
        return super()._needs_address() and not self._is_fraternity_contact(request.env.user.partner_id)

    def _validate_address_values(self, address_values, partner_sudo, *args, **kwargs):
        invalid, missing, messages = super()._validate_address_values(address_values, partner_sudo, *args, **kwargs)
        if self._is_fraternity_contact(partner_sudo):
            for name, message in (
                ("name", _("Ask your secretary to correct the name.")),
                ("email", _("The email address is changed in its own page.")),
            ):
                if name in address_values and (address_values[name] or "") != (partner_sudo[name] or ""):
                    invalid.add(name)
                    messages.append(message)
        return invalid, missing, messages

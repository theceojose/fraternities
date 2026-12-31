from odoo import _, http
from odoo.exceptions import ValidationError
from odoo.fields import Domain
from odoo.http import request

from odoo.addons.account_payment.controllers import payment, portal


class PortalAccount(portal.PortalAccount):
    """Overdue invoices, one payment per body.

    Odoo pays them together, and refuses when they belong to two companies: a
    member of two lodges could not pay anything.
    """

    def _get_overdue_invoices_domain(self, partner_id=None):
        domain = super()._get_overdue_invoices_domain(partner_id)
        company_id = request.env.context.get("fraternity_overdue_company_id")
        return list(Domain(domain) & Domain("company_id", "=", company_id)) if company_id else domain

    @http.route()
    def portal_my_overdue_invoices(self, access_token=None, company_id=None, **kw):
        moves = request.env["account.move"]
        if moves.has_access("read"):
            # The record rules leave only the invoices of this contact.
            invoices = moves.search(self._get_overdue_invoices_domain())
            by_company = invoices.grouped("company_id")
            company = next((c for c in by_company if str(c.id) == company_id), None)
            if not company and len(by_company) > 1:
                return request.render(
                    "fraternity_account.portal_overdue_by_body",
                    {
                        "page_name": "overdue_by_body",
                        "groups": [
                            {
                                # sudo: the names of the own bodies.
                                "name": own.sudo().name,
                                "url": f"/my/invoices/overdue?company_id={own.id}",
                                "invoices": lines,
                                "amount": sum(lines.mapped("amount_residual")),
                                "currency": lines.currency_id[:1],
                            }
                            for own, lines in by_company.items()
                        ],
                    },
                )
            if company:
                request.update_context(fraternity_overdue_company_id=company.id)
        return super().portal_my_overdue_invoices(access_token=access_token, **kw)

    def _overdue_invoices_get_page_view_values(self, overdue_invoices, **kwargs):
        values = super()._overdue_invoices_get_page_view_values(overdue_invoices, **kwargs)
        if overdue_invoices and "transaction_route" in values:
            values["transaction_route"] = f"/invoice/transaction/overdue/{overdue_invoices.company_id.id}"
        return values


class PaymentPortal(payment.PaymentPortal):
    @http.route("/invoice/transaction/overdue/<int:company_id>", type="jsonrpc", auth="public")
    def fraternity_overdue_transaction(self, company_id, payment_reference, **kwargs):
        """Pay the overdue invoices of one body."""
        request.update_context(fraternity_overdue_company_id=company_id)
        return self.overdue_invoices_transaction(payment_reference, **kwargs)

    @http.route()
    def overdue_invoices_transaction(self, payment_reference, **kwargs):
        if not request.env.user._is_public():
            invoices = request.env["account.move"].search(self._get_overdue_invoices_domain())
            if not invoices:
                raise ValidationError(_("There are no overdue invoices."))
            if len(invoices.company_id) > 1:
                raise ValidationError(_("The invoices of each body are paid separately."))
        return super().overdue_invoices_transaction(payment_reference, **kwargs)

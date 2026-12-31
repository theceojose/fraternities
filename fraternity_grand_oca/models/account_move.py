from odoo import _, models


class AccountMove(models.Model):
    """The capitation of a superior body becomes a draft bill in each lodge.

    The module of OCA copies every invoice between two companies, in both
    directions, and posts the copy. Between bodies only the capitation
    crosses, only downwards, and the treasurer of the lodge validates it.
    """

    _inherit = "account.move"

    def _get_capita_statements(self):
        # sudo: whoever posts an invoice may not read the capitation.
        return self.env["fraternity.capita.statement"].sudo().search([("move_id", "in", self.ids)])

    def _find_company_from_invoice_partner(self):
        company = super()._find_company_from_invoice_partner()
        if company and (company | self.company_id).sudo().fraternity_body_ids and not self._get_capita_statements():
            return False
        return company

    def _inter_company_create_invoice(self, dest_company):
        statements = self._get_capita_statements()
        if not statements:
            return super()._inter_company_create_invoice(dest_company)
        if not self.env["account.journal"].sudo().search_count([("company_id", "=", dest_company.id), ("type", "=", "purchase")], limit=1):
            # The lodge does not keep its accounts here yet. It reads its statement.
            return {}
        if dest_company.sudo().invoice_auto_validation:
            dest_company.sudo().invoice_auto_validation = False
        # Without following it, whoever charges would read later what the lodge writes in its bill.
        source = self.with_context(mail_create_nosubscribe=True)
        result = super(AccountMove, source)._inter_company_create_invoice(dest_company)
        for body in statements.body_id:
            body._notify_role("treasurer", _("The capitation waits in a draft bill: check it and post it in Treasury › Capitation Bills."))
        return result

    def button_draft(self):
        """The bill of a lodge that nobody has posted yet is already a draft."""
        waiting = self.filtered(lambda move: move.state == "draft" and move.auto_generated)
        return super(AccountMove, self - waiting).button_draft()

    def _attach_original_pdf_report(self):
        """The lodge reads the numbers in its statement, so no PDF is made for each one."""
        if self._get_capita_statements():
            return
        super()._attach_original_pdf_report()


class AccountMoveLine(models.Model):
    _inherit = "account.move.line"

    def _check_intercompany_product(self, dest_user, dest_company):
        """The product is of the superior body, and the copy does not carry it."""
        if self.move_id._get_capita_statements():
            return
        super()._check_intercompany_product(dest_user, dest_company)

    def _get_intercompany_taxes(self, vals):
        if self.move_id._get_capita_statements():
            return self.env["account.tax"]
        return super()._get_intercompany_taxes(vals)

    def _prepare_account_move_line(self, dest_move, dest_company):
        values = super()._prepare_account_move_line(dest_move, dest_company)
        statements = self.move_id._get_capita_statements()
        if statements:
            values.update(product_id=False, tax_ids=[(5,)])
            account = self._get_capita_account(statements, dest_company)
            if account:
                values["account_id"] = account.id
        return values

    def _get_capita_account(self, statements, company):
        """Where the lodge writes down what it collects for the superior body."""
        plans = self.env["fraternity.dues.plan"].sudo().search(
            [("company_id", "=", company.id), ("payee", "=", statements.issuer_id[:1].level), ("account_id", "!=", False)], limit=1
        )
        return plans.account_id

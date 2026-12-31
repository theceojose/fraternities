from odoo import models
from odoo.tools import SQL


class AccountBankStatementLine(models.Model):
    _inherit = "account.bank.statement.line"

    def _get_retrieve_partner_account_query(self):
        return self._only_visible_partners(super()._get_retrieve_partner_account_query())

    def _get_retrieve_partner_name_query(self):
        return self._only_visible_partners(super()._get_retrieve_partner_name_query())

    def _only_visible_partners(self, query):
        """The search of OCA goes in SQL over every contact without a company.

        The members have none, so a transfer could bring to one body the name
        of somebody who only belongs to another.
        """
        query.add_where(
            SQL(
                """EXISTS (
                    SELECT 1 FROM fraternity_partner_company_rel visible
                     WHERE visible.partner_id = %s AND visible.company_id = %s
                )""",
                SQL.identifier("res_partner", "id"),
                SQL.identifier(self._table, "company_id"),
            )
        )
        return query

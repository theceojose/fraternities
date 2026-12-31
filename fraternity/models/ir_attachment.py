from odoo import models
from odoo.fields import Domain
from odoo.tools import SQL


class IrAttachment(models.Model):
    """Files follow the access of their record, except on shared ones.

    Several bodies read a member, his contact and the superior body, so a file
    that one of them left there would be read by all.
    """

    _inherit = "ir.attachment"

    def _fraternity_shared_documents(self):
        """Model -> domain of the records whose files the user does not open."""
        return {
            "fraternity.member": Domain.TRUE,
            "res.partner": Domain("fraternity_member_ids", "!=", False),
            "fraternity.body": Domain("company_id", "not in", self.env.companies.ids),
        }

    def _inaccessible_comodel_records(self, model_and_ids, operation):
        yield from super()._inaccessible_comodel_records(model_and_ids, operation)
        if self.env.su:
            return
        for model, domain in self._fraternity_shared_documents().items():
            ids = [id_ for id_ in model_and_ids.get(model, ()) if id_]
            if ids:
                # sudo: only to know which ones are closed.
                records = self.env[model].sudo().with_context(active_test=False).search(domain & Domain("id", "in", ids))
                yield from ((model, id_) for id_ in records.ids)

    def _search(self, domain, offset=0, limit=None, order=None, *, active_test=True, bypass_access=False):
        query = super()._search(domain, offset, limit, order, active_test=active_test, bypass_access=bypass_access)
        if self.env.su or bypass_access or query.is_empty():
            return query
        for model, shared in self._fraternity_shared_documents().items():
            records = self.env[model].sudo().with_context(active_test=False)._search(shared)
            query.add_where(
                SQL(
                    "(%s = %s AND %s IN %s) IS NOT TRUE",
                    SQL.identifier(self._table, "res_model"),
                    model,
                    SQL.identifier(self._table, "res_id"),
                    records.subselect(),
                )
            )
        return query

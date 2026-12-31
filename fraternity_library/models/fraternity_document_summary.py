from odoo import fields, models, tools


class FraternityDocumentSummary(models.Model):
    """Numbers of each body that a document was addressed to.

    The publisher does not read the receipts of other companies, because they
    name their members. This view counts them without the names, and its own
    record rule says who reads the numbers.
    """

    _name = "fraternity.document.summary"
    _description = "Document Receipts by Body"
    _auto = False
    _order = "document_id desc, body_id"
    _depends = {
        "fraternity.document.receipt": [
            "document_id", "body_id", "company_id", "membership_id", "blocked", "state", "ack_date",
        ],
    }

    document_id = fields.Many2one("fraternity.document", readonly=True)
    body_id = fields.Many2one("fraternity.body", readonly=True)
    company_id = fields.Many2one("res.company", readonly=True)
    reached_count = fields.Integer(string="Members", readonly=True)
    pending_count = fields.Integer(string="Not Delivered", readonly=True)
    delivered_count = fields.Integer(string="Delivered by Hand", readonly=True)
    read_count = fields.Integer(string="Read", readonly=True)
    ack_count = fields.Integer(string="Acknowledged", readonly=True)
    body_acknowledged = fields.Boolean(string="The Body Acknowledged", readonly=True)
    body_ack_date = fields.Datetime(string="Acknowledged On", readonly=True)

    def init(self):
        tools.drop_view_if_exists(self.env.cr, self._table)
        self.env.cr.execute(
            """
            CREATE VIEW fraternity_document_summary AS
            SELECT MIN(id) AS id,
                   document_id,
                   body_id,
                   company_id,
                   COUNT(membership_id) AS reached_count,
                   COUNT(membership_id) FILTER (WHERE state = 'pending') AS pending_count,
                   COUNT(membership_id) FILTER (WHERE state = 'delivered') AS delivered_count,
                   COUNT(membership_id) FILTER (WHERE state IN ('read', 'acknowledged')) AS read_count,
                   COUNT(membership_id) FILTER (WHERE state = 'acknowledged') AS ack_count,
                   BOOL_OR(membership_id IS NULL AND state = 'acknowledged') AS body_acknowledged,
                   MAX(ack_date) FILTER (WHERE membership_id IS NULL) AS body_ack_date
              FROM fraternity_document_receipt
             WHERE blocked IS NOT TRUE
             GROUP BY document_id, body_id, company_id
            """
        )

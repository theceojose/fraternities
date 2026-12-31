from odoo import fields, models


class FraternityDocumentCategory(models.Model):
    _name = "fraternity.document.category"
    _description = "Document Category"
    _order = "sequence, name"

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)

from odoo import fields, models


class CertificateKey(models.Model):
    _inherit = "certificate.key"

    fraternity_exchange = fields.Boolean(
        string="Key of a Connection", readonly=True, help="A record rule hides it from everybody, administrators included."
    )

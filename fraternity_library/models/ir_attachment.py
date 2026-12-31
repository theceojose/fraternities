from odoo import _, api, models
from odoo.exceptions import ValidationError

LIBRARY_MODEL = "fraternity.document"


class IrAttachment(models.Model):
    _inherit = "ir.attachment"

    @api.constrains("public", "access_token", "res_model")
    def _check_library_private(self):
        """The file of a document is opened with the permission of the document."""
        for attachment in self.sudo():
            if attachment.res_model == LIBRARY_MODEL and (attachment.public or attachment.access_token):
                raise ValidationError(_("The file of a document cannot be public nor have a link that opens it."))


class IrBinary(models.AbstractModel):
    _inherit = "ir.binary"

    def _find_record(self, xmlid=None, res_model="ir.attachment", res_id=None, access_token=None, field=None):
        """No token opens the file of a document.

        Odoo gives whoever reads a file a signed link that also works for
        others, and that link could be forwarded.
        """
        if access_token:
            record = self.env.ref(xmlid, raise_if_not_found=False) if xmlid else None
            if not xmlid and res_model == "ir.attachment" and res_id:
                record = self.env["ir.attachment"].browse(int(res_id))
            if record and record._name == "ir.attachment" and record.sudo().exists().res_model == LIBRARY_MODEL:
                access_token = None
        return super()._find_record(xmlid=xmlid, res_model=res_model, res_id=res_id, access_token=access_token, field=field)

from odoo import _, api, models

from odoo.addons.fraternity_return.models.exchange_document import field


class FraternityExchangeRegistry(models.AbstractModel):
    _inherit = "fraternity.exchange.registry"

    @api.model
    def _get_types(self):
        File = self.env["fraternity.peer.file"]
        types = super()._get_types()
        types.update(
            {
                "copy": {
                    "label": _("Consultation copy, each night"),
                    "direction": "up",
                    "model": "fraternity.peer.snapshot",
                    "reader": "_from_payload",
                    "fields": self.env["fraternity.peer.snapshot"]._exchange_fields(),
                },
                "file.request": {
                    "label": _("Minutes or file asked for"),
                    "direction": "down",
                    "model": "fraternity.peer.file",
                    "reader": "_from_payload",
                    "fields": File._exchange_fields(),
                },
                "file.answer": {
                    "label": _("Minutes or file, only if they are asked for and the body sends them"),
                    "direction": "up",
                    "model": "fraternity.peer.file",
                    "reader": "_from_answer",
                    "fields": File._exchange_answer_fields(),
                },
                "invoice": {
                    "label": _("Capitation"),
                    "direction": "down",
                    "model": "fraternity.peer.invoice",
                    "reader": "_from_payload",
                    "fields": self.env["fraternity.peer.invoice"]._exchange_fields(),
                },
                "register": {
                    "label": _("Numbers and standing in the register"),
                    "direction": "down",
                    "model": "fraternity.return",
                    "reader": "_from_register",
                    "fields": {
                        "members": field(
                            _("Members"),
                            "list",
                            required=True,
                            fields={
                                "membership_uuid": field(_("Identifier of the membership"), "uuid", required=True),
                                "number": field(_("Member number")),
                                "standing": field(_("Standing in the order"), "code", required=True, choices=["active", "restricted", "deceased"]),
                            },
                        ),
                    },
                },
            }
        )
        types.update(self.env["fraternity.exchange.library"]._get_types())
        return types

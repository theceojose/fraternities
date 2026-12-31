import uuid

from odoo import _, api, fields, models
from odoo.exceptions import AccessError


class FraternityUuidMixin(models.AbstractModel):
    """Identifier that never changes, to import twice and to exchange data."""

    _name = "fraternity.uuid.mixin"
    _description = "Fraternity: stable identifier"

    uuid = fields.Char(
        string="Unique Identifier",
        default=lambda self: str(uuid.uuid4()),
        required=True,
        copy=False,
        readonly=True,
        index=True,
    )

    _uuid_uniq = models.Constraint("UNIQUE(uuid)", "This identifier is already in use.")

    @api.model_create_multi
    def create(self, vals_list):
        """Nobody chooses it: the methods that bring a record from another system do."""
        if not self.env.su and any("uuid" in vals for vals in vals_list):
            raise AccessError(_("The unique identifier of a record cannot be changed."))
        # Neither through a default, which would be the same for all of them.
        return super().create([{"uuid": str(uuid.uuid4()), **vals} for vals in vals_list])

    def write(self, vals):
        if "uuid" in vals and not self.env.su:
            raise AccessError(_("The unique identifier of a record cannot be changed."))
        return super().write(vals)


class FraternityBlockMixin(models.AbstractModel):
    """Blocked data is kept, but nobody reads it, until it is destroyed.

    The record rules of each model hide blocked records from every user, the
    Grand Lodge included.
    """

    _name = "fraternity.block.mixin"
    _description = "Fraternity: blocking before erasure"

    blocked = fields.Boolean(copy=False, readonly=True, index=True)
    purge_date = fields.Date(copy=False, readonly=True, help="Day on which the blocked data is destroyed.")

    def _check_protected_fields(self, vals, protected):
        """Fields that only the model's own methods may change."""
        if not self.env.su:
            touched = protected & vals.keys()
            if touched:
                raise AccessError(
                    _(
                        "These fields only change through a recorded movement: %s",
                        ", ".join(self._fields[name].get_description(self.env)["string"] for name in sorted(touched)),
                    )
                )

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            self._check_protected_fields(vals, {"blocked", "purge_date"})
        return super().create(self._with_protected_defaults(vals_list, {"blocked", "purge_date"}))

    def write(self, vals):
        self._check_protected_fields(vals, {"blocked", "purge_date"})
        return super().write(vals)

    @api.model
    def _hide_messages(self, records):
        """Hide what was written on records that are now blocked.

        Who wrote or received a message reads it whatever the access to its
        record, so the record rule of the record is not enough.
        """
        documents = [("model", "=", records._name), ("res_id", "in", records.ids)]
        self.env["mail.message"].sudo().search(documents).write({"fraternity_blocked": True})
        self.env["mail.activity"].sudo().with_context(active_test=False).search(
            [("res_model", "=", records._name), ("res_id", "in", records.ids)]
        ).unlink()


class FraternityReservedName(models.AbstractModel):
    """Catalogue whose names are taken out of the emails."""

    _name = "fraternity.reserved.name.mixin"
    _description = "Fraternity: name that no email carries"

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        self.env.registry.clear_cache()
        return records

    def write(self, vals):
        result = super().write(vals)
        if "name" in vals:
            self.env.registry.clear_cache()
        return result

    def update_field_translations(self, field_name, translations, source_lang=""):
        self.env.registry.clear_cache()
        return super().update_field_translations(field_name, translations, source_lang=source_lang)

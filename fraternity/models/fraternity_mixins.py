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
        return super().create(vals_list)

    def write(self, vals):
        self._check_protected_fields(vals, {"blocked", "purge_date"})
        return super().write(vals)

"""What the record rules alone do not stop.

Odoo shows the display name of a many2one with superuser rights, and computes
related fields the same way. So whoever may write the *number* of a record of
another body in one of his own fields reads its name, and in a form (onchange)
also whatever hangs from it. Numbers are consecutive: that is the whole roll.
"""

import json

from odoo import _, api, models, tools
from odoo.exceptions import AccessError
from odoo.fields import Command, Domain

# Models whose records say who belongs to a body, besides ``fraternity.*``.
# A module that brings others into the application adds them here.
REFERENCE_MODELS = {"res.partner", "res.users", "res.company", "ir.attachment"}
# Records that several bodies share: who touched them says which other body.
SHARED_MODELS = {"fraternity.member", "fraternity.standing", "fraternity.membership", "res.partner", "res.users"}


class Base(models.AbstractModel):
    _inherit = "base"

    @api.model
    @tools.ormcache("self._name")
    def _fraternity_reference_fields(self):
        """Fields that point to a person or a body -> model."""
        return {
            name: field.comodel_name
            for name, field in self._fields.items()
            if field.relational
            and (field.comodel_name in REFERENCE_MODELS or field.comodel_name.startswith("fraternity."))
        }

    @api.model
    @tools.ormcache("self._name")
    def _fraternity_computed_fields(self):
        """Stored results. Odoo lets a user write them, the company included."""
        return frozenset(
            name
            for name, field in self._fields.items()
            if (self._name.startswith("fraternity.") or name.startswith("fraternity_"))
            and field.compute
            and field.readonly
            and not field.inverse
        )

    def _fraternity_check_vals(self, vals_list):
        """Whoever writes a reference must be able to read it.

        The superuser is not checked, so methods that have already checked the
        access work across bodies. Values that the record had are accepted.
        """
        if self.env.su:
            return
        computed = self._fraternity_computed_fields()
        if computed and any(not computed.isdisjoint(vals) for vals in vals_list):
            raise AccessError(_("A calculated field cannot be written."))
        self._fraternity_check_references(vals_list)

    def _fraternity_check_references(self, vals_list):
        references = self._fraternity_reference_fields()
        wanted = {}
        for vals in vals_list:
            for name in references.keys() & vals.keys():
                ids = self._fraternity_ids_in(vals[name])
                if ids:
                    current = [set(record[name]._ids) for record in self.sudo()]
                    ids = {id_ for id_ in ids if not current or any(id_ not in had for had in current)}
                    wanted.setdefault(references[name], set()).update(ids)
        for model, ids in wanted.items():
            records = self.env[model].browse(ids)
            if ids and len(records.with_context(active_test=False)._fraternity_readable()) != len(ids):
                # The same words whether it exists or not.
                raise AccessError(_("The record chosen does not exist or belongs to another body."))

    def _fraternity_readable(self):
        """The records of ``self`` that the user can read."""
        if self._name == "res.users" and self._ids == (self.env.uid,):
            return self
        return self.exists()._filtered_access("read")

    @api.model
    def _fraternity_ids_in(self, value):
        """Existing ids in the value of a many2one or in x2many commands."""
        if not value or isinstance(value, bool):
            return set()
        if isinstance(value, models.BaseModel):
            return {id_ for id_ in value._ids if isinstance(id_, int)}
        if isinstance(value, int):
            return {value}
        if isinstance(value, dict):  # many2one as the web client reads it
            return self._fraternity_ids_in(value.get("id"))
        ids = set()
        if isinstance(value, (list, tuple)):
            if len(value) == 2 and isinstance(value[0], int) and isinstance(value[1], str):
                return {value[0]}  # many2one as (id, name)
            for item in value:
                if isinstance(item, bool):
                    continue
                if isinstance(item, int):
                    ids.add(item)
                elif isinstance(item, (list, tuple)) and len(item) > 1:
                    if item[0] == Command.SET:
                        ids.update(id_ for id_ in (item[2] if len(item) > 2 else ()) if isinstance(id_, int))
                    elif item[0] in (Command.LINK, Command.UPDATE) and isinstance(item[1], int):
                        ids.add(item[1])
        return ids

    @api.model
    def default_get(self, fields):
        # Defaults come from the context or from "Set as default": both are typed by the user.
        defaults = super().default_get(fields)
        if not self.env.su:
            for name in self._fraternity_computed_fields() & defaults.keys():
                del defaults[name]
            self.browse()._fraternity_check_references([defaults])
        return defaults

    @api.model_create_multi
    def create(self, vals_list):
        self.browse()._fraternity_check_vals(vals_list)
        return super().create(vals_list)

    def write(self, vals):
        self._fraternity_check_vals([vals])
        return super().write(vals)

    def onchange(self, values, field_names, fields_spec):
        self._fraternity_check_onchange(values)
        return super().onchange(values, field_names, fields_spec)

    def _fraternity_check_onchange(self, values):
        if self.env.su:
            return
        self._fraternity_check_references([values])
        for name, value in values.items():
            field = self._fields.get(name)
            if field and field.type in ("one2many", "many2many") and isinstance(value, (list, tuple)):
                lines = self.env[field.comodel_name]
                for command in value:
                    if isinstance(command, (list, tuple)) and len(command) > 2 and isinstance(command[2], dict):
                        line = lines.browse(command[1]) if command[0] == Command.UPDATE else lines
                        line._fraternity_check_onchange(command[2])

    @api.model
    def _has_field_access(self, field, operation):
        """Who created or changed a shared record names the other body."""
        if (
            field.name in ("create_uid", "write_uid")
            and self._name in SHARED_MODELS
            and not self.env.su
            and not self.env.user.has_group("base.group_system")
        ):
            return False
        return super()._has_field_access(field, operation)

    @api.model
    def _with_protected_defaults(self, vals_list, protected):
        """Values of ``create`` with the protected fields set to their default.

        The default of a field also comes from the context and from "Set as
        default", so not having it among the values does not mean that nobody
        chose it.
        """
        defaults = {
            name: self._fields[name].default(self) if self._fields[name].default else False
            for name in protected
            # Odoo itself refuses a default for the others.
            if self._has_field_access(self._fields[name], "write")
        }
        return [{**defaults, **vals} for vals in vals_list]


class IrDefault(models.Model):
    _inherit = "ir.default"

    @api.model_create_multi
    def create(self, vals_list):
        defaults = super().create(vals_list)
        defaults._fraternity_check_value()
        return defaults

    def write(self, vals):
        result = super().write(vals)
        self._fraternity_check_value()
        return result

    def _fraternity_check_value(self):
        """A default may choose records, and not create them.

        Defaults of a user also apply where a method of these modules works as
        the superuser: a contact "by default with a child contact that has a
        user" made an administrator of whoever added a member.
        """
        if self.env.su or self.env.user.has_group("base.group_system"):
            return
        for default in self:
            # sudo: a user does not read the description of the fields.
            field = default.sudo().field_id
            if field.ttype not in ("one2many", "many2many"):
                continue
            value = json.loads(default.json_value)
            commands = value if isinstance(value, list) else [value]
            if any(isinstance(part, dict) for command in commands for part in (command if isinstance(command, list) else [command])):
                raise AccessError(_("A default value cannot create other records."))


class IrRule(models.Model):
    _inherit = "ir.rule"

    def _compute_domain(self, model_name, mode="read"):
        """Everybody reads only the forms that he opened himself.

        Odoo keeps them for an hour and does not separate them by user, so a
        secretary read what the one of another body had typed.
        """
        domain = super()._compute_domain(model_name, mode)
        if self.env[model_name].is_transient() and not self.env.su:
            domain &= Domain("create_uid", "=", self.env.uid)
        return domain

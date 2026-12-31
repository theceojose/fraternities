from odoo import fields, models

# Tags, templates, stages and questions of the event application have neither
# a company nor a meeting. Whoever creates one leaves the company here and the
# record rules hide it from the others; what the modules load is for everybody.


def _owner(self):
    return False if self.env.su else self.env.company


def _owner_field():
    return fields.Many2one(
        "res.company",
        string="Created For",
        default=_owner,
        copy=False,
        index=True,
        ondelete="cascade",
        groups="base.group_system",
        help="Empty: every company sees it.",
    )


class EventType(models.Model):
    _inherit = "event.type"

    fraternity_company_id = _owner_field()


class EventStage(models.Model):
    _inherit = "event.stage"

    fraternity_company_id = _owner_field()


class EventTagCategory(models.Model):
    _inherit = "event.tag.category"

    fraternity_company_id = _owner_field()


class EventTag(models.Model):
    _inherit = "event.tag"

    fraternity_company_id = _owner_field()


class EventQuestion(models.Model):
    _inherit = "event.question"

    fraternity_company_id = _owner_field()

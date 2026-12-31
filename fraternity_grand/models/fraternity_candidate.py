from odoo import _, models
from odoo.exceptions import UserError


class FraternityCandidate(models.Model):
    _name = "fraternity.candidate"
    _inherit = ["fraternity.candidate", "fraternity.supervised.mixin"]

    _supervised_subject = "candidates"


class FraternityCandidateReport(models.Model):
    _name = "fraternity.candidate.report"
    _inherit = ["fraternity.candidate.report", "fraternity.supervised.mixin"]

    _supervised_subject = "candidates"

    def _get_supervised_records(self):
        return self.candidate_id

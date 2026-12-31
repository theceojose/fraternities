from odoo.exceptions import AccessError
from odoo.tests import tagged

from .common import CANARY, FraternityCommon


@tagged("post_install", "-at_install")
class TestAccessError(FraternityCommon):
    def test_error_does_not_name_the_hidden_record(self):
        """Developer mode adds the name of the record to the message."""
        membership = self._membership(self.master_b, self.lodge_b)
        with self.debug_mode():
            for record in (membership, self.master_b, self.master_b.partner_id):
                self.env.invalidate_all()
                with self.assertRaises(AccessError) as caught:
                    self._as(record, self.user_secretary_a).read(["display_name"])
                self.assertNotIn(CANARY.lower(), str(caught.exception).lower())

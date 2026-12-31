from odoo.tests import tagged

from odoo.addons.fraternity.tests.common import CANARY_FACTORIES
from odoo.addons.fraternity.tests.test_leaks import LeakMixin

from .common import FraternityAccountCommon


@tagged("post_install", "-at_install", "fraternity_leaks")
class TestAccountLeaks(LeakMixin, FraternityAccountCommon):
    """The same walk as in the base, with a treasurer in each lodge."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        for factory in CANARY_FACTORIES:
            factory(cls)
        cls.env.flush_all()
        cls.env.invalidate_all()

    def test_canary_is_found_by_its_own_treasurer(self):
        leaks = self._find_leaks(self.user_treasurer_b)
        for model in ("account.move", "account.move.line", "account.journal", "account.payment", "fraternity.dues.plan", "fraternity.charity.entry"):
            self.assertTrue([leak for leak in leaks if leak.startswith(model)], model)

    def test_treasurer(self):
        leaks = self._find_leaks(self.user_treasurer_a)
        self.assertFalse(leaks, "\n".join(leaks))

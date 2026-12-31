from dateutil.relativedelta import relativedelta

from odoo.tests import tagged

from .common import FraternityEventCommon


@tagged("post_install", "-at_install")
class TestAttendance(FraternityEventCommon):
    def _rate(self, member, months=12, body=None):
        membership = self._membership(member, body or self.lodge_a)
        return membership._get_attendance(self.today - relativedelta(months=months), self.today)

    def test_only_what_counts(self):
        everybody = self.master_a | self.novice_a
        self._hold(self._meeting(-40), everybody)
        self._hold(self._meeting(-30), self.master_a)
        # None of these counts for the first degree.
        self._hold(self._meeting(-20, parts=[("Work", self.degree_3)]), self.master_a)
        self._hold(self._meeting(-15, meeting_type_id=self.rite_type.id), self.master_a)
        self._meeting(-10).action_prepare_list()  # never closed
        self._meeting(-9).action_cancel_meeting()
        self._hold(self._meeting(-8, body=self.lodge_b), self.master_b)
        self.assertEqual(self._rate(self.novice_a), {"meetings": 2, "attended": 1, "excused": 0, "rate": 50})
        self.assertEqual(self._rate(self.master_a), {"meetings": 3, "attended": 3, "excused": 0, "rate": 100})
        membership = self._as(self._membership(self.novice_a, self.lodge_a), self.user_treasurer_a)
        self.assertEqual((membership.attendance_rate, membership.last_attendance), (50, self.today - relativedelta(days=40)))

    def test_only_while_active(self):
        membership = self._membership(self.novice_a, self.lodge_a)
        self._hold(self._meeting(-60), self.master_a | self.novice_a)
        self._hold(self._meeting(-40), self.master_a)
        self._hold(self._meeting(-10), self.master_a | self.novice_a)
        self.assertEqual(self._rate(self.novice_a)["rate"], 67)
        self._move(membership, "fraternity.movement_type_leave", day=self.today - relativedelta(days=50))
        self._move(membership, "fraternity.movement_type_return", day=self.today - relativedelta(days=20))
        self.assertEqual(self._rate(self.novice_a), {"meetings": 2, "attended": 2, "excused": 0, "rate": 100})

    def test_suspended_by_another_lodge(self):
        """He could not attend here either."""
        self._hold(self._meeting(-10), self.master_a)
        self.assertEqual(self._rate(self.purser_a)["meetings"], 1)
        self._move(
            self._membership(self.purser_a, self.lodge_b), "fraternity.movement_type_suspension", day=self.today - relativedelta(days=20), reason="x"
        )
        self.assertEqual(self._rate(self.purser_a)["meetings"], 0)

    def test_degree_of_that_day(self):
        """Meetings of a degree count from the day he received it."""
        self._hold(self._meeting(-30, parts=[("Work", self.degree_2)]), self.master_a)
        self._hold(self._meeting(-10, parts=[("Work", self.degree_2)]), self.master_a)
        self._give_degree(self.novice_a, self.lodge_a, self.degree_2, self.today - relativedelta(days=20))
        self.assertEqual(self._rate(self.novice_a)["meetings"], 1)

    def test_requirement_of_a_degree(self):
        self.degree_2.rule_ids.write({"min_attendance": 60, "min_months": 0})
        received = self.novice_a.award_ids.date
        wizard = {"membership_id": self._membership(self.novice_a, self.lodge_a).id, "degree_id": self.degree_2.id}
        award = self.env["fraternity.degree.award"].create(wizard)
        self.assertIsNone(award._get_attendance_rate(received), "Without meetings nobody knows")
        self.assertFalse(award.unmet_requirements)
        self._hold(self._meeting(-40), self.master_a | self.novice_a)
        self._hold(self._meeting(-30), self.master_a)
        self.env.invalidate_all()
        self.assertEqual(award._get_attendance_rate(received), 50)
        self.assertIn("50", award.unmet_requirements)
        self.assertEqual(award._get_attendance_rate(self.today - relativedelta(days=35)), 0, "Since the previous degree")

    def _tasks(self, member):
        self.env["fraternity.membership"]._cron_daily()
        return self._membership(member, self.lodge_a).activity_ids

    def test_absence_leaves_a_task(self):
        self._hold(self._meeting(self._months_ago(8)), self.master_a | self.novice_a)
        self._hold(self._meeting(self._months_ago(4)), self.master_a)
        self.assertEqual(self.grand.absence_months, 6)
        task = self._tasks(self.novice_a)
        self.assertEqual(task.user_id, self.user_secretary_a)
        self.assertEqual(self._membership(self.novice_a, self.lodge_a).state, "active", "Never by itself")
        self.assertFalse(self._tasks(self.master_a))
        self.assertEqual(len(self._tasks(self.novice_a)), 1)
        task.action_done()
        self.assertFalse(self._tasks(self.novice_a), "It does not come back the next day")

    def test_absence_waits(self):
        """Months without meetings, or before the system, are not absences."""
        self._hold(self._meeting(self._months_ago(8)), self.master_a | self.novice_a)
        self.assertFalse(self._tasks(self.novice_a), "There has been no other meeting")
        self._hold(self._meeting(self._months_ago(2)), self.master_a)
        self.grand.absence_months = 0
        self.assertFalse(self._tasks(self.novice_a), "Switched off")
        self.grand.absence_months = 9
        self.assertFalse(self._tasks(self.novice_a))
        self.grand.absence_months = 6
        self.assertTrue(self._tasks(self.novice_a))

    def test_absence_before_the_system(self):
        self._hold(self._meeting(self._months_ago(3)), self.master_a)
        self.assertFalse(self._tasks(self.novice_a))

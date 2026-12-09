from django.test import TestCase
from django.urls import reverse

from attendance.models import Attendance
from coredata.models import CourseOffering, Member
from courselib.testing import TEST_COURSE_SLUG, Client, test_views
from grades.models import NumericActivity, NumericGrade


class AttendanceTest(TestCase):
    fixtures = ["basedata", "coredata"]

    def setUp(self):
        self.offering = CourseOffering.objects.get(slug=TEST_COURSE_SLUG)
        self.offering.set_attendance(True)
        self.offering.save()

        self.s1, self.s2 = Member.objects.filter(offering=self.offering, role="STUD")[
            0:2
        ]
        self.inst = Member.objects.filter(offering=self.offering, role="INST")[0]
        self.a1 = NumericActivity.objects.get(offering=self.offering, slug="a1")
        self.a1.set_attendance("THIS")
        self.a1.save()
        self.a2 = NumericActivity.objects.get(offering=self.offering, slug="a2")
        self.a3 = NumericActivity.objects.get(offering=self.offering, slug="exam")

    def _insert_attendances(self):
        Attendance(
            activity=self.a1, student=self.s1, status="YES", marker=self.inst
        ).save()
        Attendance(
            activity=self.a1, student=self.s2, status="YES", marker=self.inst
        ).save()
        Attendance(
            activity=self.a2, student=self.s1, status="YES", marker=self.inst
        ).save()
        Attendance(
            activity=self.a2, student=self.s2, status="YES", marker=self.inst
        ).save()
        Attendance(
            activity=self.a3, student=self.s1, status="NO", marker=self.inst
        ).save()
        Attendance(
            activity=self.a3, student=self.s2, status="YES", marker=self.inst
        ).save()

    def test_pages(self):
        c = Client()
        c.login_user("ggbaker")
        self._insert_attendances()

        test_views(
            self,
            c,
            "offering:attendance:",
            ["take"],
            {"course_slug": TEST_COURSE_SLUG, "activity_slug": "a1"},
        )
        test_views(
            self,
            c,
            "offering:",
            ["attendance"],
            {"course_slug": TEST_COURSE_SLUG},
        )

        # check partial render for htmx
        url = reverse(
            "offering:attendance:set",
            kwargs={
                "course_slug": TEST_COURSE_SLUG,
                "activity_slug": self.a1.slug,
                "userid": self.s1.person.userid,
            },
        )
        resp = c.get(url)
        self.assertEqual(resp.status_code, 405)

        # make sure the attendance value changes with a correct POST
        a = Attendance.objects.get(activity=self.a1, student=self.s1)
        self.assertEqual(a.status, "YES")
        resp = c.post(url, data={"status": "NO"})
        self.assertEqual(resp.status_code, 200)
        a = Attendance.objects.get(activity=self.a1, student=self.s1)
        self.assertEqual(a.status, "NO")
        content = resp.content.decode("utf-8")
        self.assertTrue(content.startswith("<div"))

        # check CSV export
        url = reverse(
            "offering:export_attendance", kwargs={"course_slug": TEST_COURSE_SLUG}
        )
        resp = c.get(url)
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.headers["Content-Type"].startswith("text/csv"))

    def test_grade_propogation(self):
        """
        Test the logic for attendance -> grades where configured.
        """
        # Assuming the marking is empty...
        self.assertEqual(NumericGrade.objects.filter(member=self.s1).count(), 0)
        self.assertEqual(NumericGrade.objects.filter(member=self.s2).count(), 0)

        # s1 gets some history to make sure it's replaced
        NumericGrade(activity=self.a1, member=self.s1, value=99, flag="GRAD").save(
            entered_by=self.inst.person
        )
        NumericGrade(activity=self.a2, member=self.s1, value=99, flag="GRAD").save(
            entered_by=self.inst.person
        )

        # take attendance
        self._insert_attendances()

        self.assertEqual(
            NumericGrade.objects.get(activity=self.a1, member=self.s1).value,
            self.a1.max_grade,
        )
        self.assertEqual(
            NumericGrade.objects.get(activity=self.a2, member=self.s1).value, 99
        )

        self.assertEqual(
            NumericGrade.objects.get(activity=self.a1, member=self.s2).value,
            self.a1.max_grade,
        )
        self.assertEqual(
            NumericGrade.objects.filter(activity=self.a2, member=self.s2).count(), 0
        )

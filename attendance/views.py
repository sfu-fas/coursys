import csv
import itertools
import json
from typing import Dict, List, Set, Tuple

from django.http import Http404, HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.template import loader
from django.views.decorators.http import require_POST

from attendance.models import Attendance
from coredata.models import CourseOffering, Member, Person
from courselib.auth import requires_course_staff_by_slug
from grades.models import Activity


@requires_course_staff_by_slug
def take(request: HttpRequest, course_slug: str, activity_slug: str) -> HttpResponse:
    """
    Main attendance-taking page.
    """
    offering = get_object_or_404(CourseOffering, slug=course_slug)
    if not offering.attendance():
        raise Http404()
    activity = get_object_or_404(
        Activity, offering=offering, slug=activity_slug, deleted=False
    )

    attendances = Attendance.objects.filter(activity=activity).select_related(
        "student__person"
    )
    attendance_dict = {a.student.person.userid: a for a in attendances}

    students = Member.objects.filter(offering=offering, role="STUD").select_related(
        "person"
    )
    student_data = [
        (
            s,
            attendance_dict.get(
                s.person.userid, Attendance(student=s, activity=activity)
            ),
        )
        for s in students
    ]

    context = {
        "offering": offering,
        "activity": activity,
        "student_data": student_data,
    }
    return render(request, "attendance/take.html", context)


@requires_course_staff_by_slug
@require_POST
def set_att(
    request: HttpRequest, course_slug: str, activity_slug: str, userid: str
) -> HttpResponse:
    """
    HTMX request from a present/absent button press. (hx-post request on the buttons)
    """
    offering = get_object_or_404(CourseOffering, slug=course_slug)
    if not offering.attendance():
        raise Http404()
    activity = get_object_or_404(
        Activity, offering=offering, slug=activity_slug, deleted=False
    )
    student = get_object_or_404(
        Member, offering=offering, person__userid=userid, role="STUD"
    )
    marker = get_object_or_404(
        Member,
        offering=offering,
        person__userid=request.user.username,
        role__in=["INST", "TA"],
    )

    try:
        a = Attendance.objects.get(student=student, activity=activity)
    except Attendance.DoesNotExist:
        a = Attendance(student=student, activity=activity)
    a.marker = marker
    a.status = "YES" if request.POST.get("status", "MISSING") == "YES" else "NO"
    a.save()

    context = {
        "offering": offering,
        "activity": activity,
        "userid": userid,
        "status": a.status,
    }
    response = render(request, "attendance/_buttons.html", context)
    word = "present" if a.status == "YES" else "absent"
    response["HX-Trigger"] = json.dumps(
        {"showSaved": f"Status saved: {student.person.name()} {word}."}
    )
    return response


@requires_course_staff_by_slug
def refresh(request: HttpRequest, course_slug: str, activity_slug: str) -> HttpResponse:
    """
    Contents for periodic attendance page refresh. (Handled by media/js/attendance.js attendance_update.)
    """
    offering = get_object_or_404(CourseOffering, slug=course_slug)
    if not offering.attendance():
        raise Http404()
    activity = get_object_or_404(
        Activity, offering=offering, slug=activity_slug, deleted=False
    )

    attendances = Attendance.objects.filter(activity=activity).select_related(
        "student__person"
    )
    attendance_dict = {a.student.person.userid: a for a in attendances}

    students = Member.objects.filter(offering=offering, role="STUD").select_related(
        "person"
    )
    student_data = (
        (
            s,
            attendance_dict.get(
                s.person.userid, Attendance(student=s, activity=activity, status="NO")
            ),
        )
        for s in students
    )
    htmx_data = {
        f"#buttons-{s.person.userid}": loader.render_to_string(
            "attendance/_buttons.html",
            {
                "offering": offering,
                "activity": activity,
                "userid": s.person.userid,
                "status": a.status,
            },
            request=request,
        )
        for s, a in student_data
    }

    return JsonResponse(htmx_data)


def _full_attendance_data(offering: CourseOffering):
    """
    Data for table of all attendance results in the course.

    Returns:
    - Activity query set
    - For each student: (Member, set of activity.ids where present)
    """
    activities = Activity.objects.filter(offering=offering, deleted=False)
    students = Member.objects.filter(offering=offering, role="STUD").select_related(
        "person"
    )
    attendances = Attendance.objects.filter(
        activity__offering=offering, status="YES"
    ).select_related("student", "activity")

    attendance_dict: Dict[Member, Set[int]] = {
        student: {a.activity_id for a in atts}
        for student, atts in itertools.groupby(attendances, key=lambda a: a.student)
    }
    student_data: List[Tuple[Member, Set[int]]] = [
        (s, attendance_dict.get(s, set())) for s in students
    ]
    return activities, student_data


@requires_course_staff_by_slug
def display_attendance(request: HttpRequest, course_slug: str) -> HttpResponse:
    """
    HTML table display of all attendance results.
    """
    offering = get_object_or_404(CourseOffering, slug=course_slug)
    if not offering.attendance():
        raise Http404()
    activities, student_data = _full_attendance_data(offering)

    context = {
        "offering": offering,
        "activities": activities,
        "student_data": student_data,
    }
    return render(request, "attendance/display_attendance.html", context)


@requires_course_staff_by_slug
def export_attendance(request: HttpRequest, course_slug: str) -> HttpResponse:
    """
    CSV of all attendance results.
    """
    offering = get_object_or_404(CourseOffering, slug=course_slug)
    if not offering.attendance():
        raise Http404()
    activities, student_data = _full_attendance_data(offering)

    response = HttpResponse(content_type="text/csv;charset=utf-8")
    response["Content-Disposition"] = 'inline; filename="%s-attendance.csv"' % (
        course_slug
    )
    writer = csv.writer(response)
    row = ["Last name", "First name", Person.userid_header(), Person.emplid_header()]
    row.extend([a.short_name for a in activities])
    row.append("Total")
    writer.writerow(row)

    for student, attended in student_data:
        row = [
            student.person.last_name,
            student.person.first_name,
            student.person.userid,
            student.person.emplid,
        ]
        row.extend(["Y" if a.id in attended else "" for a in activities])
        row.append(len(attended))
        writer.writerow(row)

    return response

"""
Department Chairman Panel (বিভাগীয় চেয়ারম্যান প্যানেল).

Dedicated executive portal for Department Chairmen at JSTU:
- Certificate Withdrawal application review, departmental clearance & digital signature endorsements
- Department faculty & student directory overview
- Chairman official digital signature & seal profile management
"""

from collections import OrderedDict
from decimal import Decimal
from functools import wraps
from django.contrib import messages
from django.contrib.auth import logout
from django.core.files.base import ContentFile
from django.db.models import Q, Count
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from academics.models import (Course, CourseOffer, Department, Enrollment,
                              FormFillup, AdmitCard, Marks, Student, Teacher)
from accounts.models import AuditLog, Role, User
from portal.models import CertificateApplication, Notice


def chairman_required(view):
    """
    Ensures the user is authorized as a Department Chairman.
    Accepts Role.CHAIRMAN or a Teacher with is_chairman=True.
    """
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        is_chairman_user = (
            request.user.role == Role.CHAIRMAN
            or (hasattr(request.user, "teacher") and request.user.teacher.is_chairman)
        )
        if not is_chairman_user:
            messages.error(request, "এই প্যানেলটি শুধুমাত্র বিভাগীয় চেয়ারম্যান মহোদয়ের জন্য সংরক্ষিত।")
            return redirect("accounts:gate")

        teacher = Teacher.objects.filter(user=request.user).select_related("department").first()
        if teacher is None:
            logout(request)
            messages.error(request, "চেয়ারম্যান অ্যাকাউন্টের সাথে কোনো শিক্ষক বা বিভাগীয় রেকর্ড যুক্ত নেই। আইসিটি সেলে যোগাযোগ করুন।")
            return redirect("accounts:gate")

        return view(request, teacher, *args, **kwargs)

    return wrapper


def shell(teacher, active, **extra):
    """Context wrapper for the Chairman Panel layout."""
    dept = teacher.department
    dept_apps = CertificateApplication.objects.filter(student__program__department=dept)
    pending_apps_count = dept_apps.filter(
        dept_clearance_status=CertificateApplication.ClearanceStatus.PENDING
    ).count()
    approved_apps_count = dept_apps.filter(
        dept_clearance_status=CertificateApplication.ClearanceStatus.APPROVED
    ).count()
    total_apps_count = dept_apps.count()

    # Form fill-up approvals waiting for Chairman recommendation
    pending_exam_approvals_count = FormFillup.objects.filter(
        student__program__department=dept,
        provost_status="APPROVED",
        chairman_status="PENDING",
    ).count()

    context = {
        "teacher": teacher,
        "department": dept,
        "active": active,
        "pending_apps_count": pending_apps_count,
        "approved_apps_count": approved_apps_count,
        "total_apps_count": total_apps_count,
        "pending_exam_approvals_count": pending_exam_approvals_count,
    }
    context.update(extra)
    return context


# --------------------------------------------------------------------------
# Dashboard
# --------------------------------------------------------------------------
@chairman_required
def dashboard(request, teacher):
    dept = teacher.department
    dept_apps = CertificateApplication.objects.filter(
        student__program__department=dept
    ).select_related("student__user", "student__program").order_by("-applied_at")

    recent_apps = dept_apps[:6]
    total_students = Student.objects.filter(program__department=dept).count()
    total_faculty = Teacher.objects.filter(department=dept).count()

    recent_notices = Notice.objects.filter(
        is_published=True, audience__in=["ALL", "TEACHER"]
    )[:4]

    return render(request, "chairmanpanel/dashboard.html", shell(
        teacher, "dashboard",
        recent_apps=recent_apps,
        total_students=total_students,
        total_faculty=total_faculty,
        recent_notices=recent_notices,
    ))


# --------------------------------------------------------------------------
# Certificate Withdrawal Applications Clearance Queue
# --------------------------------------------------------------------------
@chairman_required
def applications(request, teacher):
    dept = teacher.department
    apps = CertificateApplication.objects.filter(
        student__program__department=dept
    ).select_related("student__user", "student__program").order_by("-applied_at")

    status_filter = request.GET.get("status", "")
    if status_filter:
        if status_filter == "PENDING":
            apps = apps.filter(dept_clearance_status=CertificateApplication.ClearanceStatus.PENDING)
        elif status_filter == "APPROVED":
            apps = apps.filter(dept_clearance_status=CertificateApplication.ClearanceStatus.APPROVED)
        elif status_filter == "REJECTED":
            apps = apps.filter(dept_clearance_status=CertificateApplication.ClearanceStatus.REJECTED)

    query = request.GET.get("q", "").strip()
    if query:
        apps = apps.filter(
            Q(tracking_no__icontains=query) |
            Q(name_bn__icontains=query) |
            Q(name_en__icontains=query) |
            Q(student_reg_id__icontains=query) |
            Q(mobile_no__icontains=query)
        )

    if request.method == "POST":
        action = request.POST.get("action")
        app_id = request.POST.get("app_id")
        app = get_object_or_404(CertificateApplication, pk=app_id, student__program__department=dept)

        if action == "approve":
            sig_file = request.FILES.get("chairman_signature")
            if sig_file:
                app.chairman_signature = sig_file
                if not teacher.signature:
                    teacher.signature = sig_file
                    teacher.save(update_fields=["signature"])
            elif teacher.signature:
                app.chairman_signature = teacher.signature

            rec_text = request.POST.get("dept_recommendation_text", "").strip()
            if rec_text:
                app.dept_recommendation_text = rec_text

            remarks = request.POST.get("dept_remarks", "").strip() or "বিভাগে কোনো দেনা-পাওনা নেই এবং প্রদত্ত তথ্যাবলী সঠিক।"
            app.dept_remarks = remarks
            app.dept_clearance_status = CertificateApplication.ClearanceStatus.APPROVED
            app.dept_cleared_by = request.user
            app.dept_cleared_at = timezone.now()
            app.status = CertificateApplication.OverallStatus.SUBMITTED
            app.save()

            AuditLog.record(request, AuditLog.Action.APPROVE, "CertificateApplication",
                            f"Chairman {teacher.user.display_name} approved & signed {app.tracking_no}")
            messages.success(request, f"{app.tracking_no} - আবেদনটিতে ডিজিটাল স্বাক্ষর যোগ করে সফলভাবে অনুমোদন ও সুপারিশ করা হয়েছে।")
            return redirect("chairmanpanel:applications")

        elif action == "reject":
            remarks = request.POST.get("dept_remarks", "").strip() or "বিভাগে দেনা-পাওনা বা একাডেমিক আপত্তি রয়েছে।"
            app.dept_remarks = remarks
            app.dept_clearance_status = CertificateApplication.ClearanceStatus.REJECTED
            app.dept_cleared_by = request.user
            app.dept_cleared_at = timezone.now()
            app.status = CertificateApplication.OverallStatus.REJECTED
            app.save()

            AuditLog.record(request, AuditLog.Action.REJECT, "CertificateApplication",
                            f"Chairman {teacher.user.display_name} rejected {app.tracking_no}")
            messages.warning(request, f"{app.tracking_no} - আবেদনে আপত্তি জানিয়ে বাতিল করা হয়েছে।")
            return redirect("chairmanpanel:applications")

    return render(request, "chairmanpanel/applications.html", shell(
        teacher, "applications",
        applications=apps,
        status_filter=status_filter,
        query=query,
    ))


# --------------------------------------------------------------------------
# Application Detail & Signing View
# --------------------------------------------------------------------------
@chairman_required
def application_detail(request, teacher, pk):
    dept = teacher.department
    app = get_object_or_404(CertificateApplication, pk=pk, student__program__department=dept)

    if request.method == "POST":
        action = request.POST.get("action")
        if action == "approve":
            sig_file = request.FILES.get("chairman_signature")
            if sig_file:
                app.chairman_signature = sig_file
                if not teacher.signature:
                    teacher.signature = sig_file
                    teacher.save(update_fields=["signature"])
            elif teacher.signature:
                app.chairman_signature = teacher.signature

            rec_text = request.POST.get("dept_recommendation_text", "").strip()
            if rec_text:
                app.dept_recommendation_text = rec_text

            remarks = request.POST.get("dept_remarks", "").strip() or "বিভাগে কোনো দেনা-পাওনা নেই এবং প্রদত্ত তথ্যাবলী সঠিক।"
            app.dept_remarks = remarks
            app.dept_clearance_status = CertificateApplication.ClearanceStatus.APPROVED
            app.dept_cleared_by = request.user
            app.dept_cleared_at = timezone.now()
            app.status = CertificateApplication.OverallStatus.SUBMITTED
            app.save()

            AuditLog.record(request, AuditLog.Action.APPROVE, "CertificateApplication",
                            f"Chairman {teacher.user.display_name} approved & signed {app.tracking_no}")
            messages.success(request, f"{app.tracking_no} - আবেদনটিতে ডিজিটাল স্বাক্ষর যোগ করে সফলভাবে অনুমোদন ও সুপারিশ করা হয়েছে।")
            return redirect("chairmanpanel:application_detail", pk=pk)

        elif action == "reject":
            remarks = request.POST.get("dept_remarks", "").strip() or "বিভাগে দেনা-পাওনা বা একাডেমিক আপত্তি রয়েছে।"
            app.dept_remarks = remarks
            app.dept_clearance_status = CertificateApplication.ClearanceStatus.REJECTED
            app.dept_cleared_by = request.user
            app.dept_cleared_at = timezone.now()
            app.status = CertificateApplication.OverallStatus.REJECTED
            app.save()

            AuditLog.record(request, AuditLog.Action.REJECT, "CertificateApplication",
                            f"Chairman {teacher.user.display_name} rejected {app.tracking_no}")
            messages.warning(request, f"{app.tracking_no} - আবেদনে আপত্তি জানিয়ে বাতিল করা হয়েছে।")
            return redirect("chairmanpanel:application_detail", pk=pk)

    return render(request, "chairmanpanel/application_detail.html", shell(
        teacher, "applications",
        app=app,
    ))


# --------------------------------------------------------------------------
# Chairman Digital Signature & Seal Settings
# --------------------------------------------------------------------------
@chairman_required
def signature_settings(request, teacher):
    if request.method == "POST":
        sig_file = request.FILES.get("signature")
        if sig_file:
            teacher.signature = sig_file
        seal = request.POST.get("official_seal", "").strip()
        if seal:
            teacher.official_seal = seal
        teacher.save()
        messages.success(request, "চেয়ারম্যান মহোদয়ের ডিজিটাল স্বাক্ষর ও অফিশিয়াল সিল সফলভাবে সংরক্ষণ করা হয়েছে।")
        return redirect("chairmanpanel:signature")

    return render(request, "chairmanpanel/signature.html", shell(
        teacher, "signature",
    ))


# --------------------------------------------------------------------------
# Department Students Directory (with Year / Semester Filters & Details)
# --------------------------------------------------------------------------
@chairman_required
def students(request, teacher):
    dept = teacher.department
    students_qs = Student.objects.filter(
        program__department=dept
    ).select_related("user", "program").order_by("-batch_year", "student_id")

    # Extra Year & Semester Filtering
    year = request.GET.get("year", "").strip()
    sem = request.GET.get("sem", "").strip()
    year_sem = request.GET.get("year_sem", "").strip()

    if year_sem and "-" in year_sem:
        parts = year_sem.split("-", 1)
        if parts[0].isdigit() and parts[1].isdigit():
            year = parts[0]
            sem = parts[1]

    if year and year.isdigit():
        students_qs = students_qs.filter(level=int(year))
    if sem and sem.isdigit():
        students_qs = students_qs.filter(semester=int(sem))

    session_filter = request.GET.get("session", "").strip()
    if session_filter:
        students_qs = students_qs.filter(session=session_filter)

    query = request.GET.get("q", "").strip()
    if query:
        students_qs = students_qs.filter(
            Q(student_id__icontains=query) |
            Q(registration_no__icontains=query) |
            Q(user__first_name__icontains=query) |
            Q(user__last_name__icontains=query) |
            Q(user__email__icontains=query) |
            Q(name_bn__icontains=query) |
            Q(session__icontains=query) |
            Q(contact_no__icontains=query)
        )

    available_sessions = (
        Student.objects.filter(program__department=dept)
        .values_list("session", flat=True)
        .distinct()
        .order_by("-session")
    )

    current_year_sem = f"{year}-{sem}" if (year and sem) else year_sem

    return render(request, "chairmanpanel/students.html", shell(
        teacher, "students",
        students=students_qs,
        query=query,
        selected_year=year,
        selected_sem=sem,
        selected_year_sem=current_year_sem,
        selected_session=session_filter,
        available_sessions=available_sessions,
        years=[
            ("1", "১ম বর্ষ (1st Year)"),
            ("2", "২য় বর্ষ (2nd Year)"),
            ("3", "৩য় বর্ষ (3rd Year)"),
            ("4", "৪র্থ বর্ষ (4th Year)"),
        ],
        semesters=[
            ("1", "১ম সেমিস্টার (1st Sem)"),
            ("2", "২য় সেমিস্টার (2nd Sem)"),
        ],
    ))


# --------------------------------------------------------------------------
# Student Academic Dossier & Semester-Wise Results
# --------------------------------------------------------------------------
@chairman_required
def student_detail(request, teacher, pk):
    """
    Detailed dossier and semester-wise results review for an individual student.
    """
    dept = teacher.department
    student = get_object_or_404(Student, pk=pk, program__department=dept)

    # 1. Fetch all enrollments & published marks
    enrollments = (
        Enrollment.objects.filter(student=student)
        .select_related("offer__course", "offer__teacher__user")
        .order_by("offer__year", "offer__semester", "offer__course__course_code")
    )
    marks_map = {
        m.enrollment_id: m
        for m in Marks.objects.filter(enrollment__student=student).select_related("enrollment__offer__course")
    }

    # 2. Build semester-by-semester breakdown (from 1/1 up to student's current level/semester)
    semesters_map = OrderedDict()
    max_year = max(student.level, max([e.offer.year for e in enrollments], default=1))

    yr_labels = {1: "১ম বর্ষ", 2: "২য় বর্ষ", 3: "৩য় বর্ষ", 4: "৪র্থ বর্ষ"}
    sem_labels = {1: "১ম সেমিস্টার", 2: "২য় সেমিস্টার"}

    for yr in range(1, max_year + 1):
        for sm in (1, 2):
            if yr > student.level or (yr == student.level and sm > student.semester):
                continue
            sem_key = f"{yr}-{sm}"
            semesters_map[sem_key] = {
                "year": yr,
                "semester": sm,
                "sem_key": sem_key,
                "title_bn": f"{yr_labels.get(yr, f'{yr}র্থ বর্ষ')} {sem_labels.get(sm, f'{sm}র্থ সেমিস্টার')} ({yr}/{sm})",
                "title_en": f"Year {yr}, Semester {sm} ({yr}/{sm})",
                "courses": [],
                "total_credits": Decimal("0.0"),
                "earned_credits": Decimal("0.0"),
                "total_points": Decimal("0.0"),
                "gpa": Decimal("0.00"),
                "is_completed": False,
                "running_cgpa": Decimal("0.00"),
            }

    # Group enrolled courses into semesters
    for e in enrollments:
        yr = e.offer.year
        sm = e.offer.semester
        sem_key = f"{yr}-{sm}"
        if sem_key not in semesters_map:
            semesters_map[sem_key] = {
                "year": yr,
                "semester": sm,
                "sem_key": sem_key,
                "title_bn": f"{yr_labels.get(yr, f'{yr}র্থ বর্ষ')} {sem_labels.get(sm, f'{sm}র্থ সেমিস্টার')} ({yr}/{sm})",
                "title_en": f"Year {yr}, Semester {sm} ({yr}/{sm})",
                "courses": [],
                "total_credits": Decimal("0.0"),
                "earned_credits": Decimal("0.0"),
                "total_points": Decimal("0.0"),
                "gpa": Decimal("0.00"),
                "is_completed": False,
                "running_cgpa": Decimal("0.00"),
            }

        m = marks_map.get(e.id)
        cr = e.offer.course.credit or Decimal("3.0")
        course_item = {
            "code": e.offer.course.course_code,
            "title": e.offer.course.title,
            "credit": cr,
            "type": e.offer.course.get_course_type_display() if hasattr(e.offer.course, "get_course_type_display") else "Theory",
            "teacher": e.offer.teacher.user.display_name if e.offer.teacher else "Faculty Member",
            "attendance_marks": m.attendance_marks if m else "-",
            "ct_marks": m.ct_marks if m else "-",
            "final_marks": m.final_marks if m else "-",
            "total": m.total if m else "-",
            "grade": m.grade if (m and m.is_published) else ("In Progress" if not m or not m.is_published else m.grade),
            "gpa": m.gpa if (m and m.is_published) else None,
            "is_published": m.is_published if m else False,
        }
        semesters_map[sem_key]["courses"].append(course_item)
        semesters_map[sem_key]["total_credits"] += cr

        if m and m.is_published and m.gpa is not None:
            if m.grade != "F":
                semesters_map[sem_key]["earned_credits"] += cr
            semesters_map[sem_key]["total_points"] += cr * Decimal(str(m.gpa))

    # Compute term GPA and running CGPA
    cumulative_credits = Decimal("0.0")
    cumulative_points = Decimal("0.0")
    total_earned_credits = Decimal("0.0")
    total_registered_credits = Decimal("0.0")
    completed_semesters_count = 0

    semesters_list = []
    for sem_key, sdata in semesters_map.items():
        if sdata["total_credits"] > 0 and sdata["total_points"] > 0:
            sdata["gpa"] = round(sdata["total_points"] / sdata["total_credits"], 2)
            sdata["is_completed"] = True
            completed_semesters_count += 1
            cumulative_credits += sdata["total_credits"]
            cumulative_points += sdata["total_points"]
            sdata["running_cgpa"] = round(cumulative_points / cumulative_credits, 2)
        else:
            sdata["running_cgpa"] = round(cumulative_points / cumulative_credits, 2) if cumulative_credits else Decimal("0.00")

        total_registered_credits += sdata["total_credits"]
        total_earned_credits += sdata["earned_credits"]
        semesters_list.append(sdata)

    final_cgpa = round(cumulative_points / cumulative_credits, 2) if cumulative_credits else Decimal("0.00")

    # Fetch certificate applications if any
    cert_apps = CertificateApplication.objects.filter(student=student).order_by("-applied_at")

    return render(request, "chairmanpanel/student_detail.html", shell(
        teacher, "students",
        student=student,
        semesters=semesters_list,
        final_cgpa=final_cgpa,
        total_registered_credits=total_registered_credits,
        total_earned_credits=total_earned_credits,
        completed_semesters_count=completed_semesters_count,
        cert_apps=cert_apps,
    ))


# --------------------------------------------------------------------------
# Department Faculty Directory
# --------------------------------------------------------------------------
@chairman_required
def faculty(request, teacher):
    dept = teacher.department
    faculty_list = Teacher.objects.filter(
        department=dept
    ).select_related("user").order_by("designation", "joining_date")

    return render(request, "chairmanpanel/faculty.html", shell(
        teacher, "faculty",
        faculty_list=faculty_list,
    ))


# --------------------------------------------------------------------------
# Chairman Profile
# --------------------------------------------------------------------------
@chairman_required
def profile(request, teacher):
    if request.method == "POST":
        phone = request.POST.get("phone", "").strip()
        seal = request.POST.get("official_seal", "").strip()
        photo = request.FILES.get("photo")
        sig = request.FILES.get("signature")

        teacher.user.phone = phone
        if photo:
            teacher.user.photo = photo
        teacher.user.save()

        if seal:
            teacher.official_seal = seal
        if sig:
            teacher.signature = sig
        teacher.save()

        messages.success(request, "চেয়ারম্যান প্রোফাইল সফলভাবে আপডেট করা হয়েছে।")
        return redirect("chairmanpanel:profile")

    return render(request, "chairmanpanel/profile.html", shell(
        teacher, "profile",
    ))


# --------------------------------------------------------------------------
# Semester Exam Form Fill-up Approvals (পরীক্ষা ফরম পূরণ বিভাগীয় অনুমোদন)
# --------------------------------------------------------------------------
@chairman_required
def exam_approvals(request, teacher):
    """
    Queue of department students' exam form fill-ups that have cleared Hall Provost
    clearance and are awaiting Department Chairman verification & signature.
    """
    dept = teacher.department
    qs = FormFillup.objects.filter(
        student__program__department=dept,
        payment_status=FormFillup.PaymentStatus.PAID,
    ).select_related(
        "student__user", "student__program__department", "deadline"
    )

    status_filter = request.GET.get("status", "")
    if status_filter == "pending":
        qs = qs.filter(provost_status="APPROVED", chairman_status="PENDING")
    elif status_filter == "approved":
        qs = qs.filter(chairman_status="APPROVED")
    elif status_filter == "held":
        qs = qs.filter(chairman_status="HELD")
    elif status_filter == "awaiting_provost":
        qs = qs.filter(provost_status="PENDING")

    counts = {
        "all": FormFillup.objects.filter(student__program__department=dept, payment_status=FormFillup.PaymentStatus.PAID).count(),
        "pending": FormFillup.objects.filter(student__program__department=dept, provost_status="APPROVED", chairman_status="PENDING").count(),
        "approved": FormFillup.objects.filter(student__program__department=dept, chairman_status="APPROVED").count(),
        "held": FormFillup.objects.filter(student__program__department=dept, chairman_status="HELD").count(),
        "awaiting_provost": FormFillup.objects.filter(student__program__department=dept, payment_status=FormFillup.PaymentStatus.PAID, provost_status="PENDING").count(),
    }

    ctx = {
        "fillups": qs.order_by("-applied_at"),
        "status_filter": status_filter,
        "counts": counts,
    }
    return render(request, "chairmanpanel/exam_approvals.html", shell(teacher, "exam_approvals", **ctx))


@chairman_required
def exam_approval_detail(request, teacher, pk):
    """
    Chairman detailed verification view:
    - Verifies Hall Provost clearance and signature
    - Verifies student courses & academic clearance
    - Signs digitally and forwards to Registrar/Admin
    """
    dept = teacher.department
    fillup = get_object_or_404(
        FormFillup.objects.select_related(
            "student__user", "student__program__department", "deadline"
        ),
        pk=pk,
        student__program__department=dept,
    )
    student_obj = fillup.student

    if request.method == "POST":
        action = request.POST.get("action")
        chairman_remarks = request.POST.get("remarks", "").strip()

        if action == "approve":
            fillup.chairman_status = "APPROVED"
            fillup.chairman_by = request.user
            fillup.chairman_cleared_at = timezone.now()
            fillup.chairman_remarks = chairman_remarks
            fillup.chairman_seal = teacher.official_seal or f"চেয়ারম্যান, {dept.name}"

            # Attach Chairman digital signature
            if "signature" in request.FILES:
                fillup.chairman_signature = request.FILES["signature"]
            elif teacher and teacher.signature:
                try:
                    fillup.chairman_signature.save(
                        f"chairman_sig_{fillup.pk}.png",
                        ContentFile(teacher.signature.read()),
                        save=False,
                    )
                except Exception:
                    pass
            elif not fillup.chairman_signature:
                sig_donor = Teacher.objects.filter(signature__isnull=False).exclude(signature="").first()
                if sig_donor and sig_donor.signature:
                    try:
                        fillup.chairman_signature.save(
                            f"chairman_sig_{fillup.pk}.png",
                            ContentFile(sig_donor.signature.read()),
                            save=False,
                        )
                    except Exception:
                        pass

            # Advance to Registrar/Exam Controller queue
            fillup.approval_status = FormFillup.ApprovalStatus.REGISTRAR
            fillup.save()

            AuditLog.record(
                request,
                AuditLog.Action.APPROVE,
                "FormFillup",
                f"Chairman endorsed form fill-up {fillup.invoice_no} for student {student_obj.student_id}",
            )
            messages.success(
                request,
                f"শিক্ষার্থী {student_obj.user.display_name} ({student_obj.student_id}) এর পরীক্ষা ফরম পূরণ সফলভাবে বিভাগীয় অনুমোদন ও স্বাক্ষর করা হয়েছে এবং চূড়ান্ত প্রবেশপত্র প্রস্তুতের জন্য পরীক্ষা নিয়ন্ত্রণ দপ্তরে প্রেরিত হয়েছে।"
            )
            return redirect("chairmanpanel:exam_approvals")

        elif action == "hold":
            fillup.chairman_status = "HELD"
            fillup.approval_status = FormFillup.ApprovalStatus.HELD
            fillup.chairman_remarks = chairman_remarks or "বিভাগীয় অ্যাকাডেমিক শর্তাবলী অপূর্ণ।"
            fillup.save(update_fields=["chairman_status", "approval_status", "chairman_remarks"])

            AuditLog.record(
                request,
                AuditLog.Action.REJECT,
                "FormFillup",
                f"Chairman put hold on form fill-up {fillup.invoice_no}: {fillup.chairman_remarks}",
            )
            messages.warning(
                request,
                f"আবেদন নম্বর {fillup.invoice_no} বিভাগীয় কারণে স্থগিত (Held) রাখা হয়েছে।"
            )
            return redirect("chairmanpanel:exam_approval_detail", pk=fillup.pk)

    courses = fillup.courses.all().select_related("course")
    ctx = {
        "fillup": fillup,
        "student": student_obj,
        "courses": courses,
    }
    return render(request, "chairmanpanel/exam_approval_detail.html", shell(teacher, "exam_approvals", **ctx))


# --------------------------------------------------------------------------
# Student Admit Cards Directory for Chairman
# --------------------------------------------------------------------------
@chairman_required
def admit_cards(request, teacher):
    """
    View and download official admit cards issued by the Registrar/Exam Controller
    for students belonging to this department.
    """
    dept = teacher.department
    cards = AdmitCard.objects.filter(
        student__program__department=dept,
        is_released=True,
    ).select_related(
        "student__user", "student__program__department", "deadline"
    ).order_by("-issue_date", "student__student_id")

    query = request.GET.get("q", "").strip()
    if query:
        cards = cards.filter(
            Q(student__student_id__icontains=query)
            | Q(student__user__first_name__icontains=query)
            | Q(student__user__last_name__icontains=query)
            | Q(serial_no__icontains=query)
        )

    selected_card = cards.filter(pk=request.GET.get("card")).first() or cards.first()
    selected_courses = selected_card.display_courses if selected_card else []

    ctx = {
        "cards": cards,
        "card": selected_card,
        "courses": selected_courses,
        "query": query,
        "total_issued": cards.filter(is_revoked=False).count(),
        "total_revoked": cards.filter(is_revoked=True).count(),
    }
    return render(request, "chairmanpanel/admit_cards.html", shell(teacher, "admit_cards", **ctx))


@chairman_required
def admit_card_detail(request, teacher, pk):
    """Printable single Admit Card view for Chairman."""
    dept = teacher.department
    card = get_object_or_404(
        AdmitCard.objects.select_related("student__user", "student__program__department", "deadline"),
        pk=pk,
        student__program__department=dept,
    )
    return render(request, "studentpanel/admit_card.html", shell(
        teacher, "admit_cards",
        cards=[card],
        card=card,
        rows=card.display_courses,
        is_chairman_view=True,
    ))


"""Admin / Registrar Panel (Proposal section 7.3)."""

import random
from functools import wraps

from django.contrib import messages
from django.db.models import Avg, Count, ProtectedError, Q, Sum
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from academics.models import (YEAR_CHOICES, AdmitCard, ClassRoutine, Course,
                              CourseOffer, Department, Enrollment,
                              EnrollmentDeadline, ExamControllerSetting, ExamRoutine, FeePayment,
                              FormFillup, Marks, Program, Student, Teacher)
from accounts.middleware import get_current_request
from accounts.models import AccessPasskey, AuditLog, Role, User
from portal.models import (ApplicationType, CertificateApplication,
                           ComplaintSuggestion, CourseFeedback, Event,
                           HallFloor, HallRoom, HallStudent, HouseAllotment,
                           LeaveApplication, Notice, Publication,
                           RequestStatus, ResidentialHall,
                           VehicleRequisition, WebsiteMenu)


def admin_required(view):
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if request.user.role != Role.ADMIN:
            messages.error(request, "The Admin Panel is only open to administrative accounts.")
            return redirect("accounts:gate")
        return view(request, *args, **kwargs)

    return wrapper


def shell(active, **extra):
    req = extra.pop("request", None) or get_current_request()

    # Active pending approvals (FormFillup)
    all_pending_ids = set(FormFillup.objects.filter(
        approval_status__in=[FormFillup.ApprovalStatus.PENDING,
                             FormFillup.ApprovalStatus.ACCOUNTS]
    ).values_list("pk", flat=True))

    # Active open complaints & suggestions (not resolved or closed)
    all_open_complaint_ids = set(ComplaintSuggestion.objects.exclude(
        status__in=[ComplaintSuggestion.Status.RESOLVED,
                    ComplaintSuggestion.Status.CLOSED]
    ).values_list("pk", flat=True))

    if req and hasattr(req, "session"):
        seen_approvals = set(req.session.get("admin_seen_approvals", []))
        seen_complaints = set(req.session.get("admin_seen_complaints", []))
        pending_total = len(all_pending_ids - seen_approvals)
        open_complaints = len(all_open_complaint_ids - seen_complaints)
    else:
        pending_total = len(all_pending_ids)
        open_complaints = len(all_open_complaint_ids)

    ctx = {
        "active": active,
        "pending_total": pending_total,
        "open_complaints": open_complaints,
        "raw_pending_total": len(all_pending_ids),
        "raw_open_complaints": len(all_open_complaint_ids),
    }
    ctx.update(extra)
    return ctx


# --------------------------------------------------------------------------
@admin_required
def dashboard(request):
    fillups = FormFillup.objects.all()
    S = FormFillup.ApprovalStatus

    # Financial sums
    total_billed = fillups.aggregate(s=Sum("amount"))["s"] or 0
    total_paid = FeePayment.objects.filter(status=FeePayment.Status.VERIFIED).aggregate(s=Sum("amount"))["s"] or 0
    total_outstanding = max(0, total_billed - total_paid)
    pending_receipts = FeePayment.objects.filter(
        status=FeePayment.Status.PENDING
    ).exclude(receipt="").exclude(receipt__isnull=True).count()

    # Deadlines with days remaining
    today = timezone.localdate() if hasattr(timezone, "localdate") else timezone.now().date()
    deadlines_qs = EnrollmentDeadline.objects.filter(is_open=True).order_by("end_date")[:4]
    active_deadlines = []
    for dl in deadlines_qs:
        days_left = (dl.end_date - today).days if dl.end_date else None
        active_deadlines.append({
            "obj": dl,
            "days_left": days_left,
        })

    # Department statistics for visual charts & lists
    dept_qs = Department.objects.annotate(
        student_count=Count("programs__students", distinct=True),
        course_count=Count("courses", distinct=True),
        teacher_count=Count("teachers", distinct=True),
    ).order_by("code")
    dept_stats = list(dept_qs)

    # Status counts for fill-ups
    fillup_pending = fillups.filter(approval_status=S.PENDING).count()
    fillup_accounts = fillups.filter(approval_status=S.ACCOUNTS).count()
    fillup_approved = fillups.filter(approval_status=S.APPROVED).count()
    fillup_final = fillups.filter(approval_status=S.FINAL).count()
    fillup_held = fillups.filter(approval_status=S.HELD).count()
    fillup_rejected = fillups.filter(approval_status=S.REJECTED).count()

    # Recent submissions & logs
    recent_fillups = FormFillup.objects.select_related(
        "student__user", "student__program__department", "deadline"
    ).order_by("-applied_at")[:6]
    recent_audits = AuditLog.objects.select_related("user").order_by("-created_at")[:6]

    return render(request, "adminpanel/dashboard.html", shell(
        "dashboard",
        total_students=Student.objects.filter(status=Student.Status.ACTIVE).count(),
        total_courses=Course.objects.filter(is_active=True).count(),
        total_offers=CourseOffer.objects.filter(is_active=True).count(),
        active_fillups=fillups.count(),
        pending_approvals=fillups.filter(
            approval_status__in=[S.PENDING, S.ACCOUNTS]).count(),
        fillup_active=fillups.count(),
        fillup_pending=fillup_pending,
        fillup_accounts=fillup_accounts,
        fillup_approved=fillup_approved,
        fillup_final=fillup_final,
        fillup_final_pending=fillup_approved,
        fillup_held=fillup_held,
        fillup_rejected=fillup_rejected,
        notices=Notice.objects.filter(is_published=True)[:5],
        late_requests=fillups.filter(is_late=True,
                                     approval_status=S.PENDING).count(),
        leave_requests=LeaveApplication.objects.filter(
            status=RequestStatus.PENDING).count(),
        house_requests=HouseAllotment.objects.filter(
            status=RequestStatus.PENDING).count(),
        vehicle_requests=VehicleRequisition.objects.filter(
            status=RequestStatus.PENDING).count(),
        complaint_count=ComplaintSuggestion.objects.exclude(
            status__in=[ComplaintSuggestion.Status.RESOLVED,
                        ComplaintSuggestion.Status.CLOSED]).count(),
        faculties=Department.objects.values("faculty_name").distinct().count(),
        departments=Department.objects.count(),
        teachers=Teacher.objects.count(),
        staff=User.objects.filter(role=Role.ADMIN).count(),
        total_programs=Program.objects.count(),
        total_billed=total_billed,
        total_paid=total_paid,
        total_outstanding=total_outstanding,
        pending_receipts=pending_receipts,
        active_deadlines=active_deadlines,
        dept_stats=dept_stats,
        recent_fillups=recent_fillups,
        recent_audits=recent_audits,
    ))


# --------------------------------------------------------------------------
# Curriculum
# --------------------------------------------------------------------------
@admin_required
def add_course(request):
    if request.method == "POST":
        Course.objects.create(
            department_id=request.POST.get("department"),
            course_code=request.POST.get("course_code", "").strip().upper(),
            title=request.POST.get("title", "").strip(),
            category=request.POST.get("category", Course.Category.COMPULSORY),
            course_type=request.POST.get("course_type", Course.Type.THEORY),
            credit=request.POST.get("credit") or 3,
            contact_hour=request.POST.get("contact_hour") or 3,
            year=request.POST.get("year") or 1,
            semester=request.POST.get("semester") or 1,
            description=request.POST.get("description", "").strip(),
        )
        AuditLog.record(request, AuditLog.Action.CREATE, "Course",
                        request.POST.get("course_code", ""))
        messages.success(request, "Course added to the curriculum.")
        return redirect("adminpanel:add_course")

    courses = Course.objects.select_related("department").order_by("department__code", "year", "semester", "course_code")
    theory_count = courses.filter(course_type=Course.Type.THEORY).count()
    lab_count = courses.filter(course_type=Course.Type.PRACTICAL).count()
    project_count = courses.filter(course_type=Course.Type.THESIS).count()
    total_credits = courses.aggregate(s=Sum("credit"))["s"] or 0

    return render(request, "adminpanel/add_course.html", shell(
        "add_course",
        courses=courses,
        departments=Department.objects.all(),
        categories=Course.Category.choices,
        types=Course.Type.choices,
        theory_count=theory_count,
        lab_count=lab_count,
        project_count=project_count,
        total_credits=total_credits,
    ))


@admin_required
def course_offer(request):
    if request.method == "POST":
        if request.POST.get("action") == "toggle":
            offer = get_object_or_404(CourseOffer, pk=request.POST.get("offer"))
            offer.is_active = not offer.is_active
            offer.save()
            messages.success(request, f"{offer.course.course_code} offer updated.")
        else:
            course = get_object_or_404(Course, pk=request.POST.get("course"))
            CourseOffer.objects.get_or_create(
                course=course,
                level=request.POST.get("level") or Program.Level.BACHELOR,
                year=request.POST.get("year") or course.year,
                semester=request.POST.get("semester") or course.semester,
                calendar_year=request.POST.get("calendar_year") or timezone.now().year,
                defaults={
                    "teacher_id": request.POST.get("teacher") or None,
                    "seat_capacity": request.POST.get("seat_capacity") or 60,
                },
            )
            AuditLog.record(request, AuditLog.Action.CREATE, "CourseOffer",
                            course.course_code)
            messages.success(request, f"{course.course_code} offered to students.")
        return redirect("adminpanel:course_offer")

    return render(request, "adminpanel/course_offer.html", shell(
        "course_offer",
        offers=CourseOffer.objects.select_related("course", "teacher__user"),
        courses=Course.objects.filter(is_active=True),
        teachers=Teacher.objects.select_related("user"),
        levels=Program.Level.choices,
        years=YEAR_CHOICES,
        calendar_year=timezone.now().year,
    ))


@admin_required
def deadline(request):
    if request.method == "POST":
        action = request.POST.get("action")

        if action == "toggle":
            row = get_object_or_404(EnrollmentDeadline, pk=request.POST.get("deadline"))
            row.is_open = not row.is_open
            row.save(update_fields=["is_open"])
            messages.success(request, f"{row.exam_title} window updated.")
            return redirect("adminpanel:deadline")

        if action == "delete":
            row = get_object_or_404(EnrollmentDeadline, pk=request.POST.get("deadline"))
            title = row.exam_title
            applied = row.form_fillups.count()
            if applied:
                # FormFillup protects the window, so refuse with a clear reason
                # rather than letting the database raise.
                messages.error(
                    request,
                    f"\"{title}\" cannot be deleted - {applied} student "
                    f"application{'s' if applied != 1 else ''} reference it. "
                    "Close the window instead.")
                return redirect("adminpanel:deadline")

            cards = row.admit_cards.count()
            try:
                if row.notice_file:
                    row.notice_file.delete(save=False)
                row.delete()
            except ProtectedError:
                messages.error(request, f"\"{title}\" is still referenced and cannot be deleted.")
                return redirect("adminpanel:deadline")

            AuditLog.record(request, AuditLog.Action.UPDATE, "EnrollmentDeadline",
                            f"deleted {title}")
            extra = (f" {cards} admit card{'s' if cards != 1 else ''} removed with it."
                     if cards else "")
            messages.success(request, f"\"{title}\" deleted.{extra}")
            return redirect("adminpanel:deadline")

        # Declare a new window, or save edits to an existing one.
        editing = action == "update"
        row = (get_object_or_404(EnrollmentDeadline, pk=request.POST.get("deadline"))
               if editing else EnrollmentDeadline())

        row.exam_title = request.POST.get("exam_title", "").strip()
        row.level = request.POST.get("level") or Program.Level.BACHELOR
        row.year = request.POST.get("year") or 1
        row.semester = request.POST.get("semester") or 1
        row.calendar_year = request.POST.get("calendar_year") or timezone.now().year
        row.start_date = request.POST.get("start_date")
        row.end_date = request.POST.get("end_date")
        row.late_end_date = request.POST.get("late_end_date") or None
        row.fee_amount = request.POST.get("fee_amount") or 3500
        row.late_fee_amount = request.POST.get("late_fee_amount") or 500
        row.notice = request.POST.get("notice", "").strip()

        # Both optional. A new upload replaces the old file; ticking "remove"
        # clears it; doing neither leaves the existing attachment alone.
        upload = request.FILES.get("notice_file")
        if upload:
            if row.notice_file:
                row.notice_file.delete(save=False)
            row.notice_file = upload
        elif request.POST.get("remove_file") and row.notice_file:
            row.notice_file.delete(save=False)
            row.notice_file = None

        row.save()
        AuditLog.record(request, AuditLog.Action.UPDATE if editing else AuditLog.Action.CREATE,
                        "EnrollmentDeadline", row.exam_title)
        messages.success(request, "Enrollment deadline updated." if editing
                         else "Enrollment deadline declared.")
        return redirect("adminpanel:deadline")

    editing = EnrollmentDeadline.objects.filter(pk=request.GET.get("edit")).first()
    return render(request, "adminpanel/deadline.html", shell(
        "deadline", deadlines=EnrollmentDeadline.objects.all(),
        levels=Program.Level.choices, years=YEAR_CHOICES,
        editing=editing,
        calendar_year=timezone.now().year))


# --------------------------------------------------------------------------
# Examination
# --------------------------------------------------------------------------
@admin_required
def routine(request):
    if request.method == "POST":
        ClassRoutine.objects.create(
            offer_id=request.POST.get("offer"),
            day=request.POST.get("day"),
            start_time=request.POST.get("start_time"),
            end_time=request.POST.get("end_time"),
            room=request.POST.get("room", "").strip(),
        )
        messages.success(request, "Class routine entry published.")
        return redirect("adminpanel:routine")

    return render(request, "adminpanel/routine.html", shell(
        "routine",
        rows=ClassRoutine.objects.select_related("offer__course", "offer__teacher__user"),
        offers=CourseOffer.objects.filter(is_active=True).select_related("course"),
        days=ClassRoutine.Day.choices,
    ))


@admin_required
def exam_schedule(request):
    if request.method == "POST":
        if request.POST.get("action") == "publish":
            row = get_object_or_404(ExamRoutine, pk=request.POST.get("routine"))
            row.is_published = not row.is_published
            row.save()
            AuditLog.record(request, AuditLog.Action.PUBLISH, "ExamRoutine",
                            row.offer.course.course_code)
            messages.success(request, "Exam routine visibility updated.")
        else:
            ExamRoutine.objects.create(
                offer_id=request.POST.get("offer"),
                exam_title=request.POST.get("exam_title", "Semester Final").strip(),
                exam_type=request.POST.get("exam_type", ExamRoutine.ExamType.THEORY),
                exam_date=request.POST.get("exam_date"),
                start_time=request.POST.get("start_time"),
                duration_minutes=request.POST.get("duration_minutes") or 180,
                exam_place=request.POST.get("exam_place", "").strip(),
                memo_no=request.POST.get("memo_no", "").strip(),
            )
            messages.success(request, "Examination scheduled.")
        return redirect("adminpanel:exam_schedule")

    return render(request, "adminpanel/exam_schedule.html", shell(
        "exam_schedule",
        rows=ExamRoutine.objects.select_related("offer__course"),
        offers=CourseOffer.objects.filter(is_active=True).select_related("course"),
        types=ExamRoutine.ExamType.choices,
    ))


@admin_required
def fillup(request):
    S = FormFillup.ApprovalStatus
    if request.method == "POST":
        row = get_object_or_404(FormFillup, pk=request.POST.get("fillup"))
        action = request.POST.get("action")

        # --- verifying the bank slip the student uploaded -----------------
        if action in ("verify_payment", "reject_payment"):
            payment = row.payments.first()
            if payment is None:
                messages.error(request, f"{row.invoice_no} has no receipt to check.")
                return redirect("adminpanel:fillup")

            if action == "verify_payment":
                payment.status = FeePayment.Status.VERIFIED
                payment.verified_at = timezone.now()
                payment.remarks = ""
                payment.save(update_fields=["status", "verified_at", "remarks"])
                row.payment_status = FormFillup.PaymentStatus.PAID
                row.approval_status = FormFillup.ApprovalStatus.PROVOST
                row.provost_status = "PENDING"
                row.decided_at = timezone.now()
                row.save(update_fields=["payment_status", "approval_status", "provost_status", "decided_at"])
                AuditLog.record(request, AuditLog.Action.APPROVE, "FeePayment", row.invoice_no)
                messages.success(request, f"Payment for {row.invoice_no} verified. Forwarded to Hall Provost clearance queue.")
            else:
                payment.status = FeePayment.Status.FAILED
                payment.verified_at = timezone.now()
                payment.remarks = request.POST.get("remarks", "").strip()[:200]
                payment.save(update_fields=["status", "verified_at", "remarks"])
                # Back to unpaid, so the student can upload a readable slip.
                row.payment_status = FormFillup.PaymentStatus.UNPAID
                row.approval_status = S.PENDING
                row.save(update_fields=["payment_status", "approval_status"])
                AuditLog.record(request, AuditLog.Action.REJECT, "FeePayment", row.invoice_no)
                messages.warning(request, f"Receipt for {row.invoice_no} rejected.")
            return redirect("adminpanel:fillup")

        if action in dict(S.choices):
            row.approval_status = action
            row.decided_at = timezone.now()
            row.remarks = request.POST.get("remarks", "").strip()
            row.save()
            AuditLog.record(request, AuditLog.Action.APPROVE, "FormFillup", row.invoice_no)
            note = f"{row.invoice_no} moved to {row.get_approval_status_display()}."
            # Approval is what entitles a student to sit the examination, so
            # the admit card is raised here rather than in a separate run.
            card, created = row.ensure_admit_card()
            if created:
                AuditLog.record(request, AuditLog.Action.CREATE, "AdmitCard", card.serial_no)
                note += f" Admit card {card.serial_no} generated."
            messages.success(request, note)
        return redirect("adminpanel:fillup")

    rows = (FormFillup.objects.select_related("student__user", "deadline")
            .prefetch_related("payments"))
    state = request.GET.get("state", "")
    if state:
        rows = rows.filter(approval_status=state)

    return render(request, "adminpanel/fillup.html", shell(
        "fillup", rows=rows, state=state, states=S.choices,
        counts={
            "active": FormFillup.objects.count(),
            "pending": FormFillup.objects.filter(approval_status=S.PENDING).count(),
            "accounts": FormFillup.objects.filter(approval_status=S.ACCOUNTS).count(),
            "approved": FormFillup.objects.filter(approval_status=S.APPROVED).count(),
            "final": FormFillup.objects.filter(approval_status=S.FINAL).count(),
            "held": FormFillup.objects.filter(approval_status=S.HELD).count(),
            # A slip is either NULL or "" when absent - exclude both, or the
            # queue count overstates what there is to look at.
            "receipts": FeePayment.objects.filter(
                status=FeePayment.Status.PENDING
            ).exclude(receipt="").exclude(receipt__isnull=True).count(),
        },
    ))


@admin_required
def student_status(request):
    query = request.GET.get("q", "").strip()
    rows = Student.objects.select_related("user", "program__department")
    if query:
        rows = rows.filter(
            Q(student_id__icontains=query) | Q(registration_no__icontains=query)
            | Q(user__first_name__icontains=query) | Q(user__last_name__icontains=query)
        )
    return render(request, "adminpanel/student_status.html", shell(
        "student_status", rows=rows[:200], query=query,
        fillup_map={f.student_id: f for f in
                    FormFillup.objects.select_related("deadline").order_by("student_id", "-applied_at")},
    ))


@admin_required
def approvals(request):
    S = FormFillup.ApprovalStatus
    if request.method == "POST":
        ids = request.POST.getlist("selected")
        action = request.POST.get("action")
        if ids and action in dict(S.choices):
            FormFillup.objects.filter(pk__in=ids).update(
                approval_status=action, decided_at=timezone.now())
            AuditLog.record(request, AuditLog.Action.APPROVE, "FormFillup",
                            f"{len(ids)} records -> {action}")
            messages.success(request, f"{len(ids)} application(s) updated.")
        return redirect("adminpanel:approvals")

    # Mark all current pending approvals as seen in session
    pending_ids = list(FormFillup.objects.filter(
        approval_status__in=[S.PENDING, S.ACCOUNTS]
    ).values_list("pk", flat=True))
    seen = set(request.session.get("admin_seen_approvals", []))
    seen.update(pending_ids)
    request.session["admin_seen_approvals"] = list(seen)

    return render(request, "adminpanel/approvals.html", shell(
        "approvals",
        queue=FormFillup.objects.filter(
            approval_status__in=[S.PENDING, S.ACCOUNTS, S.APPROVED]
        ).select_related("student__user", "deadline"),
        finalized=FormFillup.objects.filter(approval_status=S.FINAL).count(),
    ))


@admin_required
def admit_cards(request):
    if request.method == "POST":
        action = request.POST.get("action")

        # 1. Individual Admit Card Generation
        if action == "generate_single":
            fillup_id = request.POST.get("fillup_id")
            fillup = get_object_or_404(FormFillup, pk=fillup_id)
            setting = ExamControllerSetting.get_setting()
            card, created = AdmitCard.objects.get_or_create(
                student=fillup.student,
                deadline=fillup.deadline,
                defaults={
                    "serial_no": f"AC-{fillup.deadline.pk}-{fillup.student.student_id}",
                    "is_released": False,
                    "controller_title": setting.title,
                    "institution_name": setting.institution,
                    "controller_signature": setting.signature,
                    "controller_signed_at": timezone.now(),
                },
            )
            if not card.controller_signature and setting.signature:
                card.controller_signature = setting.signature
                card.controller_title = setting.title
                card.institution_name = setting.institution
                card.controller_signed_at = timezone.now()
                card.save()

            fillup.admin_status = "APPROVED"
            fillup.admin_by = request.user
            fillup.admin_cleared_at = timezone.now()
            fillup.approval_status = FormFillup.ApprovalStatus.APPROVED
            fillup.save()

            AuditLog.record(request, AuditLog.Action.CREATE, "AdmitCard", card.serial_no)
            messages.success(request, f"শিক্ষার্থী {fillup.student.user.display_name} ({fillup.student.student_id}) এর জন্য পরীক্ষা নিয়ন্ত্রকের ডিজিটাল স্বাক্ষর সহ প্রবেশপত্র {card.serial_no} সফলভাবে তৈরি করা হয়েছে।")
            return redirect(f"/registrar/admit-cards/?card={card.pk}")

        # 2. Bulk Generation for a Deadline / Window
        elif action == "generate":
            deadline_pk = request.POST.get("deadline") or request.POST.get("deadline_id")
            deadline_obj = get_object_or_404(EnrollmentDeadline, pk=deadline_pk)
            setting = ExamControllerSetting.get_setting()
            eligible_fillups = FormFillup.objects.filter(
                deadline=deadline_obj,
                payment_status=FormFillup.PaymentStatus.PAID,
            ).filter(
                Q(provost_status="APPROVED", chairman_status="APPROVED")
                | Q(approval_status__in=[FormFillup.ApprovalStatus.REGISTRAR,
                                         FormFillup.ApprovalStatus.APPROVED,
                                         FormFillup.ApprovalStatus.FINAL])
            ).select_related("student")

            made = 0
            for row in eligible_fillups:
                card, created = AdmitCard.objects.get_or_create(
                    student=row.student,
                    deadline=row.deadline,
                    defaults={
                        "serial_no": f"AC-{row.deadline.pk}-{row.student.student_id}",
                        "is_released": False,
                        "controller_title": setting.title,
                        "institution_name": setting.institution,
                        "controller_signature": setting.signature,
                        "controller_signed_at": timezone.now(),
                    },
                )
                if not card.controller_signature and setting.signature:
                    card.controller_signature = setting.signature
                    card.controller_title = setting.title
                    card.institution_name = setting.institution
                    card.controller_signed_at = timezone.now()
                    card.save()

                if created:
                    row.admin_status = "APPROVED"
                    row.admin_by = request.user
                    row.admin_cleared_at = timezone.now()
                    row.approval_status = FormFillup.ApprovalStatus.APPROVED
                    row.save()
                    made += 1
            AuditLog.record(request, AuditLog.Action.CREATE, "AdmitCard", f"Bulk generated {made} cards for {deadline_obj.exam_title}")
            messages.success(request, f"{deadline_obj.exam_title} এর জন্য পরীক্ষা নিয়ন্ত্রকের ডিজিটাল স্বাক্ষর সহ {made} টি প্রবেশপত্র সফলভাবে তৈরি করা হয়েছে।")
            return redirect("adminpanel:admit_cards")

        # 3. Individual Release to Student & Chairman
        elif action == "release_single":
            card_id = request.POST.get("card_id")
            card = get_object_or_404(AdmitCard, pk=card_id)
            card.is_released = True
            card.save(update_fields=["is_released"])
            FormFillup.objects.filter(student=card.student, deadline=card.deadline).update(
                approval_status=FormFillup.ApprovalStatus.FINAL
            )
            AuditLog.record(request, AuditLog.Action.PUBLISH, "AdmitCard", card.serial_no)
            messages.success(request, f"প্রবেশপত্র {card.serial_no} শিক্ষার্থী এবং বিভাগীয় চেয়ারম্যানের প্যানেলে প্রকাশ ও প্রেরণ করা হয়েছে।")
            return redirect(f"/registrar/admit-cards/?card={card.pk}")

        # 4. Bulk Release to All Students & Chairman for a Deadline
        elif action == "release":
            deadline_pk = request.POST.get("deadline") or request.POST.get("deadline_id")
            deadline_obj = get_object_or_404(EnrollmentDeadline, pk=deadline_pk)
            count = AdmitCard.objects.filter(deadline=deadline_obj, is_revoked=False).update(is_released=True)
            FormFillup.objects.filter(
                deadline=deadline_obj,
                approval_status=FormFillup.ApprovalStatus.APPROVED,
            ).update(approval_status=FormFillup.ApprovalStatus.FINAL)
            AuditLog.record(request, AuditLog.Action.PUBLISH, "AdmitCard", deadline_obj.exam_title)
            messages.success(request, f"{deadline_obj.exam_title} এর {count} টি প্রবেশপত্র শিক্ষার্থী ও চেয়ারম্যান প্যানেলে প্রেরণ করা হয়েছে।")
            return redirect("adminpanel:admit_cards")

        # 5. Revoke or Cancel Admit Card
        elif action == "revoke":
            card_id = request.POST.get("card_id")
            reason = request.POST.get("reason", "").strip() or "পরীক্ষা নিয়ন্ত্রণ দপ্তর কর্তৃক বাতিল"
            card = get_object_or_404(AdmitCard, pk=card_id)
            card.is_revoked = True
            card.revoked_reason = reason
            card.revoked_at = timezone.now()
            card.revoked_by = request.user
            card.save()

            AuditLog.record(request, AuditLog.Action.DELETE, "AdmitCard", f"Revoked {card.serial_no}: {reason}")
            messages.warning(request, f"প্রবেশপত্র {card.serial_no} সফলভাবে বাতিল/প্রত্যাহার (Revoked) করা হয়েছে। শিক্ষার্থী ও চেয়ারম্যান তাৎক্ষণিকভাবে সতর্কবার্তা দেখতে পাবেন।")
            return redirect(f"/registrar/admit-cards/?card={card.pk}")

        # 6. Un-revoke / Restore Cancelled Admit Card
        elif action == "restore":
            card_id = request.POST.get("card_id")
            card = get_object_or_404(AdmitCard, pk=card_id)
            card.is_revoked = False
            card.revoked_reason = ""
            card.revoked_at = None
            card.revoked_by = None
            card.save()

            AuditLog.record(request, AuditLog.Action.UPDATE, "AdmitCard", f"Restored {card.serial_no}")
            messages.success(request, f"বাতিলকৃত প্রবেশপত্র {card.serial_no} সফলভাবে পুনরায় সক্রিয় ও পুনর্বহাল করা হয়েছে।")
            return redirect(f"/registrar/admit-cards/?card={card.pk}")

        # 7. Update Controller of Examinations Digital Signature & Details
        elif action == "update_controller_signature":
            setting = ExamControllerSetting.get_setting()
            title = request.POST.get("controller_title", "").strip()
            institution = request.POST.get("institution_name", "").strip()
            if title:
                setting.title = title
            if institution:
                setting.institution = institution
            if "signature" in request.FILES:
                setting.signature = request.FILES["signature"]
            setting.save()

            # Synchronize to all existing admit cards if requested
            if request.POST.get("apply_to_all_cards", "1") == "1":
                for c in AdmitCard.objects.all():
                    c.controller_title = setting.title
                    c.institution_name = setting.institution
                    if setting.signature:
                        c.controller_signature = setting.signature
                    c.controller_signed_at = timezone.now()
                    c.save(update_fields=["controller_title", "institution_name", "controller_signature", "controller_signed_at"])

            AuditLog.record(request, AuditLog.Action.UPDATE, "ExamControllerSetting", f"Updated controller signature: {setting.title}")
            messages.success(request, "পরীক্ষা নিয়ন্ত্রকের অফিসিয়াল ডিজিটাল স্বাক্ষর ও পদবী সফলভাবে আপডেট করা হয়েছে এবং প্রবেশপত্রে যুক্ত করা হয়েছে।")
            return redirect("adminpanel:admit_cards")

        return redirect("adminpanel:admit_cards")

    cards = AdmitCard.objects.select_related("student__user", "student__program__department", "deadline")
    selected_card = cards.filter(pk=request.GET.get("card")).first() or cards.first()

    # Students with verified signatures waiting for Admit Card generation
    existing_card_student_ids = AdmitCard.objects.values_list("student_id", flat=True)
    ready_fillups = FormFillup.objects.filter(
        payment_status=FormFillup.PaymentStatus.PAID,
        provost_status="APPROVED",
        chairman_status="APPROVED",
    ).exclude(student_id__in=existing_card_student_ids).select_related(
        "student__user", "student__program__department", "deadline"
    )

    return render(request, "adminpanel/admit_cards.html", shell(
        "admit_cards",
        cards=cards,
        card=selected_card,
        courses=selected_card.display_courses if selected_card else [],
        deadlines=EnrollmentDeadline.objects.all(),
        released=cards.filter(is_released=True, is_revoked=False).count(),
        revoked=cards.filter(is_revoked=True).count(),
        ready_fillups=ready_fillups,
        controller_setting=ExamControllerSetting.get_setting(),
    ))


@admin_required
def reports(request):
    dept_rows = []
    for dept in Department.objects.all():
        dept_rows.append({
            "dept": dept,
            "students": Student.objects.filter(program__department=dept).count(),
            "teachers": Teacher.objects.filter(department=dept).count(),
            "courses": Course.objects.filter(department=dept).count(),
        })

    grade_rows = (Marks.objects.filter(is_published=True)
                  .values("grade").annotate(n=Count("id")).order_by("-n"))
    collected = FeePayment.objects.filter(
        status=FeePayment.Status.VERIFIED).aggregate(t=Sum("amount"))["t"] or 0
    billed = FormFillup.objects.aggregate(t=Sum("amount"))["t"] or 0

    return render(request, "adminpanel/reports.html", shell(
        "reports", dept_rows=dept_rows, grade_rows=grade_rows,
        collected=collected, billed=billed,
        outstanding=float(billed) - float(collected),
        feedback=CourseFeedback.objects.values(
            "enrollment__offer__teacher__user__first_name",
            "enrollment__offer__teacher__user__last_name",
            "enrollment__offer__course__course_code",
        ).annotate(score=Avg("rating"), n=Count("id")).order_by("-score")[:10],
        publications=Publication.objects.count(),
    ))


# --------------------------------------------------------------------------
# Website & content
# --------------------------------------------------------------------------
@admin_required
def website(request):
    if request.method == "POST":
        if request.POST.get("action") == "delete":
            WebsiteMenu.objects.filter(pk=request.POST.get("menu")).delete()
            messages.warning(request, "Menu removed from the website.")
        else:
            WebsiteMenu.objects.create(
                page_title=request.POST.get("page_title", "").strip(),
                menu_order=request.POST.get("menu_order") or 1,
                external_link=request.POST.get("external_link", "").strip(),
                parent_id=request.POST.get("parent") or None,
                status=request.POST.get("status", WebsiteMenu.Status.PUBLISHED),
                description=request.POST.get("description", "").strip(),
            )
            messages.success(request, "Menu added to the website.")
        return redirect("adminpanel:website")

    return render(request, "adminpanel/website.html", shell(
        "website", menus=WebsiteMenu.objects.select_related("parent"),
        parents=WebsiteMenu.objects.filter(parent__isnull=True),
        statuses=WebsiteMenu.Status.choices,
    ))


@admin_required
def notices(request):
    if request.method == "POST":
        if request.POST.get("action") == "toggle":
            row = get_object_or_404(Notice, pk=request.POST.get("notice"))
            row.is_published = not row.is_published
            row.save()
            messages.success(request, "Notice visibility updated.")
        else:
            Notice.objects.create(
                title=request.POST.get("title", "").strip(),
                category=request.POST.get("category", Notice.Category.UNIVERSITY),
                audience=request.POST.get("audience", Notice.Audience.ALL),
                body=request.POST.get("body", "").strip(),
                posted_by=request.user,
                is_pinned=request.POST.get("is_pinned") == "on",
            )
            AuditLog.record(request, AuditLog.Action.PUBLISH, "Notice",
                            request.POST.get("title", "")[:60])
            messages.success(request, "Notice published.")
        return redirect("adminpanel:notices")

    return render(request, "adminpanel/notices.html", shell(
        "notices", rows=Notice.objects.select_related("posted_by"),
        categories=Notice.Category.choices, audiences=Notice.Audience.choices,
    ))


# --------------------------------------------------------------------------
# Governance & Grievance Redressal (Complaint & Suggestion System)
# --------------------------------------------------------------------------
@admin_required
def complaints(request):
    if request.method == "POST":
        action = request.POST.get("action", "update")
        row = get_object_or_404(ComplaintSuggestion, pk=request.POST.get("complaint"))

        if action == "quick_status":
            new_status = request.POST.get("status")
            if new_status in dict(ComplaintSuggestion.Status.choices):
                row.status = new_status
                row.save()
                AuditLog.record(request, AuditLog.Action.UPDATE, "ComplaintSuggestion",
                                f"{row.tracking_code} status: {new_status}")
                messages.success(request, f"আবেদন #{row.tracking_code} এর স্ট্যাটাস '{row.status_label_bn}' এ হালনাগাদ করা হয়েছে।")
        else:
            new_status = request.POST.get("status", row.status)
            new_office = request.POST.get("report_to", row.report_to)
            response = request.POST.get("response", "").strip()

            row.status = new_status
            row.report_to = new_office
            if response:
                row.response = response
            row.save()
            AuditLog.record(request, AuditLog.Action.UPDATE, "ComplaintSuggestion",
                            f"{row.tracking_code} routed to {new_office}, status: {new_status}")
            messages.success(request, f"ট্র্যাকিং কোড #{row.tracking_code} সফলভাবে আপডেট ও সংশ্লিষ্ট দপ্তরে রাউট করা হয়েছে।")

        next_url = request.POST.get("next") or request.META.get("HTTP_REFERER") or ""
        if next_url and ("adminpanel/complaints" in next_url or "/registrar/complaints" in next_url):
            return redirect(next_url)
        return redirect("adminpanel:complaints")

    # Mark all current open complaints as seen by the admin in session
    open_complaint_ids = list(ComplaintSuggestion.objects.exclude(
        status__in=[ComplaintSuggestion.Status.RESOLVED, ComplaintSuggestion.Status.CLOSED]
    ).values_list("pk", flat=True))
    seen = set(request.session.get("admin_seen_complaints", []))
    seen.update(open_complaint_ids)
    request.session["admin_seen_complaints"] = list(seen)

    # Base Queryset with relations
    base_qs = ComplaintSuggestion.objects.select_related(
        "student__user", "student__program__department"
    )

    # University-wide KPI metrics
    total_count = ComplaintSuggestion.objects.count()
    submitted_count = ComplaintSuggestion.objects.filter(status=ComplaintSuggestion.Status.SUBMITTED).count()
    routed_count = ComplaintSuggestion.objects.filter(status=ComplaintSuggestion.Status.ROUTED).count()
    in_review_count = ComplaintSuggestion.objects.filter(status=ComplaintSuggestion.Status.IN_REVIEW).count()
    resolved_count = ComplaintSuggestion.objects.filter(status=ComplaintSuggestion.Status.RESOLVED).count()
    closed_count = ComplaintSuggestion.objects.filter(status=ComplaintSuggestion.Status.CLOSED).count()
    complaint_count = ComplaintSuggestion.objects.filter(kind=ComplaintSuggestion.Kind.COMPLAINT).count()
    suggestion_count = ComplaintSuggestion.objects.filter(kind=ComplaintSuggestion.Kind.SUGGESTION).count()
    anonymous_count = ComplaintSuggestion.objects.filter(is_anonymous=True).count()
    identified_count = total_count - anonymous_count

    completed_count = resolved_count + closed_count
    resolution_rate = round((completed_count * 100 / total_count), 1) if total_count > 0 else 100

    # Filter parameters
    q = request.GET.get("q", "").strip()
    status_filter = request.GET.get("status", "").strip()
    office_filter = request.GET.get("office", "").strip()
    kind_filter = request.GET.get("kind", "").strip()
    anon_filter = request.GET.get("anon", "").strip()
    sort_filter = request.GET.get("sort", "newest").strip()

    rows = base_qs

    if q:
        search_filter = (
            Q(tracking_code__icontains=q)
            | Q(subject__icontains=q)
            | Q(message__icontains=q)
            | Q(response__icontains=q)
        )
        student_search = (
            Q(is_anonymous=False) & (
                Q(student__student_id__icontains=q)
                | Q(student__user__first_name__icontains=q)
                | Q(student__user__last_name__icontains=q)
                | Q(student__program__department__name__icontains=q)
            )
        )
        rows = rows.filter(search_filter | student_search)

    if status_filter:
        rows = rows.filter(status=status_filter)

    if office_filter:
        rows = rows.filter(report_to=office_filter)

    if kind_filter:
        rows = rows.filter(kind=kind_filter)

    if anon_filter == "yes":
        rows = rows.filter(is_anonymous=True)
    elif anon_filter == "no":
        rows = rows.filter(is_anonymous=False)

    if sort_filter == "oldest":
        rows = rows.order_by("created_at")
    elif sort_filter == "status":
        rows = rows.order_by("status", "-created_at")
    else:
        rows = rows.order_by("-created_at")

    # Office breakdown list with counts and Bengali labels
    office_list = []
    for val, lbl in ComplaintSuggestion.Office.choices:
        cnt = ComplaintSuggestion.objects.filter(report_to=val).count()
        office_list.append({
            "value": val,
            "label": lbl,
            "count": cnt,
        })

    is_filtered = bool(q or status_filter or office_filter or kind_filter or anon_filter)

    return render(request, "adminpanel/complaints.html", shell(
        "complaints",
        rows=rows,
        total_count=total_count,
        submitted_count=submitted_count,
        routed_count=routed_count,
        in_review_count=in_review_count,
        resolved_count=resolved_count,
        closed_count=closed_count,
        completed_count=completed_count,
        complaint_count=complaint_count,
        suggestion_count=suggestion_count,
        anonymous_count=anonymous_count,
        identified_count=identified_count,
        resolution_rate=resolution_rate,
        q=q,
        status_filter=status_filter,
        office_filter=office_filter,
        kind_filter=kind_filter,
        anon_filter=anon_filter,
        sort_filter=sort_filter,
        is_filtered=is_filtered,
        filtered_count=rows.count(),
        office_list=office_list,
        offices=ComplaintSuggestion.Office.choices,
        statuses=ComplaintSuggestion.Status.choices,
        kinds=ComplaintSuggestion.Kind.choices,
    ))


@admin_required
def mark_seen(request):
    """Mark complaints or approvals as seen in session via AJAX or click."""
    kind = request.GET.get("type") or request.POST.get("type")

    if kind == "complaints":
        current_open_ids = list(ComplaintSuggestion.objects.exclude(
            status__in=[ComplaintSuggestion.Status.RESOLVED, ComplaintSuggestion.Status.CLOSED]
        ).values_list("pk", flat=True))
        seen = set(request.session.get("admin_seen_complaints", []))
        seen.update(current_open_ids)
        request.session["admin_seen_complaints"] = list(seen)
        request.session.modified = True
    elif kind == "approvals":
        current_pending_ids = list(FormFillup.objects.filter(
            approval_status__in=[FormFillup.ApprovalStatus.PENDING, FormFillup.ApprovalStatus.ACCOUNTS]
        ).values_list("pk", flat=True))
        seen = set(request.session.get("admin_seen_approvals", []))
        seen.update(current_pending_ids)
        request.session["admin_seen_approvals"] = list(seen)
        request.session.modified = True

    if request.headers.get("x-requested-with") == "XMLHttpRequest" or request.GET.get("format") == "json":
        return JsonResponse({"success": True})

    referer = request.META.get("HTTP_REFERER")
    if referer and ("adminpanel" in referer or "registrar" in referer):
        return redirect(referer)
    return redirect("adminpanel:dashboard")


@admin_required
def requests_queue(request):
    if request.method == "POST":
        kind = request.POST.get("kind")
        status = request.POST.get("status")
        model = {"leave": LeaveApplication, "house": HouseAllotment,
                 "vehicle": VehicleRequisition}.get(kind)
        if model and status in dict(RequestStatus.choices):
            row = get_object_or_404(model, pk=request.POST.get("row"))
            row.status = status
            if hasattr(row, "remarks"):
                row.remarks = request.POST.get("remarks", "").strip()
            row.save()
            AuditLog.record(request,
                            AuditLog.Action.APPROVE if status == "APPROVED"
                            else AuditLog.Action.REJECT, model.__name__, str(row))
            messages.success(request, "Request updated.")
        return redirect("adminpanel:requests")

    return render(request, "adminpanel/requests.html", shell(
        "requests",
        leaves=LeaveApplication.objects.select_related("teacher__user"),
        houses=HouseAllotment.objects.select_related("teacher__user"),
        vehicles=VehicleRequisition.objects.select_related("teacher__user"),
    ))


@admin_required
def student_applications(request):
    """Manage student certificate applications and configure available application services."""
    if request.method == "POST":
        action = request.POST.get("action")

        if action == "update_clearance":
            app_id = request.POST.get("app_id")
            app = get_object_or_404(CertificateApplication, pk=app_id)
            stage = request.POST.get("stage")
            new_status = request.POST.get("status")
            remarks = request.POST.get("remarks", "").strip()

            if stage == "dept":
                app.dept_clearance_status = new_status
                app.dept_remarks = remarks
                app.dept_cleared_by = request.user
                app.dept_cleared_at = timezone.now()
            elif stage == "hall":
                app.hall_clearance_status = new_status
                app.hall_remarks = remarks
                app.hall_cleared_by = request.user
                app.hall_cleared_at = timezone.now()
            elif stage == "library":
                app.library_clearance_status = new_status
                app.library_remarks = remarks
                app.library_cleared_by = request.user
                app.library_cleared_at = timezone.now()
            elif stage == "controller":
                app.controller_approval_status = new_status
                app.controller_remarks = remarks
                app.controller_approved_by = request.user
                app.controller_approved_at = timezone.now()
                if new_status == CertificateApplication.ClearanceStatus.APPROVED:
                    app.status = CertificateApplication.OverallStatus.APPROVED
                elif new_status == CertificateApplication.ClearanceStatus.REJECTED:
                    app.status = CertificateApplication.OverallStatus.REJECTED

            overall = request.POST.get("overall_status")
            if overall and overall in dict(CertificateApplication.OverallStatus.choices):
                app.status = overall

            app.save()
            AuditLog.record(request, AuditLog.Action.APPROVE if new_status == "APPROVED" else AuditLog.Action.UPDATE,
                            "CertificateApplication", f"Updated {stage} clearance for {app.tracking_no}")
            messages.success(request, f"Updated clearance for {app.tracking_no}.")

        elif action == "toggle_service":
            opt_id = request.POST.get("opt_id")
            opt = get_object_or_404(ApplicationType, pk=opt_id)
            opt.is_active = not opt.is_active
            opt.save()
            AuditLog.record(request, AuditLog.Action.UPDATE, "ApplicationType", f"Toggled {opt.code} to {opt.is_active}")
            messages.success(request, f"Service option '{opt.title}' updated.")

        elif action == "update_service_fee":
            opt_id = request.POST.get("opt_id")
            opt = get_object_or_404(ApplicationType, pk=opt_id)
            opt.regular_fee = float(request.POST.get("regular_fee", opt.regular_fee) or 0)
            opt.urgent_fee = float(request.POST.get("urgent_fee", opt.urgent_fee) or 500)
            opt.regular_days = int(request.POST.get("regular_days", opt.regular_days) or 10)
            opt.urgent_days = int(request.POST.get("urgent_days", opt.urgent_days) or 3)
            opt.save()
            messages.success(request, f"Fee & turnaround updated for '{opt.title}'.")

        return redirect("adminpanel:student_applications")

    apps_qs = CertificateApplication.objects.select_related("student__user", "student__program__department").order_by("-applied_at")
    status_filter = request.GET.get("status", "")
    if status_filter:
        apps_qs = apps_qs.filter(status=status_filter)

    urgency_filter = request.GET.get("urgency", "")
    if urgency_filter:
        apps_qs = apps_qs.filter(delivery_type=urgency_filter)

    service_options = ApplicationType.objects.all().order_by("order", "id")

    return render(request, "adminpanel/student_applications.html", shell(
        "student_applications",
        applications=apps_qs,
        service_options=service_options,
        status_filter=status_filter,
        urgency_filter=urgency_filter,
        status_choices=CertificateApplication.OverallStatus.choices,
    ))


# --------------------------------------------------------------------------
# System
# --------------------------------------------------------------------------
@admin_required
def users(request):
    if request.method == "POST":
        user = get_object_or_404(User, pk=request.POST.get("user"))
        action = request.POST.get("action")
        if action == "issue":
            code = f"{random.randint(0, 999999):06d}"
            AccessPasskey.objects.update_or_create(
                user=user,
                defaults={"code": code, "is_active": True,
                          "failed_attempts": 0, "locked_until": None},
            )
            AuditLog.record(request, AuditLog.Action.UPDATE, "AccessPasskey", user.email)
            messages.success(request, f"New passkey for {user.email}: {code}")
        elif action == "unlock":
            AccessPasskey.objects.filter(user=user).update(
                locked_until=None, failed_attempts=0)
            messages.success(request, f"Passkey unlocked for {user.email}.")
        elif action == "disable":
            AccessPasskey.objects.filter(user=user).update(is_active=False)
            messages.warning(request, f"Passkey disabled for {user.email}.")
        return redirect("adminpanel:users")

    rows = User.objects.select_related("passkey")
    role = request.GET.get("role", "")
    if role:
        rows = rows.filter(role=role)

    return render(request, "adminpanel/users.html", shell(
        "users", rows=rows, role=role,
        roles=[(value, label, User.objects.filter(role=value).count())
               for value, label in Role.choices],
    ))


@admin_required
def audit(request):
    if request.method == "POST":
        action_type = request.POST.get("action_type")  # delete_single | delete_all | delete_selected
        passkey_code = request.POST.get("passkey", "").strip()

        # 1. Admin Passkey Verification (with password fallback)
        admin_passkey = AccessPasskey.objects.filter(user=request.user).first()
        is_valid = False
        error_msg = ""

        if not passkey_code:
            error_msg = "অডিট লগ মুছতে অ্যাডমিন পাসকি প্রদান করা বাধ্যতামূলক।"
        elif admin_passkey and admin_passkey.is_active:
            if admin_passkey.is_locked:
                error_msg = "অতিরিক্ত ভুল চেষ্টার কারণে আপনার পাসকি সাময়িকভাবে লক হয়ে আছে। অনুগ্রহ করে কিছুক্ষণ পর চেষ্টা করুন।"
            elif admin_passkey.is_expired:
                error_msg = "আপনার পাসকির মেয়াদ উত্তীর্ণ হয়ে গেছে।"
            elif admin_passkey.code == passkey_code:
                admin_passkey.register_success()
                is_valid = True
            elif request.user.check_password(passkey_code):
                is_valid = True
            else:
                admin_passkey.register_failure()
                left = admin_passkey.attempts_left()
                error_msg = f"ভুল পাসকি প্রদান করা হয়েছে! (অবশিষ্ট সুযোগ: {left} বার)"
        elif request.user.check_password(passkey_code):
            is_valid = True
        else:
            error_msg = "প্রদত্ত পাসকি সঠিক নয়।"

        if not is_valid:
            messages.error(request, error_msg or "পাসকি যাচাইকরণ ব্যর্থ হয়েছে! ডেটাবেজ থেকে কোনো অডিট লগ মুছে ফেলা হয়নি।")
            return redirect("adminpanel:audit")

        # 2. Permanent deletion from database table
        if action_type == "delete_single":
            log_id = request.POST.get("log_id")
            deleted_count, _ = AuditLog.objects.filter(pk=log_id).delete()
            if deleted_count > 0:
                messages.success(request, f"অডিট লগ এন্ট্রি #{log_id} ডেটাবেজ থেকে স্থায়ীভাবে মুছে ফেলা হয়েছে।")
            else:
                messages.warning(request, f"অডিট লগ এন্ট্রি #{log_id} ডেটাবেজে পাওয়া যায়নি।")

        elif action_type == "delete_all":
            total_before = AuditLog.objects.count()
            deleted_count, _ = AuditLog.objects.all().delete()
            messages.success(request, f"সকল অডিট লগ (মোট {deleted_count}টি রেকর্ড) ডেটাবেজ থেকে সম্পূর্ণ ও স্থায়ীভাবে মুছে ফেলা হয়েছে।")

        elif action_type == "delete_selected":
            selected_ids = request.POST.getlist("selected_ids")
            if selected_ids:
                deleted_count, _ = AuditLog.objects.filter(pk__in=selected_ids).delete()
                messages.success(request, f"নির্বাচিত {deleted_count}টি অডিট লগ ডেটাবেজ থেকে স্থায়ীভাবে মুছে ফেলা হয়েছে।")
            else:
                messages.warning(request, "মুছে ফেলার জন্য কোনো অডিট লগ নির্বাচন করা হয়নি।")

        return redirect("adminpanel:audit")

    base_qs = AuditLog.objects.select_related("user")

    # Global KPI counts across database
    total_audits = AuditLog.objects.count()
    gate_pass_count = AuditLog.objects.filter(action=AuditLog.Action.GATE_PASS).count()
    gate_fail_count = AuditLog.objects.filter(action=AuditLog.Action.GATE_FAIL).count()
    crud_count = AuditLog.objects.filter(
        action__in=[AuditLog.Action.CREATE, AuditLog.Action.UPDATE, AuditLog.Action.DELETE]
    ).count()
    approval_count = AuditLog.objects.filter(
        action__in=[AuditLog.Action.APPROVE, AuditLog.Action.REJECT, AuditLog.Action.PUBLISH]
    ).count()

    # Search & filters
    q = request.GET.get("q", "").strip()
    action = request.GET.get("action", "").strip()

    rows = base_qs
    if q:
        rows = rows.filter(
            Q(entity__icontains=q)
            | Q(detail__icontains=q)
            | Q(ip_address__icontains=q)
            | Q(user__email__icontains=q)
            | Q(user__first_name__icontains=q)
            | Q(user__last_name__icontains=q)
        )

    if action:
        rows = rows.filter(action=action)

    filtered_count = rows.count()
    is_filtered = bool(q or action)

    # Action choices with live database counts
    action_counts = []
    for val, lbl in AuditLog.Action.choices:
        cnt = AuditLog.objects.filter(action=val).count()
        action_counts.append({
            "value": val,
            "label": lbl,
            "count": cnt,
        })

    return render(request, "adminpanel/audit.html", shell(
        "audit",
        rows=rows[:500],
        total_audits=total_audits,
        gate_pass_count=gate_pass_count,
        gate_fail_count=gate_fail_count,
        crud_count=crud_count,
        approval_count=approval_count,
        action=action,
        q=q,
        is_filtered=is_filtered,
        filtered_count=filtered_count,
        actions=AuditLog.Action.choices,
        action_counts=action_counts,
    ))


# --------------------------------------------------------------------------
# Residential Hall, Floor, Room & Seat Capacity Management (Admin / Registrar)
# --------------------------------------------------------------------------

def get_floor_name(floor_num):
    names = {
        0: ("নিচতলা", "Ground Floor"),
        1: ("১ম তলা", "1st Floor"),
        2: ("২য় তলা", "2nd Floor"),
        3: ("৩য় তলা", "3rd Floor"),
        4: ("৪র্থ তলা", "4th Floor"),
        5: ("৫ম তলা", "5th Floor"),
        6: ("৬ষ্ঠ তলা", "6th Floor"),
        7: ("৭ম তলা", "7th Floor"),
        8: ("৮ম তলা", "8th Floor"),
        9: ("৯ম তলা", "9th Floor"),
        10: ("১০ম তলা", "10th Floor"),
    }
    bn, en = names.get(floor_num, (f"{floor_num}ম তলা", f"{floor_num}th Floor"))
    return f"{bn} ({en})"


@admin_required
def halls(request):
    """
    List all residential halls and accommodation capacity summary.
    Admin / Registrar configures hall name, floor count, room count, and seat capacity.
    """
    hall_list = ResidentialHall.objects.select_related("provost").prefetch_related("floors", "rooms")
    provost_users = User.objects.filter(role__in=[Role.PROVOST, Role.TEACHER]).order_by("first_name", "last_name")

    total_halls = hall_list.count()
    total_floors = HallFloor.objects.count()
    total_rooms = HallRoom.objects.count()
    total_capacity = HallRoom.objects.aggregate(s=Sum("capacity"))["s"] or 0
    total_residents = HallStudent.objects.filter(allotment_type=HallStudent.AllotmentType.RESIDENTIAL).count()
    available_seats = max(0, total_capacity - total_residents)

    ctx = {
        "halls": hall_list,
        "provost_users": provost_users,
        "total_halls": total_halls,
        "total_floors": total_floors,
        "total_rooms": total_rooms,
        "total_capacity": total_capacity,
        "total_residents": total_residents,
        "available_seats": available_seats,
    }
    return render(request, "adminpanel/halls.html", shell("halls", **ctx))


@admin_required
def hall_create(request):
    """Create a new residential hall with option to batch-generate floors and rooms."""
    if request.method == "POST":
        name = request.POST.get("name", "").strip()
        name_en = request.POST.get("name_en", "").strip()
        code = request.POST.get("code", "").strip().upper()
        gender = request.POST.get("gender", "MALE")
        provost_id = request.POST.get("provost") or None
        total_floors = int(request.POST.get("total_floors", 4) or 4)
        rooms_per_floor = int(request.POST.get("rooms_per_floor", 10) or 10)
        capacity_per_room = int(request.POST.get("capacity_per_room", 4) or 4)
        auto_generate = request.POST.get("auto_generate") == "1"
        description = request.POST.get("description", "").strip()

        if not name or not code:
            messages.error(request, "হলের নাম (বাংলা) এবং ইউনিক কোড আবশ্যক।")
            return redirect("adminpanel:halls")

        if ResidentialHall.objects.filter(code=code).exists():
            messages.error(request, f"কোড '{code}' বিশিষ্ট হল ইতিমধ্যেই নিবন্ধিত রয়েছে।")
            return redirect("adminpanel:halls")

        provost = User.objects.filter(pk=provost_id).first() if provost_id else None

        hall = ResidentialHall.objects.create(
            name=name,
            name_en=name_en or name,
            code=code,
            gender=gender,
            provost=provost,
            total_floors=total_floors,
            description=description,
        )

        if auto_generate and total_floors > 0 and rooms_per_floor > 0:
            for f_idx in range(1, total_floors + 1):
                floor = HallFloor.objects.create(
                    hall=hall,
                    floor_number=f_idx,
                    name=get_floor_name(f_idx),
                    order=f_idx
                )
                for r in range(1, rooms_per_floor + 1):
                    room_num = f"{f_idx * 100 + r}"
                    HallRoom.objects.create(
                        hall=hall,
                        floor=floor,
                        room_number=room_num,
                        capacity=capacity_per_room,
                        room_type=HallRoom.RoomType.RESIDENTIAL,
                        is_active=True
                    )
            hall.total_rooms = hall.rooms.count()
            hall.total_seats = hall.rooms.aggregate(s=Sum("capacity"))["s"] or 0
            hall.save()

        AuditLog.record(request, AuditLog.Action.CREATE, "ResidentialHall", f"Created hall {hall.name} ({hall.code})")
        messages.success(request, f"আবাসিক হল '{hall.name}' সফলভাবে যুক্ত করা হয়েছে।")
        return redirect("adminpanel:hall_detail", pk=hall.pk)

    return redirect("adminpanel:halls")


@admin_required
def hall_detail(request, pk):
    """
    Detailed floor & room setup view for a specific residential hall.
    Admin / Registrar can manage floors, view rooms, add rooms, edit capacity, and batch generate.
    """
    hall = get_object_or_404(ResidentialHall.objects.select_related("provost"), pk=pk)
    floors = hall.floors.prefetch_related("rooms").order_by("order", "floor_number")
    provost_users = User.objects.filter(role__in=[Role.PROVOST, Role.TEACHER]).order_by("first_name", "last_name")

    total_rooms = hall.rooms.count()
    total_capacity = hall.rooms.aggregate(s=Sum("capacity"))["s"] or 0
    allocated_count = HallStudent.objects.filter(hall=hall, allotment_type=HallStudent.AllotmentType.RESIDENTIAL).count()
    vacant_count = max(0, total_capacity - allocated_count)

    # Get room occupant mapping for display
    residents = HallStudent.objects.filter(hall=hall, allotment_type=HallStudent.AllotmentType.RESIDENTIAL).select_related("student__user")
    room_residents_map = {}
    for r in residents:
        if r.room_no:
            room_residents_map.setdefault(r.room_no, []).append(r)

    # Build floor list with annotated room details
    floor_data = []
    for fl in floors:
        fl_rooms = []
        for rm in fl.rooms.all():
            occupants = room_residents_map.get(rm.room_number, [])
            fl_rooms.append({
                "room": rm,
                "occupants": occupants,
                "occupied_count": len(occupants),
                "vacant_count": max(0, rm.capacity - len(occupants)),
                "is_full": len(occupants) >= rm.capacity,
            })
        floor_data.append({
            "floor": fl,
            "rooms": fl_rooms,
            "rooms_count": len(fl_rooms),
            "capacity": sum(r["room"].capacity for r in fl_rooms),
            "allocated": sum(r["occupied_count"] for r in fl_rooms),
            "vacant": max(0, sum(r["room"].capacity for r in fl_rooms) - sum(r["occupied_count"] for r in fl_rooms)),
        })

    ctx = {
        "hall": hall,
        "floors": floor_data,
        "floor_models": floors,
        "provost_users": provost_users,
        "total_rooms": total_rooms,
        "total_capacity": total_capacity,
        "allocated_count": allocated_count,
        "vacant_count": vacant_count,
        "room_types": HallRoom.RoomType.choices,
    }
    return render(request, "adminpanel/hall_detail.html", shell("halls", **ctx))


@admin_required
def hall_edit(request, pk):
    """Edit residential hall metadata, provost assignment, code, and floor count."""
    hall = get_object_or_404(ResidentialHall, pk=pk)
    if request.method == "POST":
        hall.name = request.POST.get("name", "").strip() or hall.name
        hall.name_en = request.POST.get("name_en", "").strip() or hall.name_en

        # 1. Hall Code editing with duplicate check
        new_code = request.POST.get("code", "").strip().upper()
        if new_code and new_code != hall.code:
            if ResidentialHall.objects.filter(code=new_code).exclude(pk=hall.pk).exists():
                messages.error(request, f"কোড '{new_code}' বিশিষ্ট অন্য একটি হল ইতিমধ্যেই নিবন্ধিত রয়েছে। অন্য একটি কোড ব্যবহার করুন।")
                return redirect("adminpanel:hall_edit", pk=hall.pk)
            hall.code = new_code

        hall.gender = request.POST.get("gender", hall.gender)
        provost_id = request.POST.get("provost") or None
        hall.provost = User.objects.filter(pk=provost_id).first() if provost_id else None

        # 2. Floor number configuration & synchronization
        target_floors = int(request.POST.get("total_floors", hall.total_floors) or hall.total_floors)
        hall.total_floors = max(1, target_floors)
        hall.description = request.POST.get("description", "").strip()

        sync_floors = request.POST.get("sync_floors") == "1"
        include_ground = request.POST.get("include_ground") == "1"

        if sync_floors:
            # Desired floor numbers list
            desired_floor_numbers = []
            if include_ground:
                desired_floor_numbers.append(0)
            desired_floor_numbers.extend(list(range(1, hall.total_floors + 1)))

            # Delete floors not in desired list if they have no active residents
            for fl in list(hall.floors.all()):
                if fl.floor_number not in desired_floor_numbers:
                    if fl.allocated_seats > 0:
                        messages.warning(request, f"ফ্লোর '{fl.name}'-এ শিক্ষার্থী বরাদ্দ থাকায় সেটি অপসারণ করা হয়নি।")
                    else:
                        fl.rooms.all().delete()
                        fl.delete()

            # Ensure desired floors exist
            for f_idx in desired_floor_numbers:
                fl, created = HallFloor.objects.get_or_create(
                    hall=hall,
                    floor_number=f_idx,
                    defaults={"name": get_floor_name(f_idx), "order": f_idx}
                )
                if created:
                    # Auto-create sample rooms (10 rooms with capacity 4) for newly created floor
                    for r in range(1, 11):
                        room_num = f"{f_idx * 100 + r}" if f_idx > 0 else f"G{r:02d}"
                        HallRoom.objects.get_or_create(
                            hall=hall,
                            floor=fl,
                            room_number=room_num,
                            defaults={"capacity": 4, "room_type": HallRoom.RoomType.RESIDENTIAL, "is_active": True}
                        )

        hall.total_floors = hall.floors.count() if hall.floors.exists() else hall.total_floors
        hall.total_rooms = hall.rooms.count()
        hall.total_seats = hall.rooms.aggregate(s=Sum("capacity"))["s"] or 0
        hall.save()

        AuditLog.record(request, AuditLog.Action.UPDATE, "ResidentialHall", f"Updated hall {hall.name} ({hall.code}) floors={hall.total_floors}")
        messages.success(request, f"হল '{hall.name}' ({hall.code}) এর তথ্য ও ফ্লোর সংখ্যা ({hall.total_floors}টি তলা) সফলভাবে আপডেট হয়েছে।")
        return redirect("adminpanel:hall_detail", pk=hall.pk)

    provost_users = User.objects.filter(role__in=[Role.PROVOST, Role.TEACHER]).order_by("first_name", "last_name")
    has_ground = hall.floors.filter(floor_number=0).exists()
    ctx = {
        "hall": hall,
        "provost_users": provost_users,
        "has_ground": has_ground,
    }
    return render(request, "adminpanel/hall_edit.html", shell("halls", **ctx))


@admin_required
def hall_floor_add(request, pk):
    """Add a new custom floor to a hall."""
    hall = get_object_or_404(ResidentialHall, pk=pk)
    if request.method == "POST":
        floor_number = int(request.POST.get("floor_number", 1) or 1)
        name = request.POST.get("name", "").strip() or get_floor_name(floor_number)
        order = int(request.POST.get("order", floor_number) or floor_number)
        rooms_to_create = int(request.POST.get("rooms_to_create", 0) or 0)
        capacity_per_room = int(request.POST.get("capacity_per_room", 4) or 4)

        if HallFloor.objects.filter(hall=hall, floor_number=floor_number).exists():
            messages.error(request, f"ফ্লোর নম্বর {floor_number} ইতিমধ্যেই এই হলে বিদ্যমান রয়েছে।")
            return redirect("adminpanel:hall_detail", pk=hall.pk)

        floor = HallFloor.objects.create(
            hall=hall,
            floor_number=floor_number,
            name=name,
            order=order,
        )

        if rooms_to_create > 0:
            for r in range(1, rooms_to_create + 1):
                room_num = f"{floor_number * 100 + r}" if floor_number > 0 else f"G{r:02d}"
                HallRoom.objects.get_or_create(
                    hall=hall,
                    floor=floor,
                    room_number=room_num,
                    defaults={
                        "capacity": capacity_per_room,
                        "room_type": HallRoom.RoomType.RESIDENTIAL,
                        "is_active": True,
                    }
                )

        hall.total_floors = hall.floors.count()
        hall.total_rooms = hall.rooms.count()
        hall.total_seats = hall.rooms.aggregate(s=Sum("capacity"))["s"] or 0
        hall.save()

        AuditLog.record(request, AuditLog.Action.CREATE, "HallFloor", f"Added floor {floor.name} to {hall.name}")
        messages.success(request, f"নতুন ফ্লোর '{floor.name}' সফলভাবে যুক্ত করা হয়েছে।")
        return redirect("adminpanel:hall_detail", pk=hall.pk)

    return redirect("adminpanel:hall_detail", pk=hall.pk)


@admin_required
def hall_batch_generate(request, pk):
    """
    Batch builder / generator for floors and rooms in a hall.
    Admin/Registrar decides floor count, rooms per floor, and seat capacity per room.
    """
    hall = get_object_or_404(ResidentialHall, pk=pk)
    if request.method == "POST":
        floors_count = int(request.POST.get("floors_count", 4) or 4)
        rooms_per_floor = int(request.POST.get("rooms_per_floor", 10) or 10)
        capacity_per_room = int(request.POST.get("capacity_per_room", 4) or 4)
        include_ground = request.POST.get("include_ground") == "1"
        clear_existing = request.POST.get("clear_existing") == "1"

        if clear_existing:
            # Delete rooms that do not have active allocated students
            allocated_room_nos = set(HallStudent.objects.filter(hall=hall, allotment_type=HallStudent.AllotmentType.RESIDENTIAL).values_list("room_no", flat=True))
            hall.rooms.exclude(room_number__in=allocated_room_nos).delete()
            # Delete empty floors
            for fl in hall.floors.all():
                if fl.rooms.count() == 0:
                    fl.delete()

        # Determine floor list
        indices = []
        if include_ground:
            indices.append(0)
        indices.extend(list(range(1, floors_count + 1)))

        created_rooms = 0
        for f_idx in indices:
            floor, _ = HallFloor.objects.get_or_create(
                hall=hall,
                floor_number=f_idx,
                defaults={"name": get_floor_name(f_idx), "order": f_idx}
            )
            for r in range(1, rooms_per_floor + 1):
                room_num = f"{f_idx * 100 + r}" if f_idx > 0 else f"G{r:02d}"
                room, created = HallRoom.objects.get_or_create(
                    hall=hall,
                    room_number=room_num,
                    defaults={
                        "floor": floor,
                        "capacity": capacity_per_room,
                        "room_type": HallRoom.RoomType.RESIDENTIAL,
                        "is_active": True
                    }
                )
                if not created:
                    room.floor = floor
                    room.capacity = capacity_per_room
                    room.save()
                created_rooms += 1

        hall.total_floors = hall.floors.count()
        hall.total_rooms = hall.rooms.count()
        hall.total_seats = hall.rooms.aggregate(s=Sum("capacity"))["s"] or 0
        hall.save()

        AuditLog.record(
            request,
            AuditLog.Action.CREATE,
            "HallRoom",
            f"Batch generated {created_rooms} rooms for hall {hall.name} ({capacity_per_room} seats/room)"
        )
        messages.success(
            request,
            f"সফলভাবে {len(indices)}টি ফ্লোর এবং মোট {hall.total_rooms}টি রুম (প্রতিটিতে {capacity_per_room} সিট ধারণক্ষমতা) কনফিগার করা হয়েছে।"
        )

    return redirect("adminpanel:hall_detail", pk=hall.pk)


@admin_required
def hall_room_add(request, pk):
    """Add a single custom room to a hall floor."""
    hall = get_object_or_404(ResidentialHall, pk=pk)
    if request.method == "POST":
        floor_id = request.POST.get("floor")
        room_number = request.POST.get("room_number", "").strip()
        capacity = int(request.POST.get("capacity", 4) or 4)
        room_type = request.POST.get("room_type", HallRoom.RoomType.RESIDENTIAL)
        notes = request.POST.get("notes", "").strip()

        if not room_number:
            messages.error(request, "কক্ষ নম্বর অবশ্যই দিতে হবে।")
            return redirect("adminpanel:hall_detail", pk=hall.pk)

        if HallRoom.objects.filter(hall=hall, room_number=room_number).exists():
            messages.error(request, f"কক্ষ নম্বর '{room_number}' এই হলে ইতিমধ্যেই বিদ্যমান।")
            return redirect("adminpanel:hall_detail", pk=hall.pk)

        floor = HallFloor.objects.filter(hall=hall, pk=floor_id).first() if floor_id else None

        HallRoom.objects.create(
            hall=hall,
            floor=floor,
            room_number=room_number,
            capacity=capacity,
            room_type=room_type,
            notes=notes,
            is_active=True
        )

        hall.total_rooms = hall.rooms.count()
        hall.total_seats = hall.rooms.aggregate(s=Sum("capacity"))["s"] or 0
        hall.save()

        AuditLog.record(request, AuditLog.Action.CREATE, "HallRoom", f"Added room {room_number} to {hall.name}")
        messages.success(request, f"কক্ষ {room_number} ({capacity} সিট) সফলভাবে যুক্ত করা হয়েছে।")

    return redirect("adminpanel:hall_detail", pk=hall.pk)


@admin_required
def hall_room_edit(request, room_pk):
    """Edit room capacity, number, type, or active state."""
    room = get_object_or_404(HallRoom.objects.select_related("hall"), pk=room_pk)
    hall = room.hall
    if request.method == "POST":
        room_number = request.POST.get("room_number", "").strip()
        capacity = int(request.POST.get("capacity", room.capacity) or room.capacity)
        floor_id = request.POST.get("floor")
        room_type = request.POST.get("room_type", room.room_type)
        is_active = request.POST.get("is_active") == "1"
        notes = request.POST.get("notes", "").strip()

        if room_number and room_number != room.room_number:
            if HallRoom.objects.filter(hall=hall, room_number=room_number).exclude(pk=room.pk).exists():
                messages.error(request, f"কক্ষ নম্বর '{room_number}' ইতিমধ্যেই বিদ্যমান।")
                return redirect("adminpanel:hall_detail", pk=hall.pk)
            # Update any allocated students room_no
            HallStudent.objects.filter(hall=hall, room_no=room.room_number).update(room_no=room_number)
            room.room_number = room_number

        if floor_id:
            room.floor = HallFloor.objects.filter(hall=hall, pk=floor_id).first()

        room.capacity = max(1, capacity)
        room.room_type = room_type
        room.is_active = is_active
        room.notes = notes
        room.save()

        hall.total_seats = hall.rooms.aggregate(s=Sum("capacity"))["s"] or 0
        hall.save()

        AuditLog.record(request, AuditLog.Action.UPDATE, "HallRoom", f"Updated room {room.room_number} capacity={room.capacity}")
        messages.success(request, f"কক্ষ {room.room_number}-এর ধারণক্ষমতা ও তথ্য সফলভাবে আপডেট হয়েছে।")

    return redirect("adminpanel:hall_detail", pk=hall.pk)


@admin_required
def hall_room_delete(request, room_pk):
    """Delete room after checking student occupancy."""
    room = get_object_or_404(HallRoom.objects.select_related("hall"), pk=room_pk)
    hall = room.hall
    if request.method == "POST":
        if room.allocated_count > 0:
            messages.error(request, f"কক্ষ {room.room_number}-এ বর্তমানে শিক্ষার্থী বরাদ্দ রয়েছে। প্রথমে শিক্ষার্থীদের অন্য কক্ষে স্থানান্তর করুন।")
            return redirect("adminpanel:hall_detail", pk=hall.pk)

        room_num = room.room_number
        room.delete()

        hall.total_rooms = hall.rooms.count()
        hall.total_seats = hall.rooms.aggregate(s=Sum("capacity"))["s"] or 0
        hall.save()

        AuditLog.record(request, AuditLog.Action.DELETE, "HallRoom", f"Deleted room {room_num} from {hall.name}")
        messages.success(request, f"কক্ষ {room_num} মুছে ফেলা হয়েছে।")

    return redirect("adminpanel:hall_detail", pk=hall.pk)


@admin_required
def hall_floor_delete(request, floor_pk):
    """Delete a floor and its vacant rooms."""
    floor = get_object_or_404(HallFloor.objects.select_related("hall"), pk=floor_pk)
    hall = floor.hall
    if request.method == "POST":
        if floor.allocated_seats > 0:
            messages.error(request, f"{floor.name}-এ শিক্ষার্থীদের সিট বরাদ্দ রয়েছে। ফ্লোর মোছার আগে শিক্ষার্থীদের অন্য ফ্লোরে স্থানান্তর করুন।")
            return redirect("adminpanel:hall_detail", pk=hall.pk)

        floor_name = floor.name
        floor.delete()

        hall.total_floors = hall.floors.count()
        hall.total_rooms = hall.rooms.count()
        hall.total_seats = hall.rooms.aggregate(s=Sum("capacity"))["s"] or 0
        hall.save()

        AuditLog.record(request, AuditLog.Action.DELETE, "HallFloor", f"Deleted floor {floor_name} from {hall.name}")
        messages.success(request, f"ফ্লোর '{floor_name}' সফলভাবে মুছে ফেলা হয়েছে।")

    return redirect("adminpanel:hall_detail", pk=hall.pk)


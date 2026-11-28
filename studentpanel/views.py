"""Student Panel (Proposal section 7.1)."""

import os
import random
from functools import wraps

from django.contrib import messages
from django.contrib.auth import logout
from django.db.models import Avg, Count, Q  # noqa: F401 - Q used in form builder
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from academics.models import (RECEIPT_EXTENSIONS, RECEIPT_MAX_BYTES, YEAR_CHOICES,
                              AdmitCard, ClassRoutine, CourseOffer, Enrollment,
                              EnrollmentDeadline, FeePayment, FormFillup, Marks,
                              Student)
from accounts.models import AuditLog, Role
from portal.models import (ApplicationType, Award, CertificateApplication,
                           ComplaintSuggestion, CourseFeedback, Event, Notice,
                           NoticeDismissal)

from .context_processors import mark_seen


def student_required(view):
    """Only a signed-in student reaches these pages (RBAC, Proposal section 6)."""

    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if request.user.role != Role.STUDENT:
            messages.error(request, "The Student Panel is only open to student accounts.")
            return redirect("accounts:gate")
        student = Student.objects.filter(user=request.user).select_related(
            "program__department").first()
        if student is None:
            # Give up the gate clearance first. The gate sends a cleared user
            # straight back to their role's panel, so redirecting while still
            # cleared would bounce between the two views forever.
            logout(request)
            messages.error(request, "No student record is linked to this account yet.")
            return redirect("accounts:gate")
        return view(request, student, *args, **kwargs)

    return wrapper


# Bangla ordinals and digits for the printed examination form.
BANGLA_ORDINAL = {1: "১ম", 2: "২য়", 3: "৩য়", 4: "৪র্থ", 5: "৫ম"}
BANGLA_DIGITS = str.maketrans("0123456789", "০১২৩৪৫৬৭৮৯")


def deadlines_for(student, open_only=True):
    """Form fill-up windows declared for this student's own cohort.

    A window is matched on degree level, year of study and semester, so a
    4th-year 1st-semester student only ever sees 4th-year 1st-semester
    notices. `Student.level` holds the year of study, which the deadline
    calls `year`.
    """
    windows = EnrollmentDeadline.objects.filter(
        level=student.program.degree_level,
        year=student.level,
        semester=student.semester,
    )
    return windows.filter(is_open=True) if open_only else windows


def shell(student, active, **extra):
    """Context every Student Panel page needs."""
    ctx = {
        "student": student,
        "active": active,
        # Notices this student can still see - hidden ones drop off the badge.
        "notice_count": Notice.objects.filter(
            is_published=True, audience__in=["ALL", "STUDENT"]
        ).exclude(dismissals__student=student).count(),
        # `fillup_alert` (the red dot) comes from
        # studentpanel.context_processors.alerts - it needs the session, which
        # this helper never sees. Setting it here would shadow that value.
    }
    ctx.update(extra)
    return ctx


# --------------------------------------------------------------------------
# Dashboard
# --------------------------------------------------------------------------
@student_required
def dashboard(request, student):
    notices = Notice.objects.filter(
        is_published=True, audience__in=["ALL", "STUDENT"]
    ).exclude(dismissals__student=student)[:4]
    enrollments = Enrollment.objects.filter(
        student=student, status=Enrollment.Status.ENROLLED
    ).select_related("offer__course", "offer__teacher__user")
    open_deadline = deadlines_for(student).first()
    fillups = FormFillup.objects.filter(student=student).order_by("-applied_at")
    fillup = fillups.first()
    dues = FormFillup.objects.filter(
        student=student, payment_status=FormFillup.PaymentStatus.UNPAID).count()

    active_courses = []
    if enrollments.exists():
        for e in enrollments:
            active_courses.append({
                "code": e.offer.course.course_code,
                "title": e.offer.course.title,
                "credit": e.offer.course.credit,
                "teacher": e.offer.teacher.user.display_name if e.offer.teacher else "Faculty Member",
                "type": e.offer.course.get_course_type_display(),
            })
    elif fillup and fillup.courses.exists():
        for co in fillup.courses.select_related("course", "teacher__user").all():
            active_courses.append({
                "code": co.course.course_code,
                "title": co.course.title,
                "credit": co.course.credit,
                "teacher": co.teacher.user.display_name if co.teacher else "Faculty Member",
                "type": co.course.get_course_type_display(),
            })

    total_credits = sum(float(c["credit"]) for c in active_courses) if active_courses else (
        sum(float(e.offer.course.credit) for e in enrollments)
    )

    admit_card = AdmitCard.objects.filter(student=student, is_released=True).first()

    return render(request, "studentpanel/dashboard.html", shell(
        student, "dashboard",
        notices=notices,
        enrollments=enrollments[:5],
        active_courses=active_courses[:6],
        enrolled_total=len(active_courses) if active_courses else enrollments.count(),
        events=Event.objects.filter(is_published=True, start_at__gte=timezone.now())[:4],
        open_deadline=open_deadline,
        fillup=fillup,
        dues=dues,
        cgpa=student.cgpa,
        credits=total_credits,
        admit_card=admit_card,
    ))


# --------------------------------------------------------------------------
# Profile & identity
# --------------------------------------------------------------------------
@student_required
def profile(request, student):
    if request.method == "POST":
        action = request.POST.get("action", "upload_photo")
        if action == "upload_photo":
            photo = request.FILES.get("photo")
            if not photo:
                messages.error(request, "Please choose an image file to upload.")
                return redirect("studentpanel:profile")

            max_size = 5 * 1024 * 1024
            if photo.size > max_size:
                messages.error(request, "File size must not exceed 5 MB.")
                return redirect("studentpanel:profile")

            ext = os.path.splitext(photo.name)[1].lower()
            if ext not in [".jpg", ".jpeg", ".png", ".webp"]:
                messages.error(request, "Invalid image format. Allowed formats: JPG, PNG, WebP.")
                return redirect("studentpanel:profile")

            user = request.user
            if user.photo:
                try:
                    old_path = user.photo.path
                    if os.path.exists(old_path) and "avatars" in old_path and not old_path.endswith("formal.png"):
                        os.remove(old_path)
                except Exception:
                    pass

            user.photo = photo
            user.save(update_fields=["photo"])
            student.photo_url = user.photo.url
            student.save(update_fields=["photo_url"])
            AuditLog.record(request, AuditLog.Action.UPDATE, "User", f"Uploaded profile photo ({photo.name})")
            messages.success(request, "Profile picture updated successfully!")
            return redirect("studentpanel:profile")

        elif action == "remove_photo":
            user = request.user
            if user.photo:
                try:
                    old_path = user.photo.path
                    if os.path.exists(old_path) and "avatars" in old_path and not old_path.endswith("formal.png"):
                        os.remove(old_path)
                except Exception:
                    pass
                user.photo = None
                user.save(update_fields=["photo"])

            student.photo_url = ""
            student.save(update_fields=["photo_url"])
            AuditLog.record(request, AuditLog.Action.UPDATE, "User", "Removed profile photo")
            messages.success(request, "Profile picture removed successfully.")
            return redirect("studentpanel:profile")

    return render(request, "studentpanel/profile.html", shell(student, "profile"))


@student_required
def guardian(request, student):
    if request.method == "POST":
        for field in ["guardian_name", "guardian_relation", "guardian_contact",
                      "guardian_occupation", "contact_no", "present_address",
                      "permanent_address", "blood_group",
                      "name_bn", "father_name", "father_name_bn",
                      "mother_name", "mother_name_bn"]:
            setattr(student, field, request.POST.get(field, "").strip())
        # Only accept a religion from the defined list.
        religion = request.POST.get("religion", "").strip()
        if religion in dict(Student.Religion.choices) or religion == "":
            student.religion = religion
        student.save()
        AuditLog.record(request, AuditLog.Action.UPDATE, "Student", "guardian details")
        messages.success(request, "Guardian and personal details updated.")
        return redirect("studentpanel:guardian")
    return render(request, "studentpanel/guardian.html", shell(
        student, "guardian", religions=Student.Religion.choices))


@student_required
def bank(request, student):
    if request.method == "POST":
        student.bank_name = request.POST.get("bank_name", "").strip()
        student.bank_branch = request.POST.get("bank_branch", "").strip()
        student.bank_account_no = request.POST.get("bank_account_no", "").strip()
        student.save()
        messages.success(request, "Bank account details saved for stipend disbursement.")
        return redirect("studentpanel:bank")
    return render(request, "studentpanel/bank.html", shell(student, "bank"))


@student_required
def id_card(request, student):
    # The card is valid for the nominal length of the programme.
    return render(request, "studentpanel/id_card.html", shell(
        student, "id_card",
        valid_until=student.batch_year + student.program.duration_years,
    ))


@student_required
def network(request, student):
    return render(request, "studentpanel/network.html", shell(student, "network"))


@student_required
def email(request, student):
    return render(request, "studentpanel/email.html", shell(student, "email"))


# --------------------------------------------------------------------------
# Academics
# --------------------------------------------------------------------------
@student_required
def notices(request, student):
    if request.method == "POST":
        action = request.POST.get("action")
        category = request.POST.get("category", "")
        next_page = request.POST.get("next", "")

        if action in ("delete_all", "dismiss_all", "hide_all"):
            # Permanently delete/dismiss all matching notices from this student's board
            qs = Notice.objects.filter(is_published=True, audience__in=["ALL", "STUDENT"])
            if category:
                qs = qs.filter(category=category)
            existing = set(NoticeDismissal.objects.filter(student=student).values_list("notice_id", flat=True))
            to_create = [NoticeDismissal(student=student, notice=n) for n in qs if n.pk not in existing]
            if to_create:
                NoticeDismissal.objects.bulk_create(to_create)
                messages.success(request, "All notices deleted from your board.")
            else:
                messages.info(request, "No notices to delete.")

        else:
            # action in ("delete", "dismiss", "hide")
            notice = get_object_or_404(
                Notice, pk=request.POST.get("notice"),
                is_published=True, audience__in=["ALL", "STUDENT"])
            NoticeDismissal.objects.get_or_create(student=student, notice=notice)
            messages.success(request, "Notice deleted from your board.")

        if next_page == "dashboard":
            return redirect("studentpanel:dashboard")

        if category:
            return redirect(f"/student/notices/?category={category}")
        return redirect("studentpanel:notices")

    mark_seen(request, student)          # opening the board clears the red dot
    hidden_ids = set(NoticeDismissal.objects.filter(student=student)
                     .values_list("notice_id", flat=True))

    qs = Notice.objects.filter(is_published=True, audience__in=["ALL", "STUDENT"]).exclude(pk__in=hidden_ids)
    category = request.GET.get("category", "")
    if category:
        qs = qs.filter(category=category)

    return render(request, "studentpanel/notices.html", shell(
        student, "notices", notices=qs, category=category,
        categories=Notice.Category.choices,
        # Form fill-up windows declared for this student's cohort, shown at the
        # top of the board so the notice reaches them where they look for news.
        fillup_notices=deadlines_for(student),
        applied_to=set(FormFillup.objects.filter(student=student)
                       .values_list("deadline_id", flat=True)),
    ))


@student_required
def admit_card(request, student):
    cards = AdmitCard.objects.filter(
        student=student, is_released=True).select_related("deadline", "student__program__department", "student__user")
    selected = cards.filter(pk=request.GET.get("card")).first() or cards.first()
    return render(request, "studentpanel/admit_card.html", shell(
        student, "admit_card", cards=cards, card=selected,
        rows=selected.display_courses if selected else [],
    ))


@student_required
def results(request, student):
    rows = Marks.objects.filter(
        enrollment__student=student, is_published=True
    ).select_related("enrollment__offer__course", "enrollment__offer__teacher__user")

    level = request.GET.get("level", "")
    semester = request.GET.get("semester", "")
    if level:
        rows = rows.filter(enrollment__offer__year=level)
    if semester:
        rows = rows.filter(enrollment__offer__semester=semester)

    credits = sum(float(r.enrollment.offer.course.credit) for r in rows)
    points = sum(float(r.enrollment.offer.course.credit) * float(r.gpa or 0) for r in rows)

    return render(request, "studentpanel/results.html", shell(
        student, "results", rows=rows, level=level, semester=semester,
        gpa=round(points / credits, 2) if credits else 0.00,
        credits=credits, cgpa=student.cgpa,
        levels=range(1, 5), semesters=range(1, 3),
    ))


@student_required
def enrollments(request, student):
    if request.method == "POST":
        offer = get_object_or_404(CourseOffer, pk=request.POST.get("offer"), is_active=True)
        action = request.POST.get("action")
        if action == "cancel":
            Enrollment.objects.filter(student=student, offer=offer).update(
                status=Enrollment.Status.CANCELLED)
            messages.warning(request, f"Enrollment cancelled for {offer.course.course_code}.")
        elif offer.seats_left <= 0:
            messages.error(request, f"{offer.course.course_code} has no seats left.")
        else:
            Enrollment.objects.update_or_create(
                student=student, offer=offer,
                defaults={"status": Enrollment.Status.ENROLLED,
                          "enrollment_date": timezone.localdate()})
            AuditLog.record(request, AuditLog.Action.CREATE, "Enrollment",
                            offer.course.course_code)
            messages.success(request, f"Enrolled in {offer.course.course_code}.")
        return redirect("studentpanel:enrollments")

    mine = Enrollment.objects.filter(student=student).select_related(
        "offer__course", "offer__teacher__user")
    taken = set(mine.filter(status=Enrollment.Status.ENROLLED).values_list("offer_id", flat=True))
    available = CourseOffer.objects.filter(
        # Student.level is the year of study, which the offer now calls `year`.
        is_active=True, year=student.level, semester=student.semester,
        course__department=student.program.department,
    ).exclude(pk__in=taken).select_related("course", "teacher__user")

    return render(request, "studentpanel/enrollments.html", shell(
        student, "enrollments", mine=mine, available=available,
        deadline=deadlines_for(student).first(),
        routine=ClassRoutine.objects.filter(offer_id__in=taken).select_related("offer__course"),
    ))


@student_required
def form_fillup(request, student):
    if request.method == "POST":
        # Look the window up within this student's own cohort, so a posted id
        # from another year or semester can never be applied to. Closed windows
        # stay reachable here, otherwise withdrawing an old application would
        # 404; the apply branch below still checks the window is open.
        deadline = get_object_or_404(
            deadlines_for(student, open_only=False), pk=request.POST.get("deadline"))
        if request.POST.get("action") == "cancel":
            FormFillup.objects.filter(
                student=student, deadline=deadline,
                approval_status=FormFillup.ApprovalStatus.PENDING).delete()
            messages.warning(request, "Form fill-up application withdrawn.")
        else:
            if not deadline.is_applicable:
                messages.error(request, deadline.closed_notice)
                return redirect("studentpanel:form_fillup")
            late = deadline.window_state == "Late window"
            amount = deadline.fee_amount + (deadline.late_fee_amount if late else 0)
            FormFillup.objects.get_or_create(
                student=student, deadline=deadline,
                defaults={
                    "invoice_no": f"JSTU-{timezone.now():%Y%m}-{random.randint(10000, 99999)}",
                    "amount": amount, "is_late": late,
                },
            )
            AuditLog.record(request, AuditLog.Action.CREATE, "FormFillup", deadline.exam_title)
            messages.success(request, "Form fill-up submitted. Pay the invoice to continue.")
        return redirect("studentpanel:form_fillup")

    mark_seen(request, student)          # opening the form clears the red dot
    fillups = (FormFillup.objects.filter(student=student)
               .select_related("deadline")
               .prefetch_related("courses__course"))
    # The most recent application - its courses are what the side panel lists.
    current = fillups.first()
    form_courses = list(current.courses.select_related("course")) if current else []
    return render(request, "studentpanel/form_fillup.html", shell(
        student, "form_fillup",
        deadlines=deadlines_for(student),
        fillups=fillups,
        current_form=current,
        form_courses=form_courses,
        total_credit=sum(o.course.credit for o in form_courses),
    ))


@student_required
def form_fillup_action(request, student, pk):
    """The examination form itself - pre-filled, with a course drawer."""
    deadline = get_object_or_404(deadlines_for(student, open_only=False), pk=pk)
    fillup = FormFillup.objects.filter(student=student, deadline=deadline).first()

    # Once the late period has passed there is no self-service route left, so
    # "Apply now" must not open a form the student cannot submit. An
    # application already on file stays readable - the student can still see
    # what they sent - but the POST guard below refuses any change to it.
    if not deadline.is_applicable and fillup is None:
        messages.error(request, deadline.closed_notice)
        return redirect("studentpanel:form_fillup")

    if request.method == "POST":
        action = request.POST.get("action")

        # Signature upload / replacement, saved on the student for reuse.
        if action == "signature":
            upload = request.FILES.get("signature")
            if upload:
                if student.signature:
                    student.signature.delete(save=False)
                student.signature = upload
                student.save(update_fields=["signature"])
                messages.success(request, "Signature saved. It will be reused next time.")
            else:
                messages.error(request, "Choose an image of your signature first.")
                return redirect("studentpanel:form_fillup_action", pk=deadline.pk)
            # Falls through, so courses picked before the upload are kept too.

        if not deadline.is_applicable:
            messages.error(request, deadline.closed_notice)
            return redirect("studentpanel:form_fillup")
        state = deadline.window_state

        # Uploading a signature on an untouched form should not raise an
        # invoice; only create one once there is something to record.
        if fillup is None and action == "signature" and not request.POST.getlist("courses"):
            return redirect("studentpanel:form_fillup_action", pk=deadline.pk)

        if fillup is None:
            late = state == "Late window"
            fillup = FormFillup.objects.create(
                student=student, deadline=deadline,
                invoice_no=f"JSTU-{timezone.now():%Y%m}-{random.randint(10000, 99999)}",
                amount=deadline.fee_amount + (deadline.late_fee_amount if late else 0),
                is_late=late,
            )

        # Only offers from this student's own department may be listed.
        picked = request.POST.getlist("courses")
        fillup.courses.set(CourseOffer.objects.filter(
            pk__in=picked, course__department=student.program.department))
        fillup.signed = bool(request.POST.get("include_signature")) and bool(student.signature)
        picked_type = request.POST.get("examinee_type", "")
        if picked_type in dict(FormFillup.ExamineeType.choices) or picked_type == "":
            fillup.examinee_type = picked_type

        if action == "done":
            fillup.is_submitted = True
            fillup.save(update_fields=["signed", "is_submitted", "examinee_type"])
            AuditLog.record(request, AuditLog.Action.CREATE, "FormFillup", deadline.exam_title)
            return redirect("studentpanel:form_fillup_payment", pk=fillup.pk)

        fillup.save(update_fields=["signed", "is_submitted", "examinee_type"])
        if action != "signature":
            messages.success(request, "Form saved. You can come back and finish it later.")
        return redirect("studentpanel:form_fillup_action", pk=deadline.pk)

    # Every offer in the student's department, filtered to year/semester in the
    # drawer by the browser - there are few enough to send at once. Already
    # chosen offers are included even if since deactivated, otherwise a saved
    # row would come back blank.
    chosen_ids = list(fillup.courses.values_list("pk", flat=True)) if fillup else []
    offers = CourseOffer.objects.filter(
        Q(is_active=True) | Q(pk__in=chosen_ids),
        course__department=student.program.department,
    ).select_related("course").order_by("course__course_code")
    catalogue = [{
        "id": o.pk, "code": o.course.course_code, "title": o.course.title,
        "credit": str(o.course.credit), "year": o.year, "semester": o.semester,
    } for o in offers]

    return render(request, "studentpanel/form_fillup_action.html", {
        "student": student, "deadline": deadline, "fillup": fillup,
        "catalogue": catalogue,
        "chosen_ids": chosen_ids,
        "years": YEAR_CHOICES, "semesters": [1, 2, 3],
        "year_bn": BANGLA_ORDINAL.get(deadline.year, deadline.year),
        "semester_bn": BANGLA_ORDINAL.get(deadline.semester, deadline.semester),
        "calendar_year_bn": str(deadline.calendar_year).translate(BANGLA_DIGITS),
    })


@student_required
def form_fillup_payment(request, student, pk):
    """Pay at the bank counter, then upload the slip for the Accounts Office.

    Uploading marks the invoice paid straight away so the student is not
    blocked, but the payment itself stays `Pending` until Accounts opens the
    slip and verifies it.
    """
    fillup = get_object_or_404(FormFillup, pk=pk, student=student)
    payment = fillup.payments.first()          # newest, per FeePayment.Meta

    if request.method == "POST":
        upload = request.FILES.get("receipt")
        if upload is None:
            messages.error(request, "Choose a photo or PDF of your bank slip first.")
            return redirect("studentpanel:form_fillup_payment", pk=fillup.pk)

        suffix = os.path.splitext(upload.name)[1].lower().lstrip(".")
        if suffix not in RECEIPT_EXTENSIONS:
            messages.error(
                request,
                "The slip must be a PDF or an image (" 
                + ", ".join(RECEIPT_EXTENSIONS) + ").")
            return redirect("studentpanel:form_fillup_payment", pk=fillup.pk)
        if upload.size > RECEIPT_MAX_BYTES:
            messages.error(request, "The slip must be 5 MB or smaller.")
            return redirect("studentpanel:form_fillup_payment", pk=fillup.pk)

        # A verified payment is final; a pending or rejected one is replaced by
        # the new slip rather than piling up duplicates against one invoice.
        if payment and payment.status == FeePayment.Status.VERIFIED:
            messages.warning(request, "This invoice has already been verified by Accounts.")
            return redirect("studentpanel:form_fillup_payment", pk=fillup.pk)
        if payment:
            if payment.receipt:
                payment.receipt.delete(save=False)
            payment.delete()

        method = request.POST.get("method", FeePayment.Method.COUNTER)
        FeePayment.objects.create(
            form_fillup=fillup, invoice_no=fillup.invoice_no, amount=fillup.amount,
            method=method if method in dict(FeePayment.Method.choices) else FeePayment.Method.COUNTER,
            transaction_id=request.POST.get("transaction_id", "").strip()[:40],
            receipt=upload,
            status=FeePayment.Status.PENDING,
        )
        fillup.payment_status = FormFillup.PaymentStatus.PAID
        fillup.approval_status = FormFillup.ApprovalStatus.PROVOST
        fillup.provost_status = "PENDING"
        fillup.save(update_fields=["payment_status", "approval_status", "provost_status"])
        AuditLog.record(request, AuditLog.Action.CREATE, "FeePayment", fillup.invoice_no)
        messages.success(
            request,
            "পরীক্ষা ফি পরিশোধিত হয়েছে এবং আবেদনটি হল প্রাধ্যক্ষের ক্লিয়ারেন্স কিউতে প্রেরণ করা হয়েছে।")
        return redirect("studentpanel:form_fillup_payment", pk=fillup.pk)

    return render(request, "studentpanel/form_fillup_payment.html", shell(
        student, "form_fillup", fillup=fillup, payment=payment,
        methods=FeePayment.Method.choices,
    ))


@student_required
def invoices(request, student):
    # An invoice is settled by uploading the bank slip on the payment page -
    # there is no button here that can mark one paid on its own.
    fillups = FormFillup.objects.filter(student=student).select_related("deadline")
    return render(request, "studentpanel/invoices.html", shell(
        student, "invoices", fillups=fillups,
        payments=FeePayment.objects.filter(form_fillup__student=student),
        outstanding=sum(float(f.amount) for f in fillups
                        if f.payment_status == FormFillup.PaymentStatus.UNPAID),
    ))


# --------------------------------------------------------------------------
# Engagement
# --------------------------------------------------------------------------
@student_required
def complaints(request, student):
    if request.method == "POST":
        anonymous = request.POST.get("is_anonymous") == "on"
        item = ComplaintSuggestion.objects.create(
            student=None if anonymous else student,
            kind=request.POST.get("kind", ComplaintSuggestion.Kind.COMPLAINT),
            report_to=request.POST.get("report_to", ComplaintSuggestion.Office.PROCTOR),
            subject=request.POST.get("subject", "").strip(),
            message=request.POST.get("message", "").strip(),
            is_anonymous=anonymous,
            tracking_code=f"JC-{random.randint(100000, 999999)}",
        )
        messages.success(
            request,
            f"Submitted. Track it with code {item.tracking_code}"
            + (" - your identity was not stored." if anonymous else "."),
        )
        return redirect("studentpanel:complaints")

    return render(request, "studentpanel/complaints.html", shell(
        student, "complaints",
        mine=ComplaintSuggestion.objects.filter(student=student),
        offices=ComplaintSuggestion.Office.choices,
        kinds=ComplaintSuggestion.Kind.choices,
    ))


@student_required
def feedback(request, student):
    enrolled = Enrollment.objects.filter(
        student=student, status=Enrollment.Status.ENROLLED
    ).select_related("offer__course", "offer__teacher__user")

    if request.method == "POST":
        enrollment = get_object_or_404(Enrollment, pk=request.POST.get("enrollment"),
                                       student=student)
        for idx, _ in enumerate(CourseFeedback.QUESTIONS, start=1):
            rating = request.POST.get(f"q{idx}")
            if rating is None:
                continue
            CourseFeedback.objects.update_or_create(
                enrollment=enrollment, question_no=idx,
                defaults={"rating": int(rating),
                          "comment": request.POST.get("comment", "").strip() if idx == 1 else ""},
            )
        messages.success(request, "Thank you. Your feedback was recorded anonymously.")
        return redirect("studentpanel:feedback")

    selected = enrolled.filter(pk=request.GET.get("enrollment")).first() or enrolled.first()
    answered = {}
    if selected:
        answered = {f.question_no: f.rating
                    for f in CourseFeedback.objects.filter(enrollment=selected)}

    questions = [
        (no, text, [(value, label, answered.get(no) == value)
                    for value, label in CourseFeedback.RATING_CHOICES])
        for no, text in enumerate(CourseFeedback.QUESTIONS, start=1)
    ]

    return render(request, "studentpanel/feedback.html", shell(
        student, "feedback", enrolled=enrolled, selected=selected,
        questions=questions,
        done=set(CourseFeedback.objects.filter(enrollment__student=student)
                 .values_list("enrollment_id", flat=True)),
    ))


@student_required
def awards(request, student):
    return render(request, "studentpanel/awards.html", shell(
        student, "awards", awards=Award.objects.filter(student=student)))


@student_required
def support(request, student):
    return render(request, "studentpanel/support.html", shell(student, "support"))


# --------------------------------------------------------------------------
# Applications & Services
# --------------------------------------------------------------------------
@student_required
def applications(request, student):
    """
    Catalog of official student applications set by Admin/Registrar,
    plus history of submitted applications.
    """
    available_options = ApplicationType.objects.filter(is_active=True).order_by("order", "id")
    my_applications = CertificateApplication.objects.filter(student=student).order_by("-applied_at")

    category_filter = request.GET.get("category", "")
    if category_filter:
        available_options = available_options.filter(category=category_filter)

    return render(request, "studentpanel/applications.html", shell(
        student, "applications",
        available_options=available_options,
        my_applications=my_applications,
        selected_category=category_filter,
        categories=ApplicationType.Category.choices,
    ))


@student_required
def certificate_application(request, student):
    """
    Official form view for Certificate / Provisional Certificate Withdrawal
    (মূলসনদ / সাময়িক সনদ উত্তোলন আবেদন - পরীক্ষা নিয়ন্ত্রণ দপ্তর).
    """
    app_type = ApplicationType.objects.filter(code="CERT_WITHDRAWAL").first()

    if request.method == "POST":
        declaration_confirmed = request.POST.get("declaration_confirmed")
        if not declaration_confirmed:
            messages.error(request, "আবেদন দাখিল করার পূর্বে অনুগ্রহ করে তথ্যাবলী সত্য ও নির্ভুল হওয়ার ঘোষণা বক্সে টিক চিহ্ন দিন।")
            return redirect("studentpanel:certificate_application")

        delivery_type = request.POST.get("delivery_type", CertificateApplication.DeliveryType.REGULAR)
        certificate_type = request.POST.get("certificate_type", CertificateApplication.CertificateType.PROVISIONAL)
        reason_type = request.POST.get("reason_type", CertificateApplication.ReasonType.NORMAL)
        name_change_detail = request.POST.get("name_change_detail", "").strip()
        lost_damaged_gd_info = request.POST.get("lost_damaged_gd_info", "").strip()

        name_bn = request.POST.get("name_bn", "").strip() or student.name_bn or request.user.display_name
        name_en = request.POST.get("name_en", "").strip() or request.user.display_name.upper()
        father_name_bn = request.POST.get("father_name_bn", "").strip() or student.father_name_bn or ""
        father_name_en = request.POST.get("father_name_en", "").strip() or (student.father_name.upper() if student.father_name else "")
        mother_name_bn = request.POST.get("mother_name_bn", "").strip() or student.mother_name_bn or ""
        mother_name_en = request.POST.get("mother_name_en", "").strip() or (student.mother_name.upper() if student.mother_name else "")

        dob_str = request.POST.get("date_of_birth", "").strip()
        date_of_birth = None
        if dob_str:
            try:
                date_of_birth = timezone.datetime.strptime(dob_str, "%Y-%m-%d").date()
            except ValueError:
                date_of_birth = student.date_of_birth
        else:
            date_of_birth = student.date_of_birth

        department_name = request.POST.get("department_name", "").strip() or (
            student.program.department.name if student.program and student.program.department else ""
        )
        student_reg_id = request.POST.get("student_reg_id", "").strip() or student.student_id
        session = request.POST.get("session", "").strip() or student.session
        exam_name = request.POST.get("exam_name", "").strip() or (
            student.program.name if student.program else "B.Sc. Engineering"
        )
        passing_year = request.POST.get("passing_year", "").strip() or str(timezone.now().year)
        hall_name = request.POST.get("hall_name", "").strip() or "Bangabandhu Hall"
        village = request.POST.get("village", "").strip()
        post_office = request.POST.get("post_office", "").strip()
        upazila = request.POST.get("upazila", "").strip()
        district = request.POST.get("district", "").strip()
        mobile_no = request.POST.get("mobile_no", "").strip() or student.contact_no

        bank_receipt_no = request.POST.get("bank_receipt_no", "").strip()
        fee_amount = 500.0 if delivery_type == CertificateApplication.DeliveryType.URGENT else 0.0

        bank_receipt = request.FILES.get("bank_receipt")
        old_certificate_copy = request.FILES.get("old_certificate_copy")
        other_documents = request.FILES.get("other_documents")
        applicant_photo = request.FILES.get("applicant_photo")

        # Unique Tracking Number
        year = timezone.now().year
        count = CertificateApplication.objects.filter(applied_at__year=year).count() + 1
        tracking_no = f"JSTU-CERT-{year}-{count:04d}"

        app = CertificateApplication.objects.create(
            student=student,
            app_type=app_type,
            tracking_no=tracking_no,
            delivery_type=delivery_type,
            certificate_type=certificate_type,
            reason_type=reason_type,
            name_change_detail=name_change_detail,
            lost_damaged_gd_info=lost_damaged_gd_info,
            name_bn=name_bn,
            name_en=name_en,
            father_name_bn=father_name_bn,
            father_name_en=father_name_en,
            mother_name_bn=mother_name_bn,
            mother_name_en=mother_name_en,
            date_of_birth=date_of_birth,
            department_name=department_name,
            student_reg_id=student_reg_id,
            session=session,
            exam_name=exam_name,
            passing_year=passing_year,
            hall_name=hall_name,
            village=village,
            post_office=post_office,
            upazila=upazila,
            district=district,
            mobile_no=mobile_no,
            bank_receipt=bank_receipt,
            bank_receipt_no=bank_receipt_no,
            fee_amount=fee_amount,
            old_certificate_copy=old_certificate_copy,
            other_documents=other_documents,
            applicant_photo=applicant_photo,
            status=CertificateApplication.OverallStatus.PENDING_CHAIRMAN,
            dept_clearance_status=CertificateApplication.ClearanceStatus.PENDING,
        )

        AuditLog.record(request, AuditLog.Action.CREATE, "CertificateApplication", f"{app.tracking_no} for {student.student_id}")
        messages.success(request, f"আপনার আবেদনটি বিভাগীয় চেয়ারম্যানের সুপারিশ ও স্বাক্ষরের জন্য প্রেরণ করা হয়েছে! ট্র্যাকিং নম্বর: {app.tracking_no}")
        return redirect("studentpanel:certificate_application_detail", pk=app.pk)

    prefill = {
        "name_bn": student.name_bn,
        "name_en": request.user.display_name.upper(),
        "father_name_bn": student.father_name_bn,
        "father_name_en": student.father_name.upper() if student.father_name else "",
        "mother_name_bn": student.mother_name_bn,
        "mother_name_en": student.mother_name.upper() if student.mother_name else "",
        "date_of_birth": student.date_of_birth.strftime("%Y-%m-%d") if student.date_of_birth else "",
        "department_name": student.program.department.name if student.program and student.program.department else "",
        "student_reg_id": student.student_id,
        "session": student.session or f"{student.batch_year}-{student.batch_year+1}",
        "exam_name": student.program.name if student.program else "B.Sc. in Computer Science and Engineering",
        "passing_year": str(student.batch_year + 4) if student.batch_year else "",
        "hall_name": "Bangabandhu Hall",
        "village": student.permanent_address or "",
        "post_office": "",
        "upazila": "",
        "district": "",
        "mobile_no": student.contact_no,
    }

    return render(request, "studentpanel/certificate_application_form.html", shell(
        student, "applications",
        app_type=app_type,
        prefill=prefill,
        delivery_choices=CertificateApplication.DeliveryType.choices,
        cert_choices=CertificateApplication.CertificateType.choices,
        reason_choices=CertificateApplication.ReasonType.choices,
    ))


@student_required
def certificate_application_detail(request, student, pk):
    """
    View / Print official certificate application form matching the scanned JSTU document.
    """
    app = get_object_or_404(CertificateApplication, pk=pk, student=student)
    return render(request, "studentpanel/certificate_application_detail.html", shell(
        student, "applications",
        app=app,
    ))

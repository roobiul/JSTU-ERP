"""
Hall Provost Panel (হল প্রাধ্যক্ষ প্যানেল).

Dedicated executive panel for Hall Provosts in JSTU ERP.
Handles residential hall clearance for certificates, resident student records,
room allocation overview, and official digital signature/seal administration.
"""

import os
from functools import wraps
from django.contrib import messages
from django.contrib.auth import logout
from django.core.files.base import ContentFile
from django.db.models import Q, Count
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from academics.models import (Course, Department, Enrollment, FormFillup,
                              AdmitCard, Student, Teacher)
from accounts.models import AuditLog, Role, User
from portal.models import (CertificateApplication, HallFloor, HallRoom,
                           HallStudent, ResidentialHall)


def provost_required(view):
    """
    Ensures the user is authorized as a Hall Provost.
    Accepts Role.PROVOST or a Teacher with is_provost=True.
    """
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        is_provost_user = (
            request.user.role == Role.PROVOST
            or (hasattr(request.user, "teacher") and request.user.teacher.is_provost)
        )
        if not is_provost_user:
            messages.error(request, "এই প্যানেলটি শুধুমাত্র হল প্রভোস্ট/প্রাধ্যক্ষ মহোদয়ের জন্য সংরক্ষিত।")
            return redirect("accounts:gate")

        teacher = Teacher.objects.filter(user=request.user).select_related("department").first()
        hall = ResidentialHall.objects.filter(provost=request.user).first()
        if not hall:
            hall = ResidentialHall.objects.first()

        return view(request, teacher, hall, *args, **kwargs)

    return wrapper


def shell(teacher, hall, active, **extra):
    """Base template context dictionary for Provost Panel."""
    ClearanceStatus = CertificateApplication.ClearanceStatus
    pending_count = CertificateApplication.objects.filter(
        hall_clearance_status=ClearanceStatus.PENDING
    ).count()

    # Active exam form fill-ups waiting for Provost clearance
    pending_exam_clearances = FormFillup.objects.filter(
        payment_status=FormFillup.PaymentStatus.PAID,
        provost_status="PENDING",
    ).count()

    base_ctx = {
        "teacher": teacher,
        "hall": hall,
        "active": active,
        "pending_apps_count": pending_count,
        "pending_exam_clearances_count": pending_exam_clearances,
        "today": timezone.localdate(),
        "jstu": {
            "SHORT_NAME": "JSTU",
            "NAME": "Jamalpur Science and Technology University",
            "NAME_BN": "বঙ্গমাতা শেখ ফজিলাতুন্নেছা মুজিব বিজ্ঞান ও প্রযুক্তি বিশ্ববিদ্যালয়",
            "LOGO_URL": "https://i.postimg.cc/k4bT0z3Z/jstu-logo.png",
        },
    }
    base_ctx.update(extra)
    return base_ctx


@provost_required
def dashboard(request, teacher, hall):
    """Provost Executive Dashboard with key statistics and live clearance queue."""
    ClearanceStatus = CertificateApplication.ClearanceStatus

    pending_apps = CertificateApplication.objects.filter(
        hall_clearance_status=ClearanceStatus.PENDING
    ).select_related("student__user", "app_type")

    approved_count = CertificateApplication.objects.filter(
        hall_clearance_status=ClearanceStatus.APPROVED
    ).count()

    total_residents = HallStudent.objects.filter(hall=hall).count() if hall else 0
    cleared_residents = HallStudent.objects.filter(hall=hall, is_cleared=True).count() if hall else 0

    recent_apps = CertificateApplication.objects.select_related(
        "student__user", "app_type"
    ).order_by("-applied_at")[:8]

    ctx = {
        "pending_apps": pending_apps[:5],
        "pending_count": pending_apps.count(),
        "approved_count": approved_count,
        "total_residents": total_residents,
        "cleared_residents": cleared_residents,
        "recent_apps": recent_apps,
    }
    return render(request, "provostpanel/dashboard.html", shell(teacher, hall, "dashboard", **ctx))


@provost_required
def applications(request, teacher, hall):
    """
    Clearance queue for Certificate & Withdrawal applications requiring
    Hall Provost clearance.
    """
    ClearanceStatus = CertificateApplication.ClearanceStatus
    status_filter = request.GET.get("status", "pending")
    cert_filter = request.GET.get("cert_type", "")
    query = request.GET.get("q", "").strip()

    qs = CertificateApplication.objects.select_related("student__user", "app_type")

    if status_filter == "pending":
        qs = qs.filter(hall_clearance_status=ClearanceStatus.PENDING)
    elif status_filter == "approved":
        qs = qs.filter(hall_clearance_status=ClearanceStatus.APPROVED)
    elif status_filter == "rejected":
        qs = qs.filter(hall_clearance_status=ClearanceStatus.REJECTED)

    if cert_filter:
        qs = qs.filter(certificate_type=cert_filter)

    if query:
        qs = qs.filter(
            Q(tracking_no__icontains=query)
            | Q(student_reg_id__icontains=query)
            | Q(name_bn__icontains=query)
            | Q(name_en__icontains=query)
            | Q(mobile_no__icontains=query)
        )

    counts = {
        "pending": CertificateApplication.objects.filter(hall_clearance_status=ClearanceStatus.PENDING).count(),
        "approved": CertificateApplication.objects.filter(hall_clearance_status=ClearanceStatus.APPROVED).count(),
        "rejected": CertificateApplication.objects.filter(hall_clearance_status=ClearanceStatus.REJECTED).count(),
        "all": CertificateApplication.objects.count(),
    }

    ctx = {
        "applications": qs.order_by("-applied_at"),
        "status_filter": status_filter,
        "cert_filter": cert_filter,
        "query": query,
        "counts": counts,
        "cert_types": CertificateApplication.CertificateType.choices,
    }
    return render(request, "provostpanel/applications.html", shell(teacher, hall, "applications", **ctx))


@provost_required
def application_detail(request, teacher, hall, pk):
    """
    Full view of student application with attached receipts, student dossier,
    and official Provost Clearance endorsement modal/form.
    """
    app = get_object_or_404(
        CertificateApplication.objects.select_related("student__user", "app_type"),
        pk=pk,
    )
    ClearanceStatus = CertificateApplication.ClearanceStatus
    student_obj = app.student
    hall_record = HallStudent.objects.filter(student=student_obj).first()

    if request.method == "POST":
        action = request.POST.get("action")
        provost_remarks = request.POST.get("provost_remarks", "").strip()
        hall_recommendation_text = request.POST.get(
            "hall_recommendation_text",
            "আবেদনকারীর হলের কোন দেনা-পাওনা বা অন্যান্য কোন সমস্যা নেই। বিধায় আবেদনকারীকে তার আবেদনের প্রেক্ষিতে প্রদান করার জন্য সুপারিশ করা হলো।"
        ).strip()

        if action == "approve":
            app.hall_clearance_status = ClearanceStatus.APPROVED
            app.hall_cleared_by = request.user
            app.hall_cleared_at = timezone.now()
            app.hall_remarks = provost_remarks
            app.hall_recommendation_text = hall_recommendation_text

            # Attach provost digital signature if available
            if "provost_signature" in request.FILES:
                app.provost_signature = request.FILES["provost_signature"]
            elif teacher and teacher.signature:
                try:
                    app.provost_signature.save(
                        f"provost_sig_{app.pk}.png",
                        ContentFile(teacher.signature.read()),
                        save=False,
                    )
                except Exception:
                    pass

            # Update overall status if both department and hall have cleared
            if app.dept_clearance_status == ClearanceStatus.APPROVED:
                app.status = CertificateApplication.OverallStatus.IN_CLEARANCE

            app.save()

            AuditLog.record(
                request,
                AuditLog.Action.APPROVE,
                "CertificateApplication",
                f"Hall Provost cleared application {app.tracking_no} for student {app.student_reg_id}.",
            )
            messages.success(
                request,
                f"আবেদন নম্বর {app.tracking_no} সফলভাবে হল প্রাধ্যক্ষ কর্তৃক সুপারিশ ও অনুমোদন করা হয়েছে।"
            )
            return redirect("provostpanel:application_detail", pk=app.pk)

        elif action == "reject":
            app.hall_clearance_status = ClearanceStatus.REJECTED
            app.hall_cleared_by = request.user
            app.hall_cleared_at = timezone.now()
            app.hall_remarks = provost_remarks
            app.save()

            AuditLog.record(
                request,
                AuditLog.Action.REJECT,
                "CertificateApplication",
                f"Hall Provost rejected clearance for application {app.tracking_no}. Reason: {provost_remarks}",
            )
            messages.warning(request, f"আবেদন নম্বর {app.tracking_no} হল ক্লিয়ারেন্সে আপত্তি দেওয়া হয়েছে।")
            return redirect("provostpanel:application_detail", pk=app.pk)

    ctx = {
        "app": app,
        "student": student_obj,
        "hall_record": hall_record,
    }
    return render(request, "provostpanel/application_detail.html", shell(teacher, hall, "applications", **ctx))


@provost_required
def residents(request, teacher, hall):
    """
    Residential students directory under the Hall.
    Includes filtering by Year, Allotment Type, and Search query.
    """
    allotment_filter = request.GET.get("allotment", "")
    year_filter = request.GET.get("year", "")
    dues_filter = request.GET.get("dues", "")
    query = request.GET.get("q", "").strip()

    qs = HallStudent.objects.select_related("student__user", "student__program__department", "hall")
    if hall:
        qs = qs.filter(hall=hall)

    if allotment_filter:
        qs = qs.filter(allotment_type=allotment_filter)

    if year_filter:
        qs = qs.filter(student__level=year_filter)

    if dues_filter == "cleared":
        qs = qs.filter(is_cleared=True)
    elif dues_filter == "due":
        qs = qs.filter(is_cleared=False)

    if query:
        qs = qs.filter(
            Q(student__student_id__icontains=query)
            | Q(student__name_bn__icontains=query)
            | Q(student__user__first_name__icontains=query)
            | Q(student__user__last_name__icontains=query)
            | Q(student__registration_no__icontains=query)
            | Q(room_no__icontains=query)
            | Q(student__contact_no__icontains=query)
        )

    allotment_types = HallStudent.AllotmentType.choices
    years = [(1, "১ম বর্ষ (1st Year)"), (2, "২য় বর্ষ (2nd Year)"), (3, "৩য় বর্ষ (3rd Year)"), (4, "৪র্থ বর্ষ (4th Year)")]

    ctx = {
        "residents": qs.order_by("room_no", "student__student_id"),
        "allotment_filter": allotment_filter,
        "year_filter": year_filter,
        "dues_filter": dues_filter,
        "query": query,
        "allotment_types": allotment_types,
        "years": years,
        "total_count": qs.count(),
    }
    return render(request, "provostpanel/residents.html", shell(teacher, hall, "residents", **ctx))


@provost_required
def resident_detail(request, teacher, hall, pk):
    """Full detail dossier of a resident student with room allotment and clearance history."""
    resident = get_object_or_404(
        HallStudent.objects.select_related("student__user", "student__program__department", "hall"),
        pk=pk,
    )
    student = resident.student
    applications_list = CertificateApplication.objects.filter(student=student).order_by("-applied_at")

    ctx = {
        "resident": resident,
        "student": student,
        "applications": applications_list,
    }
    return render(request, "provostpanel/resident_detail.html", shell(teacher, hall, "residents", **ctx))


@provost_required
def rooms(request, teacher, hall):
    """Overview of hall rooms, floors, and seat capacities configured by Admin/Registrar."""
    if hall:
        db_floors = hall.floors.prefetch_related("rooms").order_by("order", "floor_number")
        if db_floors.exists():
            floor_data = []
            residents = HallStudent.objects.filter(hall=hall, allotment_type=HallStudent.AllotmentType.RESIDENTIAL)
            occupied_map = {}
            for r in residents:
                if r.room_no:
                    occupied_map[r.room_no] = occupied_map.get(r.room_no, 0) + 1

            for fl in db_floors:
                floor_rooms = []
                for rm in fl.rooms.filter(is_active=True).order_by("room_number"):
                    occ = occupied_map.get(rm.room_number, 0)
                    floor_rooms.append({
                        "room_number": rm.room_number,
                        "capacity": rm.capacity,
                        "occupied": occ,
                        "vacant": max(0, rm.capacity - occ),
                        "is_full": occ >= rm.capacity,
                    })

                floor_data.append({
                    "name": fl.name,
                    "rooms": floor_rooms,
                    "capacity": fl.total_capacity,
                    "allocated": fl.allocated_seats,
                    "vacant": fl.vacant_seats,
                })

            ctx = {
                "floors": floor_data,
                "total_rooms": hall.live_total_rooms,
                "total_seats": hall.live_total_seats,
                "allocated_seats": hall.live_allocated_seats,
            }
            return render(request, "provostpanel/rooms.html", shell(teacher, hall, "rooms", **ctx))

    # Fallback default if floors not yet generated by admin
    floors = [
        {"name": "গ্রাউন্ড ফ্লোর (Ground Floor)", "rooms": [{"room_number": "১০১", "capacity": 4, "occupied": 4, "is_full": True}, {"room_number": "১০২", "capacity": 4, "occupied": 4, "is_full": True}, {"room_number": "১০৩", "capacity": 4, "occupied": 3, "is_full": False}, {"room_number": "১০৪", "capacity": 4, "occupied": 4, "is_full": True}], "capacity": 40, "allocated": 36, "vacant": 4},
        {"name": "১ম তলা (1st Floor)", "rooms": [{"room_number": "২০১", "capacity": 4, "occupied": 4, "is_full": True}, {"room_number": "২০২", "capacity": 4, "occupied": 4, "is_full": True}, {"room_number": "২০৩", "capacity": 4, "occupied": 4, "is_full": True}, {"room_number": "২০৪", "capacity": 4, "occupied": 3, "is_full": False}], "capacity": 40, "allocated": 38, "vacant": 2},
    ]
    ctx = {
        "floors": floors,
        "total_rooms": hall.live_total_rooms if hall else 120,
        "total_seats": hall.live_total_seats if hall else 480,
        "allocated_seats": hall.live_allocated_seats if hall else 350,
    }
    return render(request, "provostpanel/rooms.html", shell(teacher, hall, "rooms", **ctx))


@provost_required
def signature_settings(request, teacher, hall):
    """Digital signature & official provost seal management."""
    if request.method == "POST":
        seal_text = request.POST.get("official_seal", "").strip()
        if teacher:
            if seal_text:
                teacher.official_seal = seal_text
            if "signature" in request.FILES:
                teacher.signature = request.FILES["signature"]
            teacher.save()
            messages.success(request, "হল প্রাধ্যক্ষের ডিজিটাল স্বাক্ষর ও অফিশিয়াল সিল সফলভাবে সংরক্ষিত হয়েছে।")
        return redirect("provostpanel:signature")

    ctx = {}
    return render(request, "provostpanel/signature.html", shell(teacher, hall, "signature", **ctx))


@provost_required
def profile(request, teacher, hall):
    """Provost Profile and Hall official record view with photo upload."""
    if request.method == "POST":
        action = request.POST.get("action", "update_profile")

        if action == "remove_photo":
            if request.user.photo:
                try:
                    old_path = request.user.photo.path
                    if os.path.exists(old_path):
                        os.remove(old_path)
                except Exception:
                    pass
                request.user.photo = None
                request.user.save(update_fields=["photo"])

            if teacher:
                teacher.photo_url = ""
                teacher.save(update_fields=["photo_url"])

            AuditLog.record(request, AuditLog.Action.UPDATE, "User", "Removed provost profile photo")
            messages.success(request, "প্রোফাইল ছবি সফলভাবে মুছে ফেলা হয়েছে।")
            return redirect("provostpanel:profile")

        # 1. Handle profile picture upload if provided
        photo = request.FILES.get("photo")
        if photo:
            allowed_exts = [".jpg", ".jpeg", ".png", ".webp", ".gif"]
            ext = os.path.splitext(photo.name)[1].lower()
            if ext not in allowed_exts:
                messages.error(request, "শুধুমাত্র JPG, JPEG, PNG অথবা WEBP ফরম্যাটের ছবি আপলোড করা যাবে।")
                return redirect("provostpanel:profile")
            if photo.size > 5 * 1024 * 1024:
                messages.error(request, "ছবির সাইজ সর্বোচ্চ ৫ মেগাবাইট (5 MB) হতে পারবে।")
                return redirect("provostpanel:profile")

            # Remove previous photo file if exists
            if request.user.photo:
                try:
                    old_path = request.user.photo.path
                    if os.path.exists(old_path):
                        os.remove(old_path)
                except Exception:
                    pass

            request.user.photo = photo
            request.user.save(update_fields=["photo"])

            if teacher:
                teacher.photo_url = request.user.photo.url
                teacher.save(update_fields=["photo_url"])

            AuditLog.record(request, AuditLog.Action.UPDATE, "User", f"Uploaded provost profile photo ({photo.name})")

        # 2. Handle text fields if this is a general profile update
        first_name = request.POST.get("first_name", "").strip()
        last_name = request.POST.get("last_name", "").strip()
        phone = request.POST.get("phone", "").strip()
        office_room = request.POST.get("office_room", "").strip()

        if first_name:
            request.user.first_name = first_name
        if last_name:
            request.user.last_name = last_name
        if phone:
            request.user.phone = phone
        request.user.save()

        if teacher:
            if phone:
                teacher.contact_no = phone
            if office_room:
                teacher.office_room = office_room
            teacher.save()

        if photo:
            messages.success(request, "প্রোফাইল ছবি ও তথ্য সফলভাবে আপডেট করা হয়েছে।")
        else:
            messages.success(request, "প্রোফাইল তথ্য সফলভাবে আপডেট করা হয়েছে।")

        return redirect("provostpanel:profile")

    ctx = {}
    return render(request, "provostpanel/profile.html", shell(teacher, hall, "profile", **ctx))


# --------------------------------------------------------------------------
# Semester Exam Form Fill-up Clearances (পরীক্ষা ফরম পূরণ হল ক্লিয়ারেন্স)
# --------------------------------------------------------------------------
@provost_required
def exam_clearances(request, teacher, hall):
    """
    Queue of semester exam form fill-ups requiring Hall Provost clearance.
    Students appear here once they have paid their exam invoice.
    """
    qs = FormFillup.objects.filter(
        payment_status=FormFillup.PaymentStatus.PAID
    ).select_related(
        "student__user", "student__program__department", "deadline"
    ).prefetch_related("student__hall_record")

    if hall:
        resident_ids = HallStudent.objects.filter(hall=hall).values_list("student_id", flat=True)
        if resident_ids.exists():
            qs = qs.filter(student_id__in=resident_ids)

    status_filter = request.GET.get("status", "")
    if status_filter == "pending":
        qs = qs.filter(provost_status="PENDING")
    elif status_filter == "approved":
        qs = qs.filter(provost_status="APPROVED")
    elif status_filter == "held":
        qs = qs.filter(provost_status="HELD")

    counts = {
        "all": FormFillup.objects.filter(payment_status=FormFillup.PaymentStatus.PAID).count(),
        "pending": FormFillup.objects.filter(payment_status=FormFillup.PaymentStatus.PAID, provost_status="PENDING").count(),
        "approved": FormFillup.objects.filter(provost_status="APPROVED").count(),
        "held": FormFillup.objects.filter(provost_status="HELD").count(),
    }

    ctx = {
        "fillups": qs.order_by("-applied_at"),
        "status_filter": status_filter,
        "counts": counts,
    }
    return render(request, "provostpanel/exam_clearances.html", shell(teacher, hall, "exam_clearances", **ctx))


@provost_required
def exam_clearance_detail(request, teacher, hall, pk):
    """
    Review single exam form fill-up application:
    - Hall fee / dues check
    - Digital signature & seal addition
    - Endorsement & Forwarding to Department Chairman
    """
    fillup = get_object_or_404(
        FormFillup.objects.select_related(
            "student__user", "student__program__department", "deadline"
        ),
        pk=pk,
    )
    student_obj = fillup.student
    hall_student = HallStudent.objects.filter(student=student_obj).first()

    if request.method == "POST":
        action = request.POST.get("action")
        provost_remarks = request.POST.get("remarks", "").strip()

        if action == "approve":
            fillup.provost_status = "APPROVED"
            fillup.provost_by = request.user
            fillup.provost_cleared_at = timezone.now()
            fillup.provost_remarks = provost_remarks
            fillup.provost_seal = teacher.official_seal or f"হল প্রাধ্যক্ষ, {hall.name if hall else 'হল প্রাধ্যক্ষ কার্যালয়'}"

            # Attach digital signature
            if "signature" in request.FILES:
                fillup.provost_signature = request.FILES["signature"]
            elif teacher and teacher.signature:
                try:
                    fillup.provost_signature.save(
                        f"provost_sig_{fillup.pk}.png",
                        ContentFile(teacher.signature.read()),
                        save=False,
                    )
                except Exception:
                    pass
            elif not fillup.provost_signature:
                sig_donor = Teacher.objects.filter(signature__isnull=False).exclude(signature="").first()
                if sig_donor and sig_donor.signature:
                    try:
                        fillup.provost_signature.save(
                            f"provost_sig_{fillup.pk}.png",
                            ContentFile(sig_donor.signature.read()),
                            save=False,
                        )
                    except Exception:
                        pass

            # Update hall clearance on HallStudent record if present
            if hall_student:
                hall_student.is_cleared = True
                if request.POST.get("clear_dues"):
                    hall_student.dues_amount = 0
                hall_student.save()

            # Advance workflow to Department Chairman
            fillup.approval_status = FormFillup.ApprovalStatus.CHAIRMAN
            fillup.save()

            AuditLog.record(
                request,
                AuditLog.Action.APPROVE,
                "FormFillup",
                f"Provost endorsed form fill-up {fillup.invoice_no} for student {student_obj.student_id}",
            )
            messages.success(
                request,
                f"শিক্ষার্থী {student_obj.user.display_name} ({student_obj.student_id}) এর পরীক্ষা ফরম পূরণ সফলভাবে সুপারিশ ও স্বাক্ষর করা হয়েছে এবং বিভাগীয় চেয়ারম্যানের অনুমোদনের জন্য প্রেরণ করা হয়েছে।"
            )
            return redirect("provostpanel:exam_clearances")

        elif action == "hold":
            fillup.provost_status = "HELD"
            fillup.approval_status = FormFillup.ApprovalStatus.HELD
            fillup.provost_remarks = provost_remarks or "হল ফি বকেয়া রয়েছে।"
            fillup.save(update_fields=["provost_status", "approval_status", "provost_remarks"])

            AuditLog.record(
                request,
                AuditLog.Action.REJECT,
                "FormFillup",
                f"Provost put hold on form fill-up {fillup.invoice_no}: {fillup.provost_remarks}",
            )
            messages.warning(
                request,
                f"আবেদন নম্বর {fillup.invoice_no} হল ফি / বকেয়া সংক্রান্ত কারণে স্থগিত (Held) রাখা হয়েছে।"
            )
            return redirect("provostpanel:exam_clearance_detail", pk=fillup.pk)

    courses = fillup.courses.all().select_related("course")
    ctx = {
        "fillup": fillup,
        "student": student_obj,
        "hall_student": hall_student,
        "courses": courses,
    }
    return render(request, "provostpanel/exam_clearance_detail.html", shell(teacher, hall, "exam_clearances", **ctx))


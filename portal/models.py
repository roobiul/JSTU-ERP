"""
Shared and cross-cutting records (Proposal section 7.4) plus the engagement,
teacher self-service and research modules.
"""

from django.conf import settings
from django.db import models
from django.utils import timezone

from academics.models import Enrollment, Student, Teacher


# --------------------------------------------------------------------------
# Communication
# --------------------------------------------------------------------------
class Notice(models.Model):
    class Category(models.TextChoices):
        UNIVERSITY = "UNIVERSITY", "University"
        DEPARTMENT = "DEPARTMENT", "Department"
        EXAM = "EXAM", "Examination"
        ACCOUNTS = "ACCOUNTS", "Accounts"
        EVENT = "EVENT", "Event"

    class Audience(models.TextChoices):
        ALL = "ALL", "Everyone"
        STUDENT = "STUDENT", "Students"
        TEACHER = "TEACHER", "Teachers"
        ADMIN = "ADMIN", "Administration"

    title = models.CharField(max_length=200)
    category = models.CharField(max_length=12, choices=Category.choices,
                                default=Category.UNIVERSITY)
    audience = models.CharField(max_length=8, choices=Audience.choices, default=Audience.ALL)
    body = models.TextField(blank=True)
    attachment = models.FileField(upload_to="notices/", blank=True, null=True)
    posted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
                                  null=True, blank=True, related_name="notices")
    post_date = models.DateField(default=timezone.now)
    is_published = models.BooleanField(default=True)
    is_pinned = models.BooleanField(default=False)

    class Meta:
        ordering = ["-is_pinned", "-post_date", "-id"]

    def __str__(self):
        return self.title


class NoticeDismissal(models.Model):
    """One student hiding one notice from their own board.

    Nothing is deleted - the notice stays published for everyone else, and the
    student can restore it from the hidden list.
    """

    student = models.ForeignKey(Student, on_delete=models.CASCADE,
                                related_name="notice_dismissals")
    notice = models.ForeignKey(Notice, on_delete=models.CASCADE,
                               related_name="dismissals")
    dismissed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("student", "notice")
        ordering = ["-dismissed_at"]
        verbose_name = "notice dismissal"

    def __str__(self):
        return f"{self.student.student_id} hid {self.notice.title[:40]}"


class WebsiteMenu(models.Model):
    """Website Control Panel -> Add Menu (Proposal section 7.3)."""

    class Status(models.TextChoices):
        PUBLISHED = "PUBLISHED", "Published"
        DRAFT = "DRAFT", "Draft"

    page_title = models.CharField(max_length=120)
    menu_order = models.PositiveSmallIntegerField(default=1)
    external_link = models.URLField(blank=True)
    parent = models.ForeignKey("self", on_delete=models.CASCADE, blank=True, null=True,
                               related_name="children", verbose_name="parent menu")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PUBLISHED)
    description = models.TextField(blank=True, help_text="Rich-text page body.")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["menu_order", "page_title"]
        verbose_name = "website menu"

    def __str__(self):
        return self.page_title


# --------------------------------------------------------------------------
# Student engagement
# --------------------------------------------------------------------------
class ComplaintSuggestion(models.Model):
    class Office(models.TextChoices):
        VC = "VC", "Vice-Chancellor"
        REGISTRAR = "REGISTRAR", "Registrar"
        PROCTOR = "PROCTOR", "Proctor"
        PROVOST = "PROVOST", "Hall Provost"
        LIBRARIAN = "LIBRARIAN", "Librarian"
        ACCOUNTS = "ACCOUNTS", "Accounts Officer"
        ICT = "ICT", "ICT Cell"

    class Kind(models.TextChoices):
        COMPLAINT = "COMPLAINT", "Complaint"
        SUGGESTION = "SUGGESTION", "Suggestion"

    class Status(models.TextChoices):
        SUBMITTED = "SUBMITTED", "Submitted"
        ROUTED = "ROUTED", "Routed"
        IN_REVIEW = "IN_REVIEW", "In review"
        RESOLVED = "RESOLVED", "Resolved"
        CLOSED = "CLOSED", "Closed"

    student = models.ForeignKey(Student, on_delete=models.SET_NULL, null=True, blank=True,
                                related_name="complaints",
                                help_text="Left empty when submitted anonymously.")
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.COMPLAINT)
    report_to = models.CharField(max_length=10, choices=Office.choices, default=Office.PROCTOR)
    subject = models.CharField(max_length=160)
    message = models.TextField()
    is_anonymous = models.BooleanField(default=False)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.SUBMITTED)
    response = models.TextField(blank=True)
    tracking_code = models.CharField(max_length=14, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "complaint / suggestion"
        verbose_name_plural = "complaints & suggestions"

    def __str__(self):
        return f"{self.tracking_code} - {self.subject}"

    @property
    def submitted_by(self):
        """Identity is not stored for anonymous submissions - Proposal section 13."""
        if self.is_anonymous or self.student is None:
            return "Anonymous"
        return self.student.user.display_name

    @property
    def status_label_bn(self):
        labels = {
            self.Status.SUBMITTED: "নতুন জমা",
            self.Status.ROUTED: "দপ্তরে প্রেরিত",
            self.Status.IN_REVIEW: "পর্যালোচনাধীন",
            self.Status.RESOLVED: "নিষ্পত্তি সম্পন্ন",
            self.Status.CLOSED: "বন্ধ / সমাপ্ত",
        }
        return labels.get(self.status, self.get_status_display())

    @property
    def kind_label_bn(self):
        labels = {
            self.Kind.COMPLAINT: "অভিযোগ",
            self.Kind.SUGGESTION: "পরামর্শ",
        }
        return labels.get(self.kind, self.get_kind_display())

    @property
    def office_label_bn(self):
        labels = {
            self.Office.VC: "উপাচার্য দপ্তর (VC Office)",
            self.Office.REGISTRAR: "রেজিস্ট্রার দপ্তর (Registrar)",
            self.Office.PROCTOR: "প্রক্টর অফিস (Proctor)",
            self.Office.PROVOST: "হল প্রাধ্যক্ষ (Hall Provost)",
            self.Office.LIBRARIAN: "কেন্দ্রীয় লাইব্রেরি (Library)",
            self.Office.ACCOUNTS: "হিসাব দপ্তর (Accounts)",
            self.Office.ICT: "আইসিটি সেল (ICT Cell)",
        }
        return labels.get(self.report_to, self.get_report_to_display())

    @property
    def is_pending(self):
        return self.status == self.Status.SUBMITTED

    @property
    def is_routed(self):
        return self.status == self.Status.ROUTED

    @property
    def is_in_review(self):
        return self.status == self.Status.IN_REVIEW

    @property
    def is_resolved(self):
        return self.status == self.Status.RESOLVED

    @property
    def is_closed(self):
        return self.status == self.Status.CLOSED


class CourseFeedback(models.Model):
    """Teaching-quality feedback: rated Always / Mostly / Seldom / Never."""

    RATING_CHOICES = [(3, "Always"), (2, "Mostly"), (1, "Seldom"), (0, "Never")]

    QUESTIONS = [
        "The teacher starts and finishes the class on time.",
        "The course outline was shared and followed.",
        "Concepts are explained clearly and with relevant examples.",
        "The teacher encourages questions and class participation.",
        "Assignments and class tests are returned with useful feedback.",
        "The teacher is available during the announced consultation hours.",
        "Assessment is fair and free from bias.",
        "The course improved my understanding of the subject.",
    ]

    enrollment = models.ForeignKey(Enrollment, on_delete=models.CASCADE, related_name="feedback")
    question_no = models.PositiveSmallIntegerField()
    rating = models.PositiveSmallIntegerField(choices=RATING_CHOICES, default=3)
    comment = models.TextField(blank=True)
    submitted_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["question_no"]
        unique_together = ("enrollment", "question_no")
        verbose_name = "course feedback"
        verbose_name_plural = "course feedback"

    def __str__(self):
        return f"Q{self.question_no} - {self.get_rating_display()}"

    @property
    def question_text(self):
        idx = self.question_no - 1
        return self.QUESTIONS[idx] if 0 <= idx < len(self.QUESTIONS) else ""


class Award(models.Model):
    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name="awards")
    title = models.CharField(max_length=160)
    category = models.CharField(max_length=60, default="Academic")
    awarded_by = models.CharField(max_length=120, blank=True)
    year = models.PositiveIntegerField(default=2026)
    description = models.TextField(blank=True)

    class Meta:
        ordering = ["-year"]

    def __str__(self):
        return self.title


# --------------------------------------------------------------------------
# Teacher self-service
# --------------------------------------------------------------------------
class RequestStatus(models.TextChoices):
    PENDING = "PENDING", "Pending"
    APPROVED = "APPROVED", "Approved"
    REJECTED = "REJECTED", "Rejected"


class LeaveApplication(models.Model):
    class LeaveType(models.TextChoices):
        CASUAL = "CASUAL", "Casual leave"
        EARNED = "EARNED", "Earned leave"
        MEDICAL = "MEDICAL", "Medical leave"
        STUDY = "STUDY", "Study leave"
        MATERNITY = "MATERNITY", "Maternity leave"

    teacher = models.ForeignKey(Teacher, on_delete=models.CASCADE, related_name="leaves")
    leave_type = models.CharField(max_length=10, choices=LeaveType.choices,
                                  default=LeaveType.CASUAL)
    from_date = models.DateField()
    to_date = models.DateField()
    reason = models.TextField()
    address_during_leave = models.CharField(max_length=200, blank=True)
    status = models.CharField(max_length=10, choices=RequestStatus.choices,
                              default=RequestStatus.PENDING)
    remarks = models.CharField(max_length=200, blank=True)
    applied_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-applied_at"]

    def __str__(self):
        return f"{self.teacher.user.display_name} - {self.get_leave_type_display()}"

    @property
    def days(self):
        return (self.to_date - self.from_date).days + 1


class HouseAllotment(models.Model):
    class Category(models.TextChoices):
        A = "A", "Category A - Professor"
        B = "B", "Category B - Associate Professor"
        C = "C", "Category C - Assistant Professor"
        D = "D", "Category D - Lecturer / Officer"

    teacher = models.ForeignKey(Teacher, on_delete=models.CASCADE, related_name="house_requests")
    house_category = models.CharField(max_length=1, choices=Category.choices, default=Category.D)
    preferred_quarter = models.CharField(max_length=80, blank=True)
    family_members = models.PositiveSmallIntegerField(default=1)
    reason = models.TextField(blank=True)
    status = models.CharField(max_length=10, choices=RequestStatus.choices,
                              default=RequestStatus.PENDING)
    applied_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-applied_at"]

    def __str__(self):
        return f"House request - {self.teacher.user.display_name}"


class VehicleRequisition(models.Model):
    class Vehicle(models.TextChoices):
        MICROBUS = "MICROBUS", "Microbus"
        CAR = "CAR", "Car"
        BUS = "BUS", "Bus"
        AMBULANCE = "AMBULANCE", "Ambulance"

    teacher = models.ForeignKey(Teacher, on_delete=models.CASCADE,
                                related_name="vehicle_requests")
    vehicle_type = models.CharField(max_length=10, choices=Vehicle.choices,
                                    default=Vehicle.MICROBUS)
    purpose = models.CharField(max_length=200)
    destination = models.CharField(max_length=120)
    journey_date = models.DateField()
    return_date = models.DateField(blank=True, null=True)
    passengers = models.PositiveSmallIntegerField(default=1)
    status = models.CharField(max_length=10, choices=RequestStatus.choices,
                              default=RequestStatus.PENDING)
    applied_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-journey_date"]
        verbose_name = "vehicle requisition"

    def __str__(self):
        return f"{self.get_vehicle_type_display()} - {self.destination}"


class Event(models.Model):
    class Kind(models.TextChoices):
        SEMINAR = "SEMINAR", "Seminar"
        WORKSHOP = "WORKSHOP", "Workshop"
        MEETING = "MEETING", "Faculty meeting"
        CULTURAL = "CULTURAL", "Cultural programme"

    title = models.CharField(max_length=160)
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.SEMINAR)
    organizer = models.ForeignKey(Teacher, on_delete=models.SET_NULL, null=True, blank=True,
                                  related_name="events")
    venue = models.CharField(max_length=120)
    start_at = models.DateTimeField()
    end_at = models.DateTimeField(blank=True, null=True)
    description = models.TextField(blank=True)
    is_published = models.BooleanField(default=True)

    class Meta:
        ordering = ["start_at"]

    def __str__(self):
        return self.title


# --------------------------------------------------------------------------
# Research & development
# --------------------------------------------------------------------------
class ResearchPost(models.Model):
    teacher = models.ForeignKey(Teacher, on_delete=models.CASCADE, related_name="research_posts")
    title = models.CharField(max_length=200)
    category = models.CharField(max_length=60, default="Research news")
    body = models.TextField()
    published_at = models.DateField(default=timezone.now)
    is_published = models.BooleanField(default=True)

    class Meta:
        ordering = ["-published_at"]

    def __str__(self):
        return self.title


class Publication(models.Model):
    class Kind(models.TextChoices):
        JOURNAL = "JOURNAL", "Journal article"
        CONFERENCE = "CONFERENCE", "Conference paper"
        BOOK = "BOOK", "Book / chapter"

    teacher = models.ForeignKey(Teacher, on_delete=models.CASCADE, related_name="publications")
    title = models.CharField(max_length=250)
    authors = models.CharField(max_length=250, blank=True)
    journal_name = models.CharField(max_length=180, blank=True)
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.JOURNAL)
    year = models.PositiveIntegerField(default=2026)
    indexing = models.CharField(max_length=60, blank=True, help_text="Scopus, SCIE, etc.")
    doi_link = models.URLField(blank=True)
    in_baures = models.BooleanField("listed in BAURES repository", default=False)

    class Meta:
        ordering = ["-year"]

    def __str__(self):
        return self.title


class ExamRemuneration(models.Model):
    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        PROCESSED = "PROCESSED", "Processed"
        PAID = "PAID", "Paid"

    teacher = models.ForeignKey(Teacher, on_delete=models.CASCADE, related_name="remunerations")
    exam_title = models.CharField(max_length=120)
    particulars = models.CharField(max_length=200)
    amount = models.DecimalField(max_digits=9, decimal_places=2)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    bill_date = models.DateField(default=timezone.now)
    paid_date = models.DateField(blank=True, null=True)

    class Meta:
        ordering = ["-bill_date"]
        verbose_name = "exam remuneration"

    def __str__(self):
        return f"{self.exam_title} - {self.amount} BDT"


class PostgraduateApplication(models.Model):
    """M.S. / MBA / PhD applications reviewed by supervisors (Proposal 7.2)."""

    class Program(models.TextChoices):
        MS = "MS", "M.S."
        MBA = "MBA", "MBA"
        PHD = "PHD", "PhD"

    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name="pg_applications")
    supervisor = models.ForeignKey(Teacher, on_delete=models.CASCADE,
                                   related_name="pg_applications")
    program = models.CharField(max_length=4, choices=Program.choices, default=Program.MS)
    research_title = models.CharField(max_length=220)
    synopsis = models.TextField(blank=True)
    status = models.CharField(max_length=10, choices=RequestStatus.choices,
                              default=RequestStatus.PENDING)
    thesis_marks = models.DecimalField(max_digits=5, decimal_places=2, blank=True, null=True)
    submitted_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-submitted_at"]
        verbose_name = "postgraduate application"

    def __str__(self):
        return f"{self.get_program_display()} - {self.research_title[:40]}"


# --------------------------------------------------------------------------
# Student Applications & Official Services (e.g. Certificate Withdrawal)
# --------------------------------------------------------------------------
class ApplicationType(models.Model):
    """
    Application types configured/set by Admin or Registrar visible to students.
    """
    class Category(models.TextChoices):
        EXAM = "EXAM", "Controller of Examinations (পরীক্ষা নিয়ন্ত্রণ দপ্তর)"
        REGISTRAR = "REGISTRAR", "Registrar Office (রেজিস্ট্রার দপ্তর)"
        ACADEMIC = "ACADEMIC", "Academic Affairs (শিক্ষা ও গবেষণা)"
        HALL = "HALL", "Provost / Residential Hall (হল দপ্তর)"
        LIBRARY = "LIBRARY", "Central Library (কেন্দ্রীয় গ্রন্থাগার)"

    code = models.CharField(max_length=50, unique=True)
    title = models.CharField(max_length=200)
    title_bn = models.CharField(max_length=200, blank=True)
    category = models.CharField(max_length=20, choices=Category.choices, default=Category.EXAM)
    description = models.TextField(blank=True)
    description_bn = models.TextField(blank=True)
    regular_fee = models.DecimalField(max_digits=10, decimal_places=2, default=0.00)
    urgent_fee = models.DecimalField(max_digits=10, decimal_places=2, default=500.00)
    regular_days = models.PositiveSmallIntegerField(default=10, help_text="e.g. 10 working days")
    urgent_days = models.PositiveSmallIntegerField(default=3, help_text="e.g. 3 working days")
    is_active = models.BooleanField(default=True)
    requires_clearance = models.BooleanField(default=True)
    order = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["order", "id"]
        verbose_name = "application service option"
        verbose_name_plural = "application service options"

    def __str__(self):
        return f"{self.title} ({self.code})"


class CertificateApplication(models.Model):
    """
    Student application for Certificate / Provisional Certificate Withdrawal
    (মূলসনদ / সাময়িক সনদ উত্তোলন আবেদন - পরীক্ষা নিয়ন্ত্রণ দপ্তর).
    """
    class DeliveryType(models.TextChoices):
        REGULAR = "REGULAR", "সাধারণ (১০ কর্ম দিবস)"
        URGENT = "URGENT", "জরুরি (০৩ কর্ম দিবস - ৫০০ টাকা জরুরি ফি)"

    class CertificateType(models.TextChoices):
        ORIGINAL = "ORIGINAL", "মূলসনদ (Original Certificate)"
        PROVISIONAL = "PROVISIONAL", "সাময়িক সনদ (Provisional Certificate)"
        PROVISIONAL_DUPLICATE = "PROVISIONAL_DUPLICATE", "সাময়িক সনদ - দ্বি-নকল (Duplicate Provisional Certificate)"
        PROVISIONAL_NAME_CHANGE = "PROVISIONAL_NAME_CHANGE", "সাময়িক সনদ - নাম পরিবর্তিত (Name-corrected Provisional Certificate)"
        ORIGINAL_DUPLICATE = "ORIGINAL_DUPLICATE", "মূলসনদ - দ্বি-নকল (Duplicate Original Certificate)"

    class ReasonType(models.TextChoices):
        NORMAL = "NORMAL", "(ক) মূলসনদ/সাময়িক সনদ উত্তোলন করা প্রয়োজন।"
        LOST_DAMAGED = "LOST_DAMAGED", "(খ) মূলসনদ/সাময়িক সনদ হারিয়ে/পুড়ে/নষ্ট হয়ে গেছে, ফলে দ্বি-নকল প্রয়োজন।"
        NAME_CHANGE = "NAME_CHANGE", "(গ) নাম পরিবর্তন হওয়ায় পরিবর্তিত নামে সাময়িক সনদ উত্তোলন প্রয়োজন।"

    class ClearanceStatus(models.TextChoices):
        PENDING = "PENDING", "অপেক্ষমান (Pending)"
        APPROVED = "APPROVED", "সুপারিশকৃত/অনুমোদিত (Approved)"
        REJECTED = "REJECTED", "অননুমোদিত/আপত্তি আছে (Rejected)"

    class OverallStatus(models.TextChoices):
        PENDING_CHAIRMAN = "PENDING_CHAIRMAN", "বিভাগীয় চেয়ারম্যানের সুপারিশের জন্য অপেক্ষমান (Pending Chairman Approval)"
        SUBMITTED = "SUBMITTED", "চেয়ারম্যান কর্তৃক সুপারিশকৃত ও দাখিলকৃত (Submitted & Recommended)"
        IN_CLEARANCE = "IN_CLEARANCE", "সুপারিশ প্রক্রিয়াধীন (In Clearance)"
        APPROVED = "APPROVED", "অনুমোদিত ও বিতরণের জন্য প্রস্তুত (Approved)"
        DELIVERED = "DELIVERED", "সনদপত্র প্রদান সম্পন্ন (Delivered)"
        REJECTED = "REJECTED", "বাতিল / আপত্তি আছে (Rejected)"

    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name="certificate_applications")
    app_type = models.ForeignKey(ApplicationType, on_delete=models.SET_NULL, null=True, blank=True, related_name="applications")
    tracking_no = models.CharField(max_length=32, unique=True)
    applied_at = models.DateTimeField(auto_now_add=True)

    # 1. Delivery & Certificate Options
    delivery_type = models.CharField(max_length=15, choices=DeliveryType.choices, default=DeliveryType.REGULAR)
    certificate_type = models.CharField(max_length=30, choices=CertificateType.choices, default=CertificateType.PROVISIONAL)
    reason_type = models.CharField(max_length=20, choices=ReasonType.choices, default=ReasonType.NORMAL)
    name_change_detail = models.CharField(max_length=255, blank=True, help_text="নাম পরিবর্তন সংক্রান্ত বিবরণ")
    lost_damaged_gd_info = models.CharField(max_length=255, blank=True, help_text="জিডি নম্বর ও থানার বিবরণ")

    # 2. Candidate Particulars (prefilled from Student/User but customizable)
    name_bn = models.CharField("প্রার্থীর নাম (বাংলায়)", max_length=150)
    name_en = models.CharField("প্রার্থীর নাম (ইংরেজি বড় অক্ষরে)", max_length=150)
    father_name_bn = models.CharField("পিতার নাম (বাংলায়)", max_length=150)
    father_name_en = models.CharField("পিতার নাম (ইংরেজি বড় অক্ষরে)", max_length=150)
    mother_name_bn = models.CharField("মাতার নাম (বাংলায়)", max_length=150)
    mother_name_en = models.CharField("মাতার নাম (ইংরেজি বড় অক্ষরে)", max_length=150)
    date_of_birth = models.DateField("জন্ম তারিখ (এসএসসি রেজি. অনুযায়ী)", null=True, blank=True)
    department_name = models.CharField("বিভাগ/ডিপার্টমেন্টের নাম", max_length=150)
    student_reg_id = models.CharField("শিক্ষার্থীর আইডি নম্বর", max_length=30)
    session = models.CharField("সেশন", max_length=30)
    exam_name = models.CharField("পরীক্ষার নাম", max_length=150)
    passing_year = models.CharField("পাশের সন", max_length=30)
    hall_name = models.CharField("হলের নাম", max_length=150)
    village = models.CharField("গ্রাম", max_length=150)
    post_office = models.CharField("ডাকঘর", max_length=150)
    upazila = models.CharField("থানা/উপজেলা", max_length=150)
    district = models.CharField("জেলা", max_length=150)
    mobile_no = models.CharField("আবেদনকারীর মোবাইল নম্বর", max_length=30)

    # 3. Attachments & Fees
    bank_receipt = models.FileField(upload_to="applications/receipts/", blank=True, null=True)
    bank_receipt_no = models.CharField(max_length=60, blank=True, help_text="ব্যাংক রশিদের নম্বর / ট্রানজেকশন আইডি")
    fee_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0.00)
    old_certificate_copy = models.FileField(upload_to="applications/old_certs/", blank=True, null=True)
    other_documents = models.FileField(upload_to="applications/documents/", blank=True, null=True)
    applicant_photo = models.FileField(upload_to="applications/photos/", blank=True, null=True)

    # 4. Multi-Department Clearance & Approvals (সুপারিশ ও অনুমোদন)
    dept_clearance_status = models.CharField(max_length=10, choices=ClearanceStatus.choices, default=ClearanceStatus.PENDING)
    dept_cleared_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="dept_cleared_apps")
    dept_cleared_at = models.DateTimeField(null=True, blank=True)
    dept_remarks = models.CharField(max_length=255, blank=True)
    chairman_signature = models.FileField(upload_to="applications/signatures/", blank=True, null=True, help_text="চেয়ারম্যানের ডিজিটাল স্বাক্ষর ও সিল")
    dept_recommendation_text = models.TextField(blank=True, default="আবেদনকারীর বিভাগ/ডিপার্টমেন্টে কোন দেনা-পাওনা বা অন্যান্য কোন সমস্যা নেই এবং প্রদত্ত তথ্যাবলী সঠিক। বিধায় আবেদনকারীকে তার আবেদনের প্রেক্ষিতে প্রদান করার জন্য সুপারিশ করা হলো।")

    hall_clearance_status = models.CharField(max_length=10, choices=ClearanceStatus.choices, default=ClearanceStatus.PENDING)
    hall_cleared_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="hall_cleared_apps")
    hall_cleared_at = models.DateTimeField(null=True, blank=True)
    hall_remarks = models.CharField(max_length=255, blank=True)
    provost_signature = models.FileField(upload_to="applications/signatures/", blank=True, null=True, help_text="হল প্রভোস্টের ডিজিটাল স্বাক্ষর ও সিল")
    hall_recommendation_text = models.TextField(blank=True, default="আবেদনকারীর হলের কোন দেনা-পাওনা বা অন্যান্য কোন সমস্যা নেই। বিধায় আবেদনকারীকে তার আবেদনের প্রেক্ষিতে প্রদান করার জন্য সুপারিশ করা হলো।")

    library_clearance_status = models.CharField(max_length=10, choices=ClearanceStatus.choices, default=ClearanceStatus.PENDING)
    library_cleared_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="lib_cleared_apps")
    library_cleared_at = models.DateTimeField(null=True, blank=True)
    library_remarks = models.CharField(max_length=255, blank=True)

    controller_approval_status = models.CharField(max_length=10, choices=ClearanceStatus.choices, default=ClearanceStatus.PENDING)
    controller_approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="controller_approved_apps")
    controller_approved_at = models.DateTimeField(null=True, blank=True)
    controller_remarks = models.CharField(max_length=255, blank=True)

    # Overall Status & Notes
    status = models.CharField(max_length=20, choices=OverallStatus.choices, default=OverallStatus.PENDING_CHAIRMAN)
    admin_notes = models.TextField(blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-applied_at"]
        verbose_name = "certificate application"
        verbose_name_plural = "certificate applications"

    def __str__(self):
        return f"{self.tracking_no} - {self.name_en} ({self.get_certificate_type_display()})"


class ResidentialHall(models.Model):
    name = models.CharField("হলের নাম (বাংলা)", max_length=150)
    name_en = models.CharField("Hall Name (English)", max_length=150)
    code = models.CharField(max_length=20, unique=True)
    gender = models.CharField(max_length=10, choices=[("MALE", "ছাত্র হল (Male)"), ("FEMALE", "ছাত্রী হল (Female)")], default="MALE")
    provost = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="provost_halls")
    total_floors = models.PositiveIntegerField("মোট তলা / ফ্লোর সংখ্যা", default=4)
    total_rooms = models.PositiveIntegerField(default=120)
    total_seats = models.PositiveIntegerField(default=480)
    allocated_seats = models.PositiveIntegerField(default=350)
    description = models.TextField(blank=True)

    class Meta:
        ordering = ["name"]
        verbose_name = "residential hall"
        verbose_name_plural = "residential halls"

    def __str__(self):
        return f"{self.name} ({self.code})"

    @property
    def live_total_floors(self):
        cnt = self.floors.count()
        return cnt if cnt > 0 else self.total_floors

    @property
    def live_total_rooms(self):
        cnt = self.rooms.count()
        return cnt if cnt > 0 else self.total_rooms

    @property
    def live_total_seats(self):
        s = self.rooms.aggregate(total=models.Sum("capacity"))["total"]
        return s if s is not None and s > 0 else self.total_seats

    @property
    def live_allocated_seats(self):
        cnt = self.students.filter(allotment_type=HallStudent.AllotmentType.RESIDENTIAL).count()
        return cnt if cnt > 0 else self.allocated_seats

    @property
    def live_vacant_seats(self):
        return max(0, self.live_total_seats - self.live_allocated_seats)


class HallFloor(models.Model):
    """Floor in a residential hall configured by Admin / Registrar."""
    hall = models.ForeignKey(ResidentialHall, on_delete=models.CASCADE, related_name="floors")
    floor_number = models.IntegerField(default=1, help_text="0=Ground Floor, 1=1st Floor, 2=2nd Floor, etc.")
    name = models.CharField(max_length=100, help_text="e.g. নিচতলা (Ground Floor), ১ম তলা (1st Floor)")
    order = models.PositiveIntegerField(default=1)

    class Meta:
        ordering = ["order", "floor_number"]
        unique_together = [("hall", "floor_number")]
        verbose_name = "hall floor"
        verbose_name_plural = "hall floors"

    def __str__(self):
        return f"{self.hall.name} - {self.name}"

    @property
    def total_rooms_count(self):
        return self.rooms.count()

    @property
    def total_capacity(self):
        return self.rooms.aggregate(s=models.Sum("capacity"))["s"] or 0

    @property
    def allocated_seats(self):
        room_numbers = self.rooms.values_list("room_number", flat=True)
        return HallStudent.objects.filter(
            hall=self.hall,
            room_no__in=room_numbers,
            allotment_type=HallStudent.AllotmentType.RESIDENTIAL
        ).count()

    @property
    def vacant_seats(self):
        return max(0, self.total_capacity - self.allocated_seats)


class HallRoom(models.Model):
    """
    Individual room in a residential hall floor configured by Admin / Registrar.
    Controls room number and how many students can reside in the room (seat capacity).
    """
    class RoomType(models.TextChoices):
        RESIDENTIAL = "RESIDENTIAL", "আবাসিক ছাত্র কক্ষ (Student Room)"
        OFFICE = "OFFICE", "প্রশাসনিক / কর্মকর্তা কক্ষ (Office Room)"
        GUEST = "GUEST", "অতিথি কক্ষ (Guest Room)"
        COMMON = "COMMON", "কমন রুম / পাঠাগার (Common/Reading Room)"

    hall = models.ForeignKey(ResidentialHall, on_delete=models.CASCADE, related_name="rooms")
    floor = models.ForeignKey(HallFloor, on_delete=models.CASCADE, related_name="rooms", null=True, blank=True)
    room_number = models.CharField("কক্ষ নম্বর (Room Number)", max_length=30)
    capacity = models.PositiveIntegerField("আসন ধারণক্ষমতা (Seat Capacity)", default=4, help_text="এই রুমে সর্বোচ্চ কতজন শিক্ষার্থী থাকতে পারবে")
    room_type = models.CharField("কক্ষের ধরন", max_length=20, choices=RoomType.choices, default=RoomType.RESIDENTIAL)
    is_active = models.BooleanField("সক্রিয় কক্ষ (Active)", default=True)
    notes = models.CharField("মন্তব্য", max_length=255, blank=True)

    class Meta:
        ordering = ["room_number"]
        unique_together = [("hall", "room_number")]
        verbose_name = "hall room"
        verbose_name_plural = "hall rooms"

    def __str__(self):
        return f"{self.hall.code} - Room {self.room_number} ({self.capacity} seats)"

    @property
    def allocated_count(self):
        return HallStudent.objects.filter(
            hall=self.hall,
            room_no=self.room_number,
            allotment_type=HallStudent.AllotmentType.RESIDENTIAL
        ).count()

    @property
    def vacant_seats(self):
        return max(0, self.capacity - self.allocated_count)

    @property
    def is_full(self):
        return self.allocated_count >= self.capacity


class HallStudent(models.Model):
    class AllotmentType(models.TextChoices):
        RESIDENTIAL = "RESIDENTIAL", "আবাসিক (Resident)"
        ATTACHED = "ATTACHED", "অনাবাসিক সংযুক্ত (Attached)"

    hall = models.ForeignKey(ResidentialHall, on_delete=models.CASCADE, related_name="students")
    student = models.OneToOneField("academics.Student", on_delete=models.CASCADE, related_name="hall_record")
    room = models.ForeignKey(HallRoom, on_delete=models.SET_NULL, null=True, blank=True, related_name="students")
    allotment_type = models.CharField(max_length=20, choices=AllotmentType.choices, default=AllotmentType.RESIDENTIAL)
    room_no = models.CharField("কক্ষ নম্বর", max_length=20, blank=True)
    seat_no = models.CharField("সিট নম্বর", max_length=20, blank=True)
    allotted_date = models.DateField(null=True, blank=True)
    dues_amount = models.DecimalField("বকেয়া ফি (BDT)", max_digits=8, decimal_places=2, default=0.00)
    is_cleared = models.BooleanField("ক্লিয়ারেন্স প্রাপ্ত", default=True)
    notes = models.CharField(max_length=255, blank=True)

    def save(self, *args, **kwargs):
        if self.room and not self.room_no:
            self.room_no = self.room.room_number
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.student.student_id} - {self.hall.name} (Room: {self.room_no or 'N/A'})"

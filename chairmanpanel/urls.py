from django.urls import path
from . import views

app_name = "chairmanpanel"

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("exam-approvals/", views.exam_approvals, name="exam_approvals"),
    path("exam-approvals/<int:pk>/", views.exam_approval_detail, name="exam_approval_detail"),
    path("admit-cards/", views.admit_cards, name="admit_cards"),
    path("admit-cards/<int:pk>/", views.admit_card_detail, name="admit_card_detail"),
    path("applications/", views.applications, name="applications"),
    path("applications/<int:pk>/", views.application_detail, name="application_detail"),
    path("signature/", views.signature_settings, name="signature"),
    path("students/", views.students, name="students"),
    path("students/<int:pk>/", views.student_detail, name="student_detail"),
    path("faculty/", views.faculty, name="faculty"),
    path("profile/", views.profile, name="profile"),
]

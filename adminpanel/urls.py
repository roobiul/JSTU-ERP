from django.urls import path

from . import views

app_name = "adminpanel"

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("courses/add/", views.add_course, name="add_course"),
    path("courses/offer/", views.course_offer, name="course_offer"),
    path("enrollment-deadline/", views.deadline, name="deadline"),
    path("routine/", views.routine, name="routine"),
    path("exam-schedule/", views.exam_schedule, name="exam_schedule"),
    path("form-fillup/", views.fillup, name="fillup"),
    path("students/", views.student_status, name="student_status"),
    path("approvals/", views.approvals, name="approvals"),
    path("admit-cards/", views.admit_cards, name="admit_cards"),
    path("reports/", views.reports, name="reports"),
    path("website/", views.website, name="website"),
    path("notices/", views.notices, name="notices"),
    path("complaints/", views.complaints, name="complaints"),
    path("mark-seen/", views.mark_seen, name="mark_seen"),
    path("requests/", views.requests_queue, name="requests"),
    path("student-applications/", views.student_applications, name="student_applications"),
    # Residential Hall & Accommodation Management (Admin/Registrar Control)
    path("halls/", views.halls, name="halls"),
    path("halls/create/", views.hall_create, name="hall_create"),
    path("halls/<int:pk>/", views.hall_detail, name="hall_detail"),
    path("halls/<int:pk>/edit/", views.hall_edit, name="hall_edit"),
    path("halls/<int:pk>/batch-generate/", views.hall_batch_generate, name="hall_batch_generate"),
    path("halls/<int:pk>/floors/add/", views.hall_floor_add, name="hall_floor_add"),
    path("halls/<int:pk>/rooms/add/", views.hall_room_add, name="hall_room_add"),
    path("halls/rooms/<int:room_pk>/edit/", views.hall_room_edit, name="hall_room_edit"),
    path("halls/rooms/<int:room_pk>/delete/", views.hall_room_delete, name="hall_room_delete"),
    path("halls/floors/<int:floor_pk>/delete/", views.hall_floor_delete, name="hall_floor_delete"),
    path("users/", views.users, name="users"),
    path("audit/", views.audit, name="audit"),
]

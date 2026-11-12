from django.urls import path

from . import views

app_name = "provostpanel"

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("exam-clearances/", views.exam_clearances, name="exam_clearances"),
    path("exam-clearances/<int:pk>/", views.exam_clearance_detail, name="exam_clearance_detail"),
    path("applications/", views.applications, name="applications"),
    path("applications/<int:pk>/", views.application_detail, name="application_detail"),
    path("residents/", views.residents, name="residents"),
    path("residents/<int:pk>/", views.resident_detail, name="resident_detail"),
    path("rooms/", views.rooms, name="rooms"),
    path("signature/", views.signature_settings, name="signature"),
    path("profile/", views.profile, name="profile"),
]

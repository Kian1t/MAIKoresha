from django.urls import path

from . import recruiting, views

urlpatterns = [
    path("find/", views.directory, {"open_search": True}, name="find_people"),
    path("find/map-results/", recruiting.map_results, name="map_results"),
    path("find/suggest/", recruiting.suggest_skill, name="suggest_skill"),
    path("me/experience/new/", recruiting.edit_job, name="add_job"),
    path("me/experience/<int:pk>/", recruiting.edit_job, name="edit_job"),
    path("", views.home, name="home"),
    path("people/", views.directory, name="directory"),
    path("people/<int:pk>/", views.person, name="person"),
    path("me/", views.edit_profile, name="edit_profile"),
    path("me/projects/new/", views.edit_project, name="add_project"),
    path("me/projects/<int:pk>/", views.edit_project, name="edit_project"),
]

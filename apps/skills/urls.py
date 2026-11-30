from django.urls import path

from . import views

app_name = 'skills'

urlpatterns = [
    path('', views.skill_list_view, name='list'),
    path('synonyms/add/', views.alias_add_view, name='alias_add'),
    path('synonyms/<int:pk>/delete/', views.alias_delete_view, name='alias_delete'),
]
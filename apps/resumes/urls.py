from django.urls import path
from . import views

app_name = 'resumes'

urlpatterns = [
    path('', views.batch_list_view, name='batch_list'),
    path('upload/', views.upload_view, name='upload'),
    path('batches/delete/', views.batch_bulk_delete_view, name='batch_bulk_delete'),
    path('batches/<int:pk>/', views.batch_detail_view, name='batch_detail'),
    path('batches/<int:pk>/delete/', views.batch_delete_view, name='batch_delete'),
    path('batches/<int:pk>/rename/', views.batch_rename_view, name='batch_rename'),
    path('batches/<int:pk>/add/', views.batch_add_resumes_view, name='batch_add_resumes'),
    path('batches/<int:pk>/resumes/delete/', views.resume_bulk_delete_view, name='resume_bulk_delete'),
    path('<int:pk>/', views.resume_detail_view, name='resume_detail'),
    path('<int:pk>/file/', views.resume_file_view, name='resume_file'),
]
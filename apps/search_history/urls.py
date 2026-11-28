from django.urls import path
from . import views

app_name = 'search_history'

urlpatterns = [
    path('', views.history_view, name='history'),
    path('run/', views.run_view, name='run'),
    path('delete/', views.bulk_delete_view, name='bulk_delete'),
    path('<int:pk>/', views.detail_view, name='detail'),
    path('<int:pk>/export/', views.export_view, name='export'),
    path('<int:pk>/delete/', views.delete_view, name='delete'),
]
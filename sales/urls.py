from django.urls import path
from . import views

urlpatterns = [
    path('', views.sales_dashboard, name='sales_dashboard'),

    path('new/', views.sale_create, name='sale_create'),

    path('history/', views.sale_history, name='sale_history'),

    path('<int:sale_id>/', views.sale_detail, name='sale_detail'),

    path('<int:sale_id>/invoice/', views.sale_invoice, name='sale_invoice'),

    path('<int:sale_id>/invoice/pdf/', views.sale_invoice_pdf, name='sale_invoice_pdf'),

    path('<int:sale_id>/cancel/', views.sale_cancel, name='sale_cancel'),
]

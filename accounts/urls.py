from django.urls import path
from . import views

urlpatterns = [
    path('login/', views.UserLoginView.as_view(), name='login'),

    path('logout/', views.logout_view, name='logout'),

    path('password/', views.change_own_password, name='password_change'),

    path('users/', views.user_list, name='user_list'),

    path('users/add/', views.user_add, name='user_add'),

    path('users/<int:user_id>/edit/', views.user_edit, name='user_edit'),

    path('users/<int:user_id>/password/', views.user_set_password, name='user_set_password'),

    path('users/<int:user_id>/toggle-active/', views.user_toggle_active, name='user_toggle_active'),
]

from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import path

from core import views

admin.site.site_header = "PFMS admin"
admin.site.site_title = "PFMS"

urlpatterns = [
    path("", views.home, name="home"),
    path("add/", views.quick_add, name="quick_add"),
    path("add/undo/", views.undo_last, name="undo_last"),
    path("money-in/", views.money_in, name="money_in"),
    path("move/", views.transfer, name="transfer"),
    path("transactions/", views.transactions, name="transactions"),
    path("transactions/<int:pk>/", views.transaction_edit, name="transaction_edit"),
    path("transactions/<int:pk>/void/", views.transaction_void, name="transaction_void"),
    path("accounts/", views.accounts, name="accounts"),
    path("friends/", views.friends, name="friends"),
    path("friends/settle/", views.settle, name="settle"),
    path("habits/", views.habits, name="habits"),
    path("habits/<int:pk>/stop/", views.habit_stop, name="habit_stop"),
    path("settings/", views.settings_view, name="settings"),
    path("setup/", views.setup_owner, name="setup_owner"),
    path("login/", views.PFMSLoginView.as_view(), name="login"),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("admin/", admin.site.urls),
]

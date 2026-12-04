"""Admin screens: a plain back office for checking data during development.

The real, phone-first interface comes in later stages.
"""
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from . import models as m


@admin.register(m.User)
class UserAdmin(BaseUserAdmin):
    pass


class TransactionLineInline(admin.TabularInline):
    model = m.TransactionLine
    extra = 0
    can_delete = False

    def has_change_permission(self, request, obj=None):
        return False  # posted lines change only through the ledger service (Stage 2)

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(m.Transaction)
class TransactionAdmin(admin.ModelAdmin):
    list_display = ("occurred_on", "description", "kind", "category", "status", "user")
    list_filter = ("kind", "status", "source")
    search_fields = ("description",)
    inlines = [TransactionLineInline]
    readonly_fields = ("created_at", "updated_at", "voided_at")


@admin.register(m.AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = ("at", "user", "transaction_ref", "action")
    readonly_fields = [f.name for f in m.AuditLog._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(m.Account)
class AccountAdmin(admin.ModelAdmin):
    list_display = ("name", "kind", "role", "is_system", "is_archived", "user")
    list_filter = ("kind", "role")


@admin.register(m.Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "kind", "account", "is_quick_add", "is_essential", "is_semester_one_off", "user")
    list_filter = ("kind", "is_quick_add")


for model in (
    m.UserSettings,
    m.Inflow,
    m.Budget,
    m.Friend,
    m.FriendGroup,
    m.Split,
    m.SplitShare,
    m.Settlement,
    m.Debt,
    m.Habit,
    m.Holding,
    m.HoldingFlow,
    m.Goal,
    m.NetworthSnapshot,
    m.Rule,
):
    admin.site.register(model)

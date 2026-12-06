from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from django.contrib.auth.models import User

from .roles import can_manage_user


# Replace Django's default User admin with a safer version.

admin.site.unregister(User)


@admin.register(User)
class SafeUserAdmin(UserAdmin):

    def get_readonly_fields(self, request, obj=None):
        readonly = super().get_readonly_fields(request, obj)

        # Without this, an Admin with "change user" permission could tick
        # "superuser status" on their own account. Only superusers may
        # change these fields. Roles are managed on the User Management page.
        if not request.user.is_superuser:
            readonly = (
                *readonly,
                'is_superuser',
                'is_staff',
                'groups',
                'user_permissions',
            )

        return readonly

    def has_change_permission(self, request, obj=None):
        if obj is not None and not can_manage_user(request.user, obj):
            return False
        return super().has_change_permission(request, obj)

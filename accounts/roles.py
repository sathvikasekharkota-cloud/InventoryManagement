"""
User roles for the Inventory Management System.

A role is a Django Group. The group's permissions decide what its
members are allowed to do. The groups are created automatically by
the migration accounts/migrations/0001_create_roles.py.
"""

from django.contrib.auth.models import Group


ADMIN = 'Admin'
STAFF = 'Staff'

ROLE_CHOICES = [
    (ADMIN, 'Admin'),
    (STAFF, 'Staff'),
]


def get_user_role(user):
    """Return 'Admin', 'Staff' or '' (no role) for a user."""

    if not user or not user.is_authenticated:
        return ''

    # Superusers can do everything, so they count as Admin
    if user.is_superuser:
        return ADMIN

    # .all() reuses prefetched groups when the view prefetched them
    group_names = {group.name for group in user.groups.all()}

    if ADMIN in group_names:
        return ADMIN

    if STAFF in group_names:
        return STAFF

    return ''


def assign_role(user, role):
    """Put the user in exactly one role group (Admin or Staff)."""

    group = Group.objects.get(name=role)
    user.groups.set([group])

    # In Django, "is_staff" means "may open the Django Admin site".
    # Only Admins (and superusers) get that.
    user.is_staff = user.is_superuser or role == ADMIN
    user.save(update_fields=['is_staff'])


def can_manage_user(actor, target):
    """
    Can 'actor' edit 'target'?
    Only a superuser may change a superuser account. This stops an
    Admin from taking over a superuser by resetting their password.
    """

    if target.is_superuser and not actor.is_superuser:
        return False

    return True

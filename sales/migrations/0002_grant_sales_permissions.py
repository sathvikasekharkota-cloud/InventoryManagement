"""
Gives the existing roles their Sales permissions:

    Admin -> view, create and cancel sales
    Staff -> view and create sales (cannot cancel)

This migration only ADDS permissions to the two groups. It does not
change any user, product, stock quantity or stock transaction.
"""

from django.contrib.auth.management import create_permissions
from django.db import migrations


SALES_PERMISSIONS = {
    'Admin': ['view_sale', 'add_sale', 'cancel_sale'],
    'Staff': ['view_sale', 'add_sale'],
}


def grant_permissions(apps, schema_editor):

    # Make sure the new Sale permissions exist (on a fresh database Django
    # would only create them after all migrations have finished).
    for app_config in apps.get_app_configs():
        app_config.models_module = True
        create_permissions(app_config, apps=apps, verbosity=0)
        app_config.models_module = None

    Group = apps.get_model('auth', 'Group')
    Permission = apps.get_model('auth', 'Permission')

    for role, codenames in SALES_PERMISSIONS.items():
        group, created = Group.objects.get_or_create(name=role)
        group.permissions.add(*Permission.objects.filter(
            content_type__app_label='sales',
            codename__in=codenames
        ))


def remove_permissions(apps, schema_editor):
    Group = apps.get_model('auth', 'Group')
    Permission = apps.get_model('auth', 'Permission')

    for role, codenames in SALES_PERMISSIONS.items():
        group = Group.objects.filter(name=role).first()
        if group:
            group.permissions.remove(*Permission.objects.filter(
                content_type__app_label='sales',
                codename__in=codenames
            ))


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0001_create_roles'),
        ('sales', '0001_initial'),
    ]

    operations = [
        migrations.RunPython(grant_permissions, remove_permissions),
    ]

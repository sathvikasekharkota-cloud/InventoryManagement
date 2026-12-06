"""
Creates the two user roles as Django Groups and gives them permissions.

This migration only ADDS two groups. It does not change or delete any
existing user, product or stock transaction.
"""

from django.contrib.auth.management import create_permissions
from django.db import migrations


ROLE_PERMISSIONS = {
    'Admin': [
        'products.view_product',
        'products.add_product',
        'products.change_product',
        'products.delete_product',
        'inventory.view_stocktransaction',
        'inventory.add_stocktransaction',
        'auth.view_user',
        'auth.add_user',
        'auth.change_user',
    ],
    'Staff': [
        'products.view_product',
        'inventory.view_stocktransaction',
        'inventory.add_stocktransaction',
    ],
}


def create_roles(apps, schema_editor):

    # On a brand-new database Django creates permissions only AFTER all
    # migrations finish, so create them now to be sure they exist.
    for app_config in apps.get_app_configs():
        app_config.models_module = True
        create_permissions(app_config, apps=apps, verbosity=0)
        app_config.models_module = None

    Group = apps.get_model('auth', 'Group')
    Permission = apps.get_model('auth', 'Permission')

    for role, permission_names in ROLE_PERMISSIONS.items():

        group, created = Group.objects.get_or_create(name=role)

        permissions = []
        for name in permission_names:
            app_label, codename = name.split('.')
            permissions.append(
                Permission.objects.get(
                    content_type__app_label=app_label,
                    codename=codename
                )
            )

        group.permissions.set(permissions)


def remove_roles(apps, schema_editor):
    Group = apps.get_model('auth', 'Group')
    Group.objects.filter(name__in=ROLE_PERMISSIONS.keys()).delete()


class Migration(migrations.Migration):

    dependencies = [
        ('auth', '0012_alter_user_first_name_max_length'),
        ('contenttypes', '0002_remove_content_type_name'),
        ('products', '0002_alter_product_price'),
        ('inventory', '0001_initial'),
    ]

    operations = [
        migrations.RunPython(create_roles, remove_roles),
    ]

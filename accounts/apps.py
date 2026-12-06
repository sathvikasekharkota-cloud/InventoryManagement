from django.apps import AppConfig


class AccountsConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'accounts'

    def ready(self):
        from django.contrib.auth import get_user_model
        from django.contrib.auth.signals import user_logged_in, user_login_failed

        from . import ratelimit

        def count_failed_login(sender, credentials, request=None, **kwargs):
            username = credentials.get(get_user_model().USERNAME_FIELD, credentials.get('username'))
            ratelimit.record_failure(request, username)

        def clear_failed_logins(sender, request, user, **kwargs):
            ratelimit.reset(request, user.get_username())

        user_login_failed.connect(count_failed_login, dispatch_uid='accounts.count_failed_login')
        user_logged_in.connect(clear_failed_logins, dispatch_uid='accounts.clear_failed_logins')

from django.contrib.auth.backends import ModelBackend
from django.core.exceptions import PermissionDenied

from . import ratelimit


class RateLimitedModelBackend(ModelBackend):
    """Django's normal login check, refused while too many wrong
    passwords were tried (see accounts/ratelimit.py).

    Raising PermissionDenied makes Django stop at once without checking
    the password, and the login form shows its normal error.
    """

    def authenticate(self, request, username=None, password=None, **kwargs):
        if username is None:
            username = kwargs.get(self._user_model_username_field())
        if ratelimit.is_locked(request, username):
            raise PermissionDenied('Too many failed login attempts.')
        return super().authenticate(request, username=username, password=password, **kwargs)

    @staticmethod
    def _user_model_username_field():
        from django.contrib.auth import get_user_model
        return get_user_model().USERNAME_FIELD

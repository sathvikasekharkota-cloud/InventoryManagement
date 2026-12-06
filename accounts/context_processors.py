from .roles import get_user_role


def user_role(request):
    """Makes {{ user_role }} ('Admin', 'Staff' or '') available in every template."""

    return {
        'user_role': get_user_role(getattr(request, 'user', None))
    }

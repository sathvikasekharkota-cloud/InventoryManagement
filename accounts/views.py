from django.contrib import messages
from django.contrib.auth import logout, update_session_auth_hash
from django.contrib.auth.decorators import permission_required
from django.contrib.auth.forms import PasswordChangeForm, SetPasswordForm
from django.contrib.auth.models import User
from django.contrib.auth.views import LoginView
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import render, redirect, get_object_or_404
from django.views.decorators.http import require_POST

from . import ratelimit
from .forms import UserCreateForm, UserUpdateForm
from .roles import assign_role, can_manage_user, get_user_role


# Login / Logout

class UserLoginView(LoginView):

    # Uses Django's built-in AuthenticationForm:
    # - checks the hashed password
    # - refuses inactive users
    # - shows one general error so attackers can't tell which part was wrong
    template_name = 'accounts/login.html'

    # Already logged in? Go straight to the dashboard.
    redirect_authenticated_user = True

    def form_invalid(self, form):
        # Too many wrong passwords: say so clearly (status 429 = "too many requests").
        # The limit itself is enforced in accounts/backends.py.
        username = self.request.POST.get('username', '')
        if ratelimit.is_locked(self.request, username):
            context = self.get_context_data(
                form=form,
                lockout_message=(
                    'Too many failed login attempts. For your security, please wait '
                    f'{ratelimit.lockout_minutes()} minutes and try again.'
                ),
            )
            return self.render_to_response(context, status=429)
        return super().form_invalid(form)


@require_POST
def logout_view(request):

    # Logout only by POST (with CSRF token), so another website
    # can't log you out with a hidden link.
    logout(request)
    messages.success(request, 'You have been logged out.')
    return redirect('login')


def change_own_password(request):

    if request.method == 'POST':

        form = PasswordChangeForm(request.user, request.POST)

        if form.is_valid():
            user = form.save()

            # Keep this user logged in after the password change
            update_session_auth_hash(request, user)

            messages.success(request, 'Your password was changed successfully!')
            return redirect('product_dashboard')

    else:
        form = PasswordChangeForm(request.user)

    return render(
        request,
        'accounts/password_change.html',
        {'form': form}
    )


# User Management (Admin only)

def get_manageable_user(request, user_id):
    """Load a user, or refuse if the logged-in user may not manage them."""

    target = get_object_or_404(User, id=user_id)

    if not can_manage_user(request.user, target):
        raise PermissionDenied('Only a superuser can change a superuser account.')

    return target


@permission_required('auth.view_user', raise_exception=True)
def user_list(request):

    users = User.objects.prefetch_related('groups').order_by('username')

    # Never send passwords to the template; only safe fields are shown.
    rows = [
        {
            'user': user,
            'role': get_user_role(user),
            'can_manage': can_manage_user(request.user, user),
            'is_self': user.id == request.user.id,
        }
        for user in users
    ]

    return render(
        request,
        'accounts/user_list.html',
        {'rows': rows}
    )


@permission_required('auth.add_user', raise_exception=True)
def user_add(request):

    if request.method == 'POST':

        form = UserCreateForm(request.POST)

        if form.is_valid():

            with transaction.atomic():
                user = form.save(commit=False)
                user.is_active = form.cleaned_data['is_active']
                user.save()
                assign_role(user, form.cleaned_data['role'])

            messages.success(
                request,
                f'User "{user.username}" was created as {form.cleaned_data["role"]}.'
            )
            return redirect('user_list')

    else:
        form = UserCreateForm()

    return render(
        request,
        'accounts/user_form.html',
        {'form': form, 'is_new': True}
    )


@permission_required('auth.change_user', raise_exception=True)
def user_edit(request, user_id):

    target = get_manageable_user(request, user_id)
    editing_self = target.id == request.user.id

    if request.method == 'POST':

        form = UserUpdateForm(request.POST, instance=target, editing_self=editing_self)

        if form.is_valid():

            with transaction.atomic():
                user = form.save()

                # Superusers keep full access; their groups are not changed
                if not user.is_superuser:
                    assign_role(user, form.cleaned_data['role'])

            messages.success(request, f'User "{user.username}" was updated successfully!')
            return redirect('user_list')

    else:
        form = UserUpdateForm(instance=target, editing_self=editing_self)

    return render(
        request,
        'accounts/user_form.html',
        {'form': form, 'is_new': False, 'target': target}
    )


@permission_required('auth.change_user', raise_exception=True)
def user_set_password(request, user_id):

    target = get_manageable_user(request, user_id)

    if request.method == 'POST':

        # SetPasswordForm checks the password rules and saves it hashed
        form = SetPasswordForm(target, request.POST)

        if form.is_valid():
            form.save()

            if target.id == request.user.id:
                update_session_auth_hash(request, target)

            messages.success(request, f'Password for "{target.username}" was changed successfully!')
            return redirect('user_list')

    else:
        form = SetPasswordForm(target)

    return render(
        request,
        'accounts/user_password.html',
        {'form': form, 'target': target}
    )


@require_POST
@permission_required('auth.change_user', raise_exception=True)
def user_toggle_active(request, user_id):

    target = get_manageable_user(request, user_id)

    if target.id == request.user.id:
        messages.error(request, 'You cannot deactivate your own account.')
        return redirect('user_list')

    target.is_active = not target.is_active
    target.save(update_fields=['is_active'])

    status = 'activated' if target.is_active else 'deactivated'
    messages.success(request, f'User "{target.username}" was {status}.')
    return redirect('user_list')

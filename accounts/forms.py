from django import forms
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth.models import User

from .roles import ROLE_CHOICES, STAFF, get_user_role


class UserCreateForm(UserCreationForm):

    # UserCreationForm already gives: username, password1, password2.
    # It checks both passwords match, runs the password rules in
    # settings.AUTH_PASSWORD_VALIDATORS, and stores the password HASHED.

    role = forms.ChoiceField(
        choices=ROLE_CHOICES,
        initial=STAFF
    )

    is_active = forms.BooleanField(
        required=False,
        initial=True,
        label='Active (can log in)'
    )

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ('username', 'first_name', 'last_name', 'email')


class UserUpdateForm(forms.ModelForm):

    role = forms.ChoiceField(choices=ROLE_CHOICES)

    class Meta:
        model = User
        fields = ('first_name', 'last_name', 'email', 'is_active')
        labels = {
            'is_active': 'Active (can log in)',
        }

    def __init__(self, *args, editing_self=False, **kwargs):
        super().__init__(*args, **kwargs)

        self.fields['role'].initial = get_user_role(self.instance) or STAFF

        # A superuser always has full access, so a role would have no effect
        if self.instance.is_superuser:
            self.fields['role'].disabled = True
            self.fields['role'].help_text = 'Superusers always have full Admin access.'

        # You cannot remove your own Admin role or deactivate yourself,
        # so you can never lock yourself out by mistake.
        # A disabled field ignores whatever the browser sends.
        if editing_self:
            self.fields['role'].disabled = True
            self.fields['is_active'].disabled = True
            self.fields['role'].help_text = 'You cannot change your own role.'
            self.fields['is_active'].help_text = 'You cannot deactivate your own account.'

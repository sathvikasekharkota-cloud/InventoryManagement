import os
import subprocess
import sys
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import Group, User
from django.contrib.staticfiles import finders
from django.core.cache import caches
from django.test import TestCase, override_settings
from django.urls import reverse

from .roles import ADMIN, STAFF, assign_role, get_user_role


PASSWORD = 'Str0ng-Pass-2026'


def make_user(username, role=None, password=PASSWORD, **extra):
    user = User.objects.create_user(username=username, password=password, **extra)
    if role:
        assign_role(user, role)
    return user


class RoleSetupTests(TestCase):

    def test_groups_created_by_migration_with_correct_permissions(self):
        perms = lambda name: sorted(
            f'{p.content_type.app_label}.{p.codename}'
            for p in Group.objects.get(name=name).permissions.all()
        )
        self.assertEqual(perms(ADMIN), [
            'auth.add_user', 'auth.change_user', 'auth.view_user',
            'inventory.add_stocktransaction', 'inventory.view_stocktransaction',
            'products.add_product', 'products.change_product',
            'products.delete_product', 'products.view_product',
            'sales.add_sale', 'sales.cancel_sale', 'sales.view_sale',
        ])
        self.assertEqual(perms(STAFF), [
            'inventory.add_stocktransaction', 'inventory.view_stocktransaction',
            'products.view_product',
            'sales.add_sale', 'sales.view_sale',
        ])

    def test_get_user_role(self):
        self.assertEqual(get_user_role(make_user('a', ADMIN)), ADMIN)
        self.assertEqual(get_user_role(make_user('s', STAFF)), STAFF)
        self.assertEqual(get_user_role(make_user('n')), '')
        self.assertEqual(get_user_role(User.objects.create_superuser('su', password=PASSWORD)), ADMIN)

    def test_only_admin_role_gets_django_admin_access(self):
        self.assertTrue(make_user('a', ADMIN).is_staff)
        self.assertFalse(make_user('s', STAFF).is_staff)


class LoginLogoutTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.admin = make_user('boss', ADMIN)
        cls.staff = make_user('worker', STAFF)

    def setUp(self):
        caches['login_attempts'].clear()     # failed-login counters from other tests

    def login(self, username, password=PASSWORD, **extra):
        return self.client.post(reverse('login'), {'username': username, 'password': password, **extra})

    def test_login_page_loads_with_csrf(self):
        response = self.client.get(reverse('login'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'csrfmiddlewaretoken')
        self.assertContains(response, 'name="password"')

    def test_admin_login_redirects_to_dashboard(self):
        response = self.login('boss')
        self.assertRedirects(response, reverse('product_dashboard'))
        page = self.client.get(reverse('product_dashboard'))
        self.assertContains(page, 'boss')
        self.assertContains(page, 'role-admin">Admin<')

    def test_staff_login_shows_staff_role(self):
        self.assertRedirects(self.login('worker'), reverse('product_dashboard'))
        self.assertContains(self.client.get(reverse('product_dashboard')), 'role-staff">Staff<')

    def test_incorrect_password_shows_error(self):
        response = self.login('boss', 'wrong-password')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Please enter a correct username and password')
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_unknown_user_gets_same_error(self):
        self.assertContains(self.login('nobody'), 'Please enter a correct username and password')

    def test_inactive_user_cannot_login(self):
        make_user('sleepy', STAFF, is_active=False)
        response = self.login('sleepy')
        self.assertEqual(response.status_code, 200)
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_login_requires_csrf(self):
        client = self.client_class(enforce_csrf_checks=True)
        response = client.post(reverse('login'), {'username': 'boss', 'password': PASSWORD})
        self.assertEqual(response.status_code, 403)

    def test_next_parameter_is_followed_but_external_urls_ignored(self):
        response = self.login('worker', next='/inventory/history/')
        self.assertRedirects(response, '/inventory/history/')
        self.client.logout()
        response = self.login('worker', next='https://evil.example.com/')
        self.assertRedirects(response, reverse('product_dashboard'))

    def test_logged_in_user_visiting_login_goes_to_dashboard(self):
        self.client.force_login(self.staff)
        self.assertRedirects(self.client.get(reverse('login')), reverse('product_dashboard'))

    def test_logout(self):
        self.client.force_login(self.admin)
        response = self.client.post(reverse('logout'), follow=True)
        self.assertRedirects(response, reverse('login'))
        self.assertContains(response, 'You have been logged out.')
        self.assertNotIn('_auth_user_id', self.client.session)
        # After logout the dashboard needs login again
        self.assertRedirects(self.client.get('/'), '/accounts/login/?next=/')

    def test_logout_by_get_is_not_allowed(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse('logout')).status_code, 405)
        self.assertIn('_auth_user_id', self.client.session)


class LoginRequiredTests(TestCase):

    def test_every_page_requires_login(self):
        protected = [
            '/', '/products/', '/products/add/', '/products/edit/1/', '/products/delete/1/',
            '/inventory/stock-in/', '/inventory/stock-out/', '/inventory/history/',
            '/accounts/users/', '/accounts/users/add/', '/accounts/users/1/edit/',
            '/accounts/users/1/password/', '/accounts/password/',
        ]
        for url in protected:
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 302)
                self.assertTrue(response['Location'].startswith('/accounts/login/?next='), response['Location'])

    def test_anonymous_post_changes_nothing(self):
        self.client.post('/accounts/users/add/', {'username': 'hacker', 'password1': PASSWORD, 'password2': PASSWORD, 'role': ADMIN})
        self.assertFalse(User.objects.filter(username='hacker').exists())


class DjangoAdminAccessTests(TestCase):

    def test_staff_cannot_open_admin_panel(self):
        self.client.force_login(make_user('worker', STAFF))
        for url in ['/admin/', '/admin/products/product/', '/admin/auth/user/']:
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 302)
                self.assertIn('/admin/login/', response['Location'])

    def test_admin_can_open_admin_panel(self):
        self.client.force_login(make_user('boss', ADMIN))
        self.assertEqual(self.client.get('/admin/').status_code, 200)

    def test_admin_role_cannot_make_itself_superuser_in_django_admin(self):
        boss = make_user('boss', ADMIN)
        self.client.force_login(boss)
        url = f'/admin/auth/user/{boss.id}/change/'
        self.assertEqual(self.client.get(url).status_code, 200)
        self.client.post(url, {
            'username': 'boss', 'is_active': 'on', 'is_staff': 'on', 'is_superuser': 'on',
            'date_joined_0': '2026-01-01', 'date_joined_1': '00:00:00',
        })
        boss.refresh_from_db()
        self.assertFalse(boss.is_superuser)

    def test_admin_role_cannot_edit_superuser_in_django_admin(self):
        su = User.objects.create_superuser('root', password=PASSWORD)
        self.client.force_login(make_user('boss', ADMIN))
        self.assertEqual(self.client.get(f'/admin/auth/user/{su.id}/password/').status_code, 403)


class UserManagementTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.admin = make_user('boss', ADMIN)
        cls.staff = make_user('worker', STAFF)

    def setUp(self):
        self.client.force_login(self.admin)

    def add_user(self, **data):
        payload = {'username': 'newbie', 'first_name': 'New', 'last_name': 'User', 'email': 'new@example.com',
                   'password1': PASSWORD, 'password2': PASSWORD, 'role': STAFF, 'is_active': 'on'}
        payload.update(data)
        return self.client.post(reverse('user_add'), payload)

    def test_user_list_shows_users_without_passwords(self):
        response = self.client.get(reverse('user_list'))
        self.assertContains(response, 'boss')
        self.assertContains(response, 'worker')
        self.assertNotContains(response, 'pbkdf2')
        self.assertNotContains(response, self.admin.password)

    def test_admin_adds_staff_user(self):
        response = self.add_user()
        self.assertRedirects(response, reverse('user_list'))
        user = User.objects.get(username='newbie')
        self.assertEqual(get_user_role(user), STAFF)
        self.assertFalse(user.is_staff)
        self.assertTrue(user.is_active)
        self.assertNotEqual(user.password, PASSWORD)
        self.assertTrue(user.password.startswith('pbkdf2_'))
        self.assertTrue(self.client_class().login(username='newbie', password=PASSWORD))

    def test_admin_adds_admin_user(self):
        self.add_user(username='boss2', role=ADMIN)
        user = User.objects.get(username='boss2')
        self.assertEqual(get_user_role(user), ADMIN)
        self.assertTrue(user.is_staff)

    def test_add_user_validation(self):
        self.assertContains(self.add_user(password1='123', password2='123'), 'This password is too short')
        self.assertContains(self.add_user(password2='Different-Pass-1'), 'didn’t match')
        self.assertContains(self.add_user(username='worker'), 'already exists')
        self.assertContains(self.add_user(role='Superuser'), 'Select a valid choice')
        self.assertFalse(User.objects.filter(username='newbie').exists())

    def test_admin_changes_role(self):
        url = reverse('user_edit', args=[self.staff.id])
        data = {'first_name': '', 'last_name': '', 'email': '', 'is_active': 'on'}
        self.client.post(url, {**data, 'role': ADMIN})
        self.staff.refresh_from_db()
        self.assertEqual(get_user_role(self.staff), ADMIN)
        self.assertTrue(self.staff.is_staff)
        self.client.post(url, {**data, 'role': STAFF})
        self.staff.refresh_from_db()
        self.assertEqual(get_user_role(self.staff), STAFF)
        self.assertFalse(self.staff.is_staff)
        self.assertEqual(self.staff.groups.count(), 1)

    def test_deactivate_and_activate(self):
        url = reverse('user_toggle_active', args=[self.staff.id])
        self.client.post(url)
        self.staff.refresh_from_db()
        self.assertFalse(self.staff.is_active)
        self.client.post(url)
        self.staff.refresh_from_db()
        self.assertTrue(self.staff.is_active)

    def test_toggle_requires_post(self):
        self.assertEqual(self.client.get(reverse('user_toggle_active', args=[self.staff.id])).status_code, 405)

    def test_deactivated_user_is_logged_out_and_cannot_login(self):
        staff_client = self.client_class()
        staff_client.force_login(self.staff)
        self.client.post(reverse('user_toggle_active', args=[self.staff.id]))
        self.assertEqual(staff_client.get('/').status_code, 302)
        self.assertFalse(staff_client.login(username='worker', password=PASSWORD))

    def test_cannot_deactivate_or_demote_yourself(self):
        self.client.post(reverse('user_toggle_active', args=[self.admin.id]))
        self.client.post(reverse('user_edit', args=[self.admin.id]),
                         {'first_name': 'Big', 'last_name': '', 'email': '', 'role': STAFF})
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.is_active)
        self.assertEqual(get_user_role(self.admin), ADMIN)
        self.assertEqual(self.admin.first_name, 'Big')

    def test_admin_sets_password(self):
        response = self.client.post(reverse('user_set_password', args=[self.staff.id]),
                                    {'new_password1': 'Brand-New-Pass-9', 'new_password2': 'Brand-New-Pass-9'})
        self.assertRedirects(response, reverse('user_list'))
        self.assertTrue(self.client_class().login(username='worker', password='Brand-New-Pass-9'))
        self.assertFalse(self.client_class().login(username='worker', password=PASSWORD))

    def test_weak_password_rejected(self):
        response = self.client.post(reverse('user_set_password', args=[self.staff.id]),
                                    {'new_password1': 'password', 'new_password2': 'password'})
        self.assertContains(response, 'too common')

    def test_admin_cannot_manage_superuser(self):
        su = User.objects.create_superuser('root', password=PASSWORD)
        for url in [reverse('user_edit', args=[su.id]), reverse('user_set_password', args=[su.id])]:
            self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(self.client.post(reverse('user_toggle_active', args=[su.id])).status_code, 403)
        su.refresh_from_db()
        self.assertTrue(su.is_active)

    def test_superuser_can_manage_everyone(self):
        su = User.objects.create_superuser('root', password=PASSWORD)
        self.client.force_login(su)
        self.assertEqual(self.client.get(reverse('user_edit', args=[self.admin.id])).status_code, 200)

    def test_editing_a_superuser_never_changes_their_groups(self):
        su = User.objects.create_superuser('root', password=PASSWORD)
        other_su = User.objects.create_superuser('root2', password=PASSWORD)
        self.client.force_login(su)
        for target in [su, other_su]:
            response = self.client.get(reverse('user_edit', args=[target.id]))
            self.assertTrue(response.context['form'].fields['role'].disabled)
            self.client.post(reverse('user_edit', args=[target.id]),
                             {'first_name': 'Changed', 'last_name': '', 'email': '', 'is_active': 'on', 'role': STAFF})
            target.refresh_from_db()
            self.assertEqual(target.first_name, 'Changed')
            self.assertTrue(target.is_superuser)
            self.assertTrue(target.is_staff)
            self.assertEqual(target.groups.count(), 0)


class StaffCannotManageUsersTests(TestCase):

    def test_staff_gets_403_everywhere_in_user_management(self):
        staff = make_user('worker', STAFF)
        other = make_user('other', STAFF)
        self.client.force_login(staff)
        for url in [reverse('user_list'), reverse('user_add'),
                    reverse('user_edit', args=[other.id]), reverse('user_set_password', args=[other.id])]:
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 403)
                self.assertContains(response, "You don't have permission", status_code=403)
        self.client.post(reverse('user_toggle_active', args=[other.id]))
        self.client.post(reverse('user_add'), {'username': 'x', 'password1': PASSWORD, 'password2': PASSWORD, 'role': ADMIN})
        self.client.post(reverse('user_edit', args=[staff.id]), {'role': ADMIN, 'is_active': 'on'})
        other.refresh_from_db()
        staff.refresh_from_db()
        self.assertTrue(other.is_active)
        self.assertFalse(User.objects.filter(username='x').exists())
        self.assertEqual(get_user_role(staff), STAFF)


class OwnPasswordTests(TestCase):

    def test_user_changes_own_password_and_stays_logged_in(self):
        staff = make_user('worker', STAFF)
        self.client.force_login(staff)
        response = self.client.post(reverse('password_change'), {
            'old_password': PASSWORD, 'new_password1': 'Another-Pass-77', 'new_password2': 'Another-Pass-77'})
        self.assertRedirects(response, reverse('product_dashboard'))
        self.assertEqual(self.client.get('/').status_code, 200)
        self.assertTrue(self.client_class().login(username='worker', password='Another-Pass-77'))

    def test_wrong_old_password(self):
        self.client.force_login(make_user('worker', STAFF))
        response = self.client.post(reverse('password_change'), {
            'old_password': 'nope', 'new_password1': 'Another-Pass-77', 'new_password2': 'Another-Pass-77'})
        self.assertContains(response, 'Your old password was entered incorrectly')


class LayoutTests(TestCase):

    def test_sidebar_links_depend_on_role(self):
        admin_links = ['/products/', '/products/add/', '/inventory/stock-in/', '/inventory/stock-out/',
                       '/inventory/history/', '/accounts/users/', '/admin/']
        self.client.force_login(make_user('boss', ADMIN))
        page = self.client.get('/').content.decode()
        for link in admin_links:
            self.assertIn(f'href="{link}"', page)
        self.assertIn('Reports', page)

        self.client.force_login(make_user('worker', STAFF))
        page = self.client.get('/').content.decode()
        for link in ['/products/', '/inventory/stock-in/', '/inventory/stock-out/', '/inventory/history/']:
            self.assertIn(f'href="{link}"', page)
        for link in ['/products/add/', '/accounts/users/', '/admin/']:
            self.assertNotIn(f'href="{link}"', page)
        self.assertNotIn('Reports', page)

    def test_no_role_user_sees_notice_only(self):
        self.client.force_login(make_user('nobody'))
        response = self.client.get('/')
        self.assertContains(response, 'does not have a role yet')
        self.assertNotContains(response, 'Total Stock Value')

    def test_header_shows_username_role_and_logout_form(self):
        self.client.force_login(make_user('worker', STAFF))
        response = self.client.get('/')
        self.assertContains(response, '<span class="user-name">worker</span>', html=True)
        self.assertContains(response, f'action="{reverse("logout")}"')

    def test_mobile_responsive_layout(self):
        self.client.force_login(make_user('worker', STAFF))
        response = self.client.get('/')
        self.assertContains(response, 'name="viewport"')
        self.assertContains(response, '/static/css/style.css')
        css_path = finders.find('css/style.css')
        self.assertIsNotNone(css_path)
        with open(css_path, encoding='utf-8') as css:
            content = css.read()
        for rule in ['@media (max-width: 768px)', '@media (max-width: 500px)', 'position: static']:
            self.assertIn(rule, content)


# ---------------------------------------------------------------------------
# Login attempt limits
# ---------------------------------------------------------------------------

@override_settings(LOGIN_RATE_LIMIT={'attempts_per_user': 3, 'attempts_per_ip': 6,
                                     'window_seconds': 900, 'cache': 'login_attempts'})
class LoginRateLimitTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.staff = make_user('worker', STAFF)
        cls.admin = make_user('boss', ADMIN)

    def setUp(self):
        caches['login_attempts'].clear()

    def tearDown(self):
        caches['login_attempts'].clear()

    def login(self, username, password, ip='10.0.0.1'):
        return self.client.post(reverse('login'), {'username': username, 'password': password},
                                REMOTE_ADDR=ip)

    def test_locked_after_too_many_wrong_passwords_even_with_correct_password(self):
        for _ in range(2):
            self.assertEqual(self.login('worker', 'wrong').status_code, 200)
        # The attempt that reaches the limit already shows the lock message
        self.assertEqual(self.login('worker', 'wrong').status_code, 429)
        response = self.login('worker', PASSWORD)          # correct password, but locked
        self.assertEqual(response.status_code, 429)
        self.assertContains(response, 'Too many failed login attempts', status_code=429)
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_username_case_does_not_bypass_the_limit(self):
        for name in ['worker', 'WORKER', 'Worker']:
            self.login(name, 'wrong')
        self.assertEqual(self.login('worker', PASSWORD).status_code, 429)

    def test_lock_is_per_ip_and_username(self):
        for _ in range(3):
            self.login('worker', 'wrong', ip='10.0.0.1')
        # Same user from another computer, and another user from the same computer, still work
        self.assertEqual(self.login('worker', PASSWORD, ip='10.0.0.2').status_code, 302)
        self.client.logout()
        self.assertEqual(self.login('boss', PASSWORD, ip='10.0.0.1').status_code, 302)

    def test_ip_limit_across_usernames(self):
        for n in range(6):
            self.login(f'guess{n}', 'wrong')
        self.assertEqual(self.login('boss', PASSWORD).status_code, 429)

    def test_successful_login_resets_counter(self):
        self.login('worker', 'wrong')
        self.login('worker', 'wrong')
        self.assertEqual(self.login('worker', PASSWORD).status_code, 302)
        self.client.logout()
        self.login('worker', 'wrong')
        self.login('worker', 'wrong')
        self.assertEqual(self.login('worker', PASSWORD).status_code, 302)   # not locked

    def test_lock_expires(self):
        for _ in range(3):
            self.login('worker', 'wrong')
        self.assertEqual(self.login('worker', PASSWORD).status_code, 429)
        caches['login_attempts'].clear()                   # same as the 15 minutes passing
        self.assertEqual(self.login('worker', PASSWORD).status_code, 302)

    def test_django_admin_login_is_limited_too(self):
        for _ in range(3):
            self.client.post('/admin/login/', {'username': 'boss', 'password': 'wrong'}, REMOTE_ADDR='10.0.0.1')
        self.client.post('/admin/login/', {'username': 'boss', 'password': PASSWORD}, REMOTE_ADDR='10.0.0.1')
        self.assertNotIn('_auth_user_id', self.client.session)


# ---------------------------------------------------------------------------
# Production settings (run in a separate process with production variables)
# ---------------------------------------------------------------------------

class ProductionSettingsTests(TestCase):

    def run_manage(self, *args, **env_vars):
        env = {k: v for k, v in os.environ.items() if not k.startswith(('DJANGO_', 'LOGIN_'))}
        env.update(env_vars, PYTHONDONTWRITEBYTECODE='1')
        return subprocess.run([sys.executable, 'manage.py', *args], cwd=Path(settings.BASE_DIR),
                              env=env, capture_output=True, text=True, timeout=120)

    def test_production_refuses_to_start_without_secret_key(self):
        # An empty value also overrides a key in the local .env file
        result = self.run_manage('check', DJANGO_DEBUG='False', DJANGO_SECRET_KEY='')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('DJANGO_SECRET_KEY is not set', result.stderr)

    def test_production_settings_pass_deploy_check(self):
        result = self.run_manage(
            'check', '--deploy', '--fail-level', 'WARNING',
            DJANGO_DEBUG='False',
            DJANGO_SECRET_KEY='test-only-fake-key-for-the-deploy-check-9f3K2mQ7xZ1vB8nL4pR6',   # not a real secret
            DJANGO_ALLOWED_HOSTS='shop.example.com',
            DJANGO_SECURE_HSTS_SECONDS='31536000',
            DJANGO_SECURE_HSTS_INCLUDE_SUBDOMAINS='True',
            DJANGO_SECURE_HSTS_PRELOAD='True',
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_local_development_settings(self):
        # Running tests locally uses the .env file: DEBUG on, local hosts only
        self.assertIn('127.0.0.1', settings.ALLOWED_HOSTS)
        self.assertTrue(settings.SESSION_COOKIE_HTTPONLY)
        self.assertEqual(settings.X_FRAME_OPTIONS, 'DENY')

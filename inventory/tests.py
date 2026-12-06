from datetime import datetime, timedelta, timezone as dt_timezone
from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from accounts.roles import ADMIN, STAFF, assign_role
from products.models import Product
from .models import StockTransaction


def make_user(username, role=None):
    user = User.objects.create_user(username=username, password='Str0ng-Pass-2026')
    if role:
        assign_role(user, role)
    return user


class InventoryTestBase(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.admin = make_user('boss', ADMIN)
        cls.staff = make_user('worker', STAFF)
        cls.laptop = Product.objects.create(product_name='Laptop', product_code='LP001',
                                            category='Electronics', price='50000', quantity=3)

    def stock(self):
        return Product.objects.get(id=self.laptop.id).quantity


class StaffStockTests(InventoryTestBase):

    def setUp(self):
        self.client.force_login(self.staff)

    def test_staff_stock_in(self):
        response = self.client.post(reverse('stock_in'),
                                    {'product': self.laptop.id, 'quantity': '10', 'note': 'Supplier'}, follow=True)
        self.assertContains(response, 'Stock added successfully! 10 added to Laptop. New stock: 13.')
        self.assertEqual(self.stock(), 13)
        record = StockTransaction.objects.get()
        self.assertEqual((record.transaction_type, record.quantity, record.note), ('IN', 10, 'Supplier'))

    def test_staff_stock_out(self):
        response = self.client.post(reverse('stock_out'), {'product': self.laptop.id, 'quantity': '2'}, follow=True)
        self.assertContains(response, 'Stock removed successfully! 2 issued from Laptop. New stock: 1.')
        self.assertEqual(self.stock(), 1)
        self.assertEqual(StockTransaction.objects.get().transaction_type, 'OUT')

    def test_stock_out_all_then_never_negative(self):
        self.client.post(reverse('stock_out'), {'product': self.laptop.id, 'quantity': '3'})
        self.assertEqual(self.stock(), 0)
        response = self.client.post(reverse('stock_out'), {'product': self.laptop.id, 'quantity': '1'})
        self.assertContains(response, 'Not enough stock for Laptop. Available: 0, requested: 1.')
        self.assertEqual(self.stock(), 0)
        self.assertEqual(StockTransaction.objects.count(), 1)

    def test_insufficient_stock(self):
        response = self.client.post(reverse('stock_out'), {'product': self.laptop.id, 'quantity': '4'})
        self.assertContains(response, 'Available: 3, requested: 4.')
        self.assertEqual(self.stock(), 3)
        self.assertEqual(StockTransaction.objects.count(), 0)

    def test_invalid_quantities_rejected(self):
        for url in [reverse('stock_in'), reverse('stock_out')]:
            for quantity in ['0', '-5', 'abc', '2.5', '']:
                with self.subTest(url=url, quantity=quantity):
                    response = self.client.post(url, {'product': self.laptop.id, 'quantity': quantity})
                    self.assertEqual(response.status_code, 200)
                    self.assertContains(response, 'errorlist')
        self.assertContains(self.client.post(reverse('stock_in'), {'product': '9999', 'quantity': '1'}), 'errorlist')
        self.assertEqual(self.stock(), 3)
        self.assertEqual(StockTransaction.objects.count(), 0)

    def test_stock_forms_require_csrf(self):
        client = self.client_class(enforce_csrf_checks=True)
        client.force_login(self.staff)
        for url in [reverse('stock_in'), reverse('stock_out')]:
            self.assertEqual(client.post(url, {'product': self.laptop.id, 'quantity': '1'}).status_code, 403)
        self.assertEqual(self.stock(), 3)

    def test_failure_while_saving_history_rolls_back_stock(self):
        with mock.patch('inventory.models.StockTransaction.save', side_effect=RuntimeError('crash')):
            for url in [reverse('stock_in'), reverse('stock_out')]:
                with self.assertRaises(RuntimeError):
                    self.client.post(url, {'product': self.laptop.id, 'quantity': '1'})
        self.assertEqual(self.stock(), 3)
        self.assertEqual(StockTransaction.objects.count(), 0)


class AdminStockTests(InventoryTestBase):

    def test_admin_can_stock_in_and_out(self):
        self.client.force_login(self.admin)
        self.client.post(reverse('stock_in'), {'product': self.laptop.id, 'quantity': '5'})
        self.client.post(reverse('stock_out'), {'product': self.laptop.id, 'quantity': '1'})
        self.assertEqual(self.stock(), 7)
        self.assertEqual(StockTransaction.objects.count(), 2)


class NoRoleAccessTests(InventoryTestBase):

    def test_user_without_role_is_denied(self):
        self.client.force_login(make_user('nobody'))
        for url in [reverse('stock_in'), reverse('stock_out'), reverse('transaction_history'), reverse('product_list')]:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 403)
        self.client.post(reverse('stock_in'), {'product': self.laptop.id, 'quantity': '5'})
        self.assertEqual(self.stock(), 3)


class TransactionHistoryTests(InventoryTestBase):

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.mouse = Product.objects.create(product_name='Wireless Mouse', product_code='MS01',
                                           category='A', price='500', quantity=50)
        rows = [(cls.laptop, 'IN', 10), (cls.mouse, 'IN', 20), (cls.laptop, 'OUT', 4), (cls.mouse, 'OUT', 5)]
        for day, (product, kind, qty) in enumerate(rows, start=1):
            record = StockTransaction.objects.create(product=product, transaction_type=kind, quantity=qty)
            StockTransaction.objects.filter(id=record.id).update(
                date=datetime(2026, 12, day, 4, 30, tzinfo=dt_timezone.utc))

    def rows(self, **params):
        response = self.client.get(reverse('transaction_history'), params)
        return [(t.product.product_code, t.transaction_type, t.quantity) for t in response.context['page_obj']]

    def test_staff_and_admin_can_view(self):
        for user in [self.staff, self.admin]:
            self.client.force_login(user)
            self.assertEqual(self.client.get(reverse('transaction_history')).status_code, 200)

    def test_newest_first_and_filters(self):
        self.client.force_login(self.staff)
        self.assertEqual(self.rows(), [('MS01', 'OUT', 5), ('LP001', 'OUT', 4), ('MS01', 'IN', 20), ('LP001', 'IN', 10)])
        self.assertEqual(self.rows(type='IN'), [('MS01', 'IN', 20), ('LP001', 'IN', 10)])
        self.assertEqual(self.rows(type='OUT'), [('MS01', 'OUT', 5), ('LP001', 'OUT', 4)])
        self.assertEqual(self.rows(q='laptop'), [('LP001', 'OUT', 4), ('LP001', 'IN', 10)])
        self.assertEqual(self.rows(q='ms01', type='OUT'), [('MS01', 'OUT', 5)])
        self.assertEqual(self.rows(start_date='2026-12-02', end_date='2026-12-03'), [('LP001', 'OUT', 4), ('MS01', 'IN', 20)])

    def test_pagination(self):
        StockTransaction.objects.bulk_create(
            [StockTransaction(product=self.mouse, transaction_type='IN', quantity=1) for _ in range(21)])
        self.client.force_login(self.staff)
        first = self.client.get(reverse('transaction_history'))
        self.assertEqual(first.context['page_obj'].paginator.num_pages, 2)
        self.assertEqual(len(first.context['page_obj']), 20)
        self.assertContains(first, 'Page 1 of 2')
        second = self.client.get(reverse('transaction_history'), {'page': 2})
        self.assertEqual(len(second.context['page_obj']), 5)


class DjangoAdminSafetyTests(InventoryTestBase):

    def test_transactions_are_read_only_in_django_admin(self):
        superuser = User.objects.create_superuser('root', password='Str0ng-Pass-2026')
        self.client.force_login(superuser)
        record = StockTransaction.objects.create(product=self.laptop, transaction_type='IN', quantity=1)
        self.assertEqual(self.client.get('/admin/inventory/stocktransaction/').status_code, 200)
        self.assertEqual(self.client.get('/admin/inventory/stocktransaction/add/').status_code, 403)
        self.assertEqual(self.client.post(f'/admin/inventory/stocktransaction/{record.id}/delete/', {'post': 'yes'}).status_code, 403)
        self.assertEqual(StockTransaction.objects.count(), 1)

    def test_product_quantity_is_read_only_in_django_admin(self):
        superuser = User.objects.create_superuser('root', password='Str0ng-Pass-2026')
        self.client.force_login(superuser)
        self.client.post(f'/admin/products/product/{self.laptop.id}/change/', {
            'product_name': 'Laptop', 'product_code': 'LP001', 'category': 'Electronics',
            'price': '50000', 'quantity': '999', 'description': ''})
        self.assertEqual(self.stock(), 3)


# ---------------------------------------------------------------------------
# Stock history report / reconciliation
# ---------------------------------------------------------------------------

from io import StringIO                                   # noqa: E402

from django.core.management import call_command           # noqa: E402

from .reconciliation import OPENING_NOTE, apply_opening_balances, build_stock_report   # noqa: E402


class StockHistoryReportTests(TestCase):

    def setUp(self):
        long_ago = datetime(2020, 1, 1, tzinfo=dt_timezone.utc)
        self.old = Product.objects.create(product_name='Old', product_code='OLD1', category='A', price='1', quantity=20)
        Product.objects.filter(id=self.old.id).update(created_at=long_ago)        # made before tracking
        StockTransaction.objects.create(product=self.old, transaction_type='IN', quantity=5)
        StockTransaction.objects.create(product=self.old, transaction_type='OUT', quantity=2)

        self.ok = Product.objects.create(product_name='Fine', product_code='OK1', category='A', price='1', quantity=4)
        StockTransaction.objects.create(product=self.ok, transaction_type='IN', quantity=4)

        self.short = Product.objects.create(product_name='Short', product_code='SH1', category='A', price='1', quantity=1)
        StockTransaction.objects.create(product=self.short, transaction_type='IN', quantity=6)

    def report(self):
        return {r['code']: r for r in build_stock_report()}

    def run_command(self, *args):
        out = StringIO()
        call_command('stock_history_report', *args, stdout=out)
        return out.getvalue()

    def test_report_numbers_and_explanations(self):
        rows = self.report()
        old = rows['OLD1']
        self.assertEqual((old['current'], old['total_in'], old['total_out'], old['calculated'], old['difference']),
                         (20, 5, 2, 3, 17))
        self.assertEqual(old['status'], 'MISSING OPENING BALANCE')
        self.assertEqual(rows['OK1']['status'], 'OK')
        self.assertEqual(rows['SH1']['difference'], -5)
        self.assertEqual(rows['SH1']['status'], 'NEEDS STOCK COUNT')

    def test_report_command_changes_nothing(self):
        before = list(StockTransaction.objects.values_list('id', flat=True))
        output = self.run_command()
        self.assertIn('MISSING OPENING BALANCE', output)
        self.assertIn('Proposed fix (NOT applied)', output)
        self.assertIn('OLD1: +17', output)
        self.assertNotIn('SH1: +', output)                  # negative differences are never auto-fixed
        self.assertEqual(list(StockTransaction.objects.values_list('id', flat=True)), before)
        self.assertEqual(Product.objects.get(id=self.old.id).quantity, 20)

    def test_csv_export(self):
        import tempfile, csv, os
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, 'report.csv')
            self.run_command('--csv', path)
            with open(path, encoding='utf-8-sig') as f:
                rows = list(csv.reader(f))
        self.assertEqual(rows[0][0], 'Code')
        self.assertEqual(len(rows), 4)

    def test_apply_needs_typed_confirmation(self):
        with mock.patch('builtins.input', return_value='no'):
            output = self.run_command('--apply')
        self.assertIn('Nothing was changed', output)
        self.assertFalse(StockTransaction.objects.filter(note=OPENING_NOTE).exists())

    def test_apply_records_opening_balance_without_changing_quantities(self):
        with mock.patch('builtins.input', return_value='YES'):
            self.run_command('--apply')
        opening = StockTransaction.objects.get(note=OPENING_NOTE)
        self.assertEqual((opening.product_id, opening.transaction_type, opening.quantity), (self.old.id, 'IN', 17))
        self.assertEqual(Product.objects.get(id=self.old.id).quantity, 20)       # unchanged
        self.assertEqual(self.report()['OLD1']['difference'], 0)
        self.assertEqual(self.report()['SH1']['difference'], -5)                 # left for a stock count
        # Running it again adds nothing
        self.assertEqual(apply_opening_balances(), [])
        self.assertEqual(StockTransaction.objects.filter(note=OPENING_NOTE).count(), 1)

    def test_apply_only_selected_products(self):
        other = Product.objects.create(product_name='Other', product_code='OT1', category='A', price='1', quantity=3)
        self.run_command('--apply', '--no-input', '--products', 'ot1')
        self.assertEqual(list(StockTransaction.objects.filter(note=OPENING_NOTE).values_list('product_id', flat=True)),
                         [other.id])

from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from accounts.roles import ADMIN, STAFF, assign_role
from inventory.models import StockTransaction
from .models import Product


def make_user(username, role):
    user = User.objects.create_user(username=username, password='Str0ng-Pass-2026')
    assign_role(user, role)
    return user


PRODUCT_DATA = {
    'product_name': 'Laptop', 'product_code': 'LP001', 'category': 'Electronics',
    'price': '50000.00', 'quantity': '5', 'description': '',
}


class ProductTestBase(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.admin = make_user('boss', ADMIN)
        cls.staff = make_user('worker', STAFF)
        cls.mouse = Product.objects.create(product_name='Mouse', product_code='MS01',
                                           category='Accessories', price='500', quantity=10)


class StaffProductAccessTests(ProductTestBase):

    def setUp(self):
        self.client.force_login(self.staff)

    def test_staff_can_view_and_search(self):
        response = self.client.get(reverse('product_list'), {'q': 'mouse'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual([p.product_code for p in response.context['products']], ['MS01'])

    def test_staff_sees_no_add_edit_delete_buttons(self):
        page = self.client.get(reverse('product_list')).content.decode()
        self.assertNotIn('/products/add/', page)
        self.assertNotIn('/products/edit/', page)
        self.assertNotIn('/products/delete/', page)

    def test_staff_cannot_add_edit_or_delete_by_url(self):
        edit = reverse('edit_product', args=[self.mouse.id])
        delete = reverse('delete_product', args=[self.mouse.id])
        for url in [reverse('add_product'), edit, delete]:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 403)
                self.assertEqual(self.client.post(url, PRODUCT_DATA).status_code, 403)
        self.assertTrue(Product.objects.filter(id=self.mouse.id).exists())
        self.assertFalse(Product.objects.filter(product_code='LP001').exists())
        self.mouse.refresh_from_db()
        self.assertEqual(self.mouse.product_name, 'Mouse')

    def test_permission_denied_page_is_friendly(self):
        response = self.client.post(reverse('delete_product', args=[self.mouse.id]))
        self.assertContains(response, "You don't have permission", status_code=403)
        self.assertContains(response, 'Staff', status_code=403)


class AdminAddProductTests(ProductTestBase):

    def setUp(self):
        self.client.force_login(self.admin)

    def test_add_with_opening_stock_records_transaction(self):
        response = self.client.post(reverse('add_product'), PRODUCT_DATA, follow=True)
        self.assertContains(response, 'Product added successfully!')
        laptop = Product.objects.get(product_code='LP001')
        self.assertEqual(laptop.quantity, 5)
        transaction = laptop.stock_transactions.get()
        self.assertEqual((transaction.transaction_type, transaction.quantity), ('IN', 5))
        self.assertIn('Opening stock', transaction.note)

    def test_add_with_zero_stock_creates_no_transaction(self):
        self.client.post(reverse('add_product'), {**PRODUCT_DATA, 'quantity': '0'})
        self.assertEqual(Product.objects.get(product_code='LP001').stock_transactions.count(), 0)

    def test_validation(self):
        self.assertContains(self.client.post(reverse('add_product'), {**PRODUCT_DATA, 'price': '-1'}),
                            'greater than or equal to 0')
        self.assertContains(self.client.post(reverse('add_product'), {**PRODUCT_DATA, 'product_code': 'MS01'}),
                            'already exists')
        self.assertContains(self.client.post(reverse('add_product'), {**PRODUCT_DATA, 'quantity': '-3'}),
                            'greater than or equal to 0')
        self.assertFalse(Product.objects.filter(product_code='LP001').exists())
        self.assertEqual(StockTransaction.objects.count(), 0)


class AdminEditProductTests(ProductTestBase):

    def setUp(self):
        self.client.force_login(self.admin)

    def test_edit_form_has_no_quantity_field(self):
        response = self.client.get(reverse('edit_product', args=[self.mouse.id]))
        self.assertNotIn('quantity', response.context['form'].fields)
        self.assertContains(response, 'Stock cannot be edited here')

    def test_edit_ignores_quantity_and_saves_other_fields(self):
        response = self.client.post(reverse('edit_product', args=[self.mouse.id]), {
            'product_name': 'Wireless Mouse', 'product_code': 'MS01', 'category': 'Accessories',
            'price': '650', 'quantity': '9999', 'description': 'New'}, follow=True)
        self.assertContains(response, 'Product updated successfully!')
        self.mouse.refresh_from_db()
        self.assertEqual(self.mouse.product_name, 'Wireless Mouse')
        self.assertEqual(self.mouse.price, Decimal('650'))
        self.assertEqual(self.mouse.quantity, 10)

    def test_edit_does_not_overwrite_stock_changed_meanwhile(self):
        # The page was opened when stock was 10; a Stock In then made it 15.
        self.client.get(reverse('edit_product', args=[self.mouse.id]))
        Product.objects.filter(id=self.mouse.id).update(quantity=15)
        self.client.post(reverse('edit_product', args=[self.mouse.id]), {
            'product_name': 'Mouse', 'product_code': 'MS01', 'category': 'Accessories', 'price': '500'})
        self.mouse.refresh_from_db()
        self.assertEqual(self.mouse.quantity, 15)


class AdminDeleteProductTests(ProductTestBase):

    def setUp(self):
        self.client.force_login(self.admin)

    def test_delete_product_without_history(self):
        response = self.client.post(reverse('delete_product', args=[self.mouse.id]), follow=True)
        self.assertContains(response, 'Product deleted successfully!')
        self.assertFalse(Product.objects.filter(id=self.mouse.id).exists())

    def test_get_does_not_delete(self):
        self.assertContains(self.client.get(reverse('delete_product', args=[self.mouse.id])), 'Yes, Delete Product')
        self.assertTrue(Product.objects.filter(id=self.mouse.id).exists())

    def test_product_with_history_is_protected(self):
        StockTransaction.objects.create(product=self.mouse, transaction_type='IN', quantity=3)
        page = self.client.get(reverse('delete_product', args=[self.mouse.id]))
        self.assertContains(page, 'cannot be deleted')
        self.assertNotContains(page, 'Yes, Delete Product')
        response = self.client.post(reverse('delete_product', args=[self.mouse.id]), follow=True)
        self.assertContains(response, 'cannot be deleted because it has stock transaction history')
        self.assertTrue(Product.objects.filter(id=self.mouse.id).exists())
        self.assertEqual(StockTransaction.objects.count(), 1)


class DashboardTests(ProductTestBase):

    def test_dashboard_numbers(self):
        Product.objects.create(product_name='Cable', product_code='CB01', category='A', price='100', quantity=2)
        self.client.force_login(self.staff)
        context = self.client.get('/').context
        self.assertEqual(context['total_products'], 2)
        self.assertEqual(context['total_stock'], 12)
        self.assertEqual(context['low_stock'], 1)
        self.assertEqual(context['stock_value'], Decimal('5200'))

    def test_admin_quick_actions(self):
        self.client.force_login(self.admin)
        self.assertContains(self.client.get('/'), 'Manage Users')
        self.client.force_login(self.staff)
        self.assertNotContains(self.client.get('/'), 'Manage Users')

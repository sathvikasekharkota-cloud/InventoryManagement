import os
import re
import unicodedata
import uuid
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from unittest import skipUnless

from django.conf import settings
from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.roles import ADMIN, STAFF, assign_role
from inventory.models import StockTransaction
from products.models import Product
from .models import Sale, SaleItem
from .pdf import render_invoice
from .services import (
    InsufficientStockError, SaleAlreadyCancelledError, SaleError,
    calculate_totals, cancel_sale, create_sale,
)


def make_user(username, role=None):
    user = User.objects.create_user(username=username, password='Str0ng-Pass-2026')
    if role:
        assign_role(user, role)
    return user


def sale_post_data(items, token=None, **extra):
    """Build the POST data the New Sale form sends."""
    data = {
        'submission_token': str(token or uuid.uuid4()),
        'customer_name': 'Ravi Kumar',
        'customer_phone': '9876543210',
        'customer_address': 'MG Road, Bengaluru',
        'discount': '0',
        'note': '',
        'items-TOTAL_FORMS': str(len(items)),
        'items-INITIAL_FORMS': '0',
        'items-MIN_NUM_FORMS': '0',
        'items-MAX_NUM_FORMS': '1000',
    }
    for index, (product, quantity, *delete) in enumerate(items):
        data[f'items-{index}-product'] = str(product.id) if product else ''
        data[f'items-{index}-quantity'] = str(quantity)
        if delete:
            data[f'items-{index}-DELETE'] = 'on'
    data.update(extra)
    return data


class SalesTestBase(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.admin = make_user('boss', ADMIN)
        cls.staff = make_user('worker', STAFF)
        cls.laptop = Product.objects.create(product_name='Laptop', product_code='LP001',
                                            category='Electronics', price='50000.00', quantity=5)
        cls.mouse = Product.objects.create(product_name='Mouse', product_code='MS01',
                                           category='Accessories', price='499.50', quantity=10)

    def stock(self, product):
        return Product.objects.get(id=product.id).quantity

    def make_sale(self, items=None, user=None, **kwargs):
        sale, created = create_sale(
            user=user or self.staff,
            items=items or [(self.laptop.id, 1), (self.mouse.id, 2)],
            customer_name='Ravi Kumar',
            **kwargs
        )
        return sale


# ---------------------------------------------------------------------------
# Calculations
# ---------------------------------------------------------------------------

class CalculationTests(TestCase):

    def test_totals_without_tax(self):
        totals = calculate_totals([Decimal('50000.00'), Decimal('999.00')], Decimal('999.00'), Decimal('0'))
        self.assertEqual(totals['subtotal'], Decimal('50999.00'))
        self.assertEqual(totals['tax_amount'], Decimal('0.00'))
        self.assertEqual(totals['grand_total'], Decimal('50000.00'))

    def test_totals_with_tax_on_discounted_amount(self):
        totals = calculate_totals([Decimal('1000.00')], Decimal('100.00'), Decimal('18'))
        self.assertEqual(totals['tax_amount'], Decimal('162.00'))      # 18% of 900
        self.assertEqual(totals['grand_total'], Decimal('1062.00'))

    def test_tax_rounds_half_up(self):
        totals = calculate_totals([Decimal('10.25')], Decimal('0'), Decimal('18'))
        self.assertEqual(totals['tax_amount'], Decimal('1.85'))         # 1.845 -> 1.85
        self.assertEqual(totals['grand_total'], Decimal('12.10'))

    def test_discount_rules(self):
        with self.assertRaises(SaleError):
            calculate_totals([Decimal('100')], Decimal('100.01'), Decimal('0'))
        with self.assertRaises(SaleError):
            calculate_totals([Decimal('100')], Decimal('-1'), Decimal('0'))
        self.assertEqual(calculate_totals([Decimal('100')], Decimal('100'), Decimal('18'))['grand_total'], Decimal('0.00'))


# ---------------------------------------------------------------------------
# Creating sales (service layer)
# ---------------------------------------------------------------------------

class CreateSaleServiceTests(SalesTestBase):

    def test_create_sale_with_multiple_products(self):
        sale = self.make_sale(discount=Decimal('499'))
        self.assertTrue(re.fullmatch(r'INV-\d{4}-\d{6}', sale.invoice_number), sale.invoice_number)
        self.assertEqual(sale.status, Sale.Status.COMPLETED)
        self.assertEqual(sale.items.count(), 2)
        self.assertEqual(sale.subtotal, Decimal('50999.00'))       # 50000 + 2 x 499.50
        self.assertEqual(sale.discount, Decimal('499.00'))
        self.assertEqual(sale.grand_total, Decimal('50500.00'))
        mouse_line = sale.items.get(product=self.mouse)
        self.assertEqual((mouse_line.unit_price, mouse_line.quantity, mouse_line.line_total),
                         (Decimal('499.50'), 2, Decimal('999.00')))

    def test_stock_reduced_and_out_transactions_created(self):
        sale = self.make_sale()
        self.assertEqual(self.stock(self.laptop), 4)
        self.assertEqual(self.stock(self.mouse), 8)
        records = StockTransaction.objects.filter(transaction_type='OUT').order_by('product_id')
        self.assertEqual([(r.product_id, r.quantity) for r in records],
                         [(self.laptop.id, 1), (self.mouse.id, 2)])
        for record in records:
            self.assertIn(sale.invoice_number, record.note)
            self.assertIn(f'sale #{sale.id}', record.note)

    def test_selling_all_stock_is_allowed(self):
        self.make_sale(items=[(self.laptop.id, 5)])
        self.assertEqual(self.stock(self.laptop), 0)

    def test_insufficient_stock_saves_nothing(self):
        with self.assertRaises(InsufficientStockError) as error:
            self.make_sale(items=[(self.mouse.id, 1), (self.laptop.id, 6)])
        self.assertIn('Available: 5, requested: 6', str(error.exception))
        self.assertEqual(self.stock(self.laptop), 5)
        self.assertEqual(self.stock(self.mouse), 10)
        self.assertEqual(Sale.objects.count(), 0)
        self.assertEqual(SaleItem.objects.count(), 0)
        self.assertEqual(StockTransaction.objects.count(), 0)

    def test_repeated_product_lines_are_combined_for_stock_check(self):
        with self.assertRaises(InsufficientStockError):
            self.make_sale(items=[(self.laptop.id, 3), (self.laptop.id, 3)])
        self.assertEqual(self.stock(self.laptop), 5)

    def test_same_submission_is_saved_only_once(self):
        token = uuid.uuid4()
        first, created_first = create_sale(user=self.staff, items=[(self.laptop.id, 1)], submission_token=token)
        second, created_second = create_sale(user=self.staff, items=[(self.laptop.id, 1)], submission_token=token)
        self.assertTrue(created_first)
        self.assertFalse(created_second)
        self.assertEqual(first.id, second.id)
        self.assertEqual(Sale.objects.count(), 1)
        self.assertEqual(self.stock(self.laptop), 4)                 # reduced once, not twice
        self.assertEqual(StockTransaction.objects.count(), 1)

    def test_invoice_numbers_are_unique(self):
        numbers = {self.make_sale(items=[(self.mouse.id, 1)]).invoice_number for _ in range(5)}
        self.assertEqual(len(numbers), 5)

    def test_price_is_stored_at_time_of_sale(self):
        sale = self.make_sale(items=[(self.mouse.id, 1)])
        Product.objects.filter(id=self.mouse.id).update(price='999.00', product_name='Mouse Pro')
        line = sale.items.get()
        self.assertEqual(line.unit_price, Decimal('499.50'))
        self.assertEqual(line.product_name, 'Mouse')
        self.assertEqual(Sale.objects.get(id=sale.id).grand_total, Decimal('499.50'))

    def test_tax_from_settings(self):
        with override_settings(SALES_TAX_RATE=18):
            sale = self.make_sale(items=[(self.mouse.id, 2)], discount=Decimal('99'))
        self.assertEqual(sale.tax_rate, Decimal('18.00'))
        self.assertEqual(sale.tax_amount, Decimal('162.00'))          # 18% of 900
        self.assertEqual(sale.grand_total, Decimal('1062.00'))

    def test_empty_or_invalid_items_rejected(self):
        with self.assertRaises(SaleError):
            create_sale(user=self.staff, items=[])
        with self.assertRaises(SaleError):
            create_sale(user=self.staff, items=[(999999, 1)])
        with self.assertRaises(SaleError):
            create_sale(user=self.staff, items=[(self.mouse.id, 0)])
        self.assertEqual(Sale.objects.count(), 0)


# ---------------------------------------------------------------------------
# New Sale page
# ---------------------------------------------------------------------------

class SaleCreateViewTests(SalesTestBase):

    def setUp(self):
        self.client.force_login(self.staff)

    def test_form_page_shows_price_and_stock(self):
        response = self.client.get(reverse('sale_create'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'data-price="499.50"')
        self.assertContains(response, 'data-stock="10"')
        self.assertContains(response, 'name="submission_token"')
        self.assertContains(response, 'csrfmiddlewaretoken')

    def test_staff_creates_sale_with_multiple_products(self):
        response = self.client.post(reverse('sale_create'),
                                    sale_post_data([(self.laptop, 2), (self.mouse, 3)], discount='500'),
                                    follow=True)
        sale = Sale.objects.get()
        self.assertRedirects(response, reverse('sale_detail', args=[sale.id]))
        self.assertContains(response, f'Sale {sale.invoice_number} completed successfully!')
        self.assertEqual(sale.created_by, self.staff)
        self.assertEqual(sale.grand_total, Decimal('100998.50'))      # 100000 + 1498.50 - 500
        self.assertEqual(self.stock(self.laptop), 3)
        self.assertEqual(self.stock(self.mouse), 7)

    def test_removed_and_blank_rows_are_ignored(self):
        data = sale_post_data([(self.laptop, 1), (self.mouse, 4, 'delete'), (None, '')])
        self.client.post(reverse('sale_create'), data)
        sale = Sale.objects.get()
        self.assertEqual([i.product_id for i in sale.items.all()], [self.laptop.id])
        self.assertEqual(self.stock(self.mouse), 10)

    def test_insufficient_stock_message_and_nothing_saved(self):
        response = self.client.post(reverse('sale_create'), sale_post_data([(self.mouse, 11)]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Not enough stock for Mouse (MS01). Available: 10, requested: 11.')
        self.assertEqual(Sale.objects.count(), 0)
        self.assertEqual(self.stock(self.mouse), 10)

    def test_validation_errors(self):
        url = reverse('sale_create')
        self.assertContains(self.client.post(url, sale_post_data([(None, '')])), 'Add at least one product')
        self.assertContains(self.client.post(url, sale_post_data([(self.mouse, 0)])), 'greater than or equal to 1')
        self.assertContains(self.client.post(url, sale_post_data([(self.mouse, 'abc')])), 'Enter a whole number')
        self.assertContains(self.client.post(url, sale_post_data([(self.mouse, 1), (self.mouse, 1)])),
                            'added more than once')
        self.assertContains(self.client.post(url, sale_post_data([(self.mouse, 1)], discount='-5')),
                            'greater than or equal to 0')
        self.assertContains(self.client.post(url, sale_post_data([(self.mouse, 1)], discount='600')),
                            'cannot be more than the subtotal')
        self.assertEqual(Sale.objects.count(), 0)
        self.assertEqual(self.stock(self.mouse), 10)

    def test_double_submit_creates_one_sale_and_reduces_stock_once(self):
        data = sale_post_data([(self.laptop, 1)])
        first = self.client.post(reverse('sale_create'), data)
        second = self.client.post(reverse('sale_create'), data, follow=True)
        sale = Sale.objects.get()
        self.assertRedirects(first, reverse('sale_detail', args=[sale.id]))
        self.assertContains(second, f'already saved as {sale.invoice_number}')
        self.assertEqual(self.stock(self.laptop), 4)
        self.assertEqual(StockTransaction.objects.filter(transaction_type='OUT').count(), 1)

    def test_csrf_required(self):
        client = self.client_class(enforce_csrf_checks=True)
        client.force_login(self.staff)
        self.assertEqual(client.post(reverse('sale_create'), sale_post_data([(self.mouse, 1)])).status_code, 403)
        self.assertEqual(Sale.objects.count(), 0)


# ---------------------------------------------------------------------------
# Cancelling
# ---------------------------------------------------------------------------

class CancelSaleTests(SalesTestBase):

    def test_admin_cancels_sale_and_stock_is_restored(self):
        sale = self.make_sale()
        self.client.force_login(self.admin)
        response = self.client.post(reverse('sale_cancel', args=[sale.id]), {'reason': 'Returned'}, follow=True)
        self.assertContains(response, 'was cancelled. All items were returned to stock.')
        sale.refresh_from_db()
        self.assertEqual(sale.status, Sale.Status.CANCELLED)
        self.assertEqual(sale.cancelled_by, self.admin)
        self.assertEqual(sale.cancel_reason, 'Returned')
        self.assertIsNotNone(sale.cancelled_at)
        self.assertEqual(self.stock(self.laptop), 5)
        self.assertEqual(self.stock(self.mouse), 10)
        returns = StockTransaction.objects.filter(transaction_type='IN').order_by('product_id')
        self.assertEqual([(r.product_id, r.quantity) for r in returns], [(self.laptop.id, 1), (self.mouse.id, 2)])
        self.assertTrue(all(sale.invoice_number in r.note for r in returns))

    def test_sale_and_items_are_kept_after_cancel(self):
        sale = self.make_sale()
        cancel_sale(sale_id=sale.id, user=self.admin)
        self.assertEqual(Sale.objects.count(), 1)
        self.assertEqual(SaleItem.objects.filter(sale=sale).count(), 2)
        self.assertEqual(StockTransaction.objects.filter(transaction_type='OUT').count(), 2)
        self.client.force_login(self.staff)
        invoice = self.client.get(reverse('sale_invoice', args=[sale.id]))
        self.assertContains(invoice, sale.invoice_number)
        self.assertContains(invoice, 'CANCELLED')

    def test_cannot_cancel_twice(self):
        sale = self.make_sale()
        cancel_sale(sale_id=sale.id, user=self.admin)
        with self.assertRaises(SaleAlreadyCancelledError):
            cancel_sale(sale_id=sale.id, user=self.admin)
        self.client.force_login(self.admin)
        response = self.client.post(reverse('sale_cancel', args=[sale.id]), follow=True)
        self.assertContains(response, 'has already been cancelled')
        self.assertEqual(self.stock(self.laptop), 5)                   # restored once only
        self.assertEqual(StockTransaction.objects.filter(transaction_type='IN').count(), 2)

    def test_get_does_not_cancel(self):
        sale = self.make_sale()
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(reverse('sale_cancel', args=[sale.id])), 'Yes, Cancel Sale')
        sale.refresh_from_db()
        self.assertEqual(sale.status, Sale.Status.COMPLETED)

    def test_staff_cannot_cancel(self):
        sale = self.make_sale()
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(reverse('sale_cancel', args=[sale.id])).status_code, 403)
        self.assertEqual(self.client.post(reverse('sale_cancel', args=[sale.id])).status_code, 403)
        self.assertNotContains(self.client.get(reverse('sale_detail', args=[sale.id])), 'Cancel Sale')
        sale.refresh_from_db()
        self.assertEqual(sale.status, Sale.Status.COMPLETED)
        self.assertEqual(self.stock(self.laptop), 4)


# ---------------------------------------------------------------------------
# Permissions
# ---------------------------------------------------------------------------

class PermissionTests(SalesTestBase):

    def urls(self, sale):
        return [reverse('sales_dashboard'), reverse('sale_create'), reverse('sale_history'),
                reverse('sale_detail', args=[sale.id]), reverse('sale_invoice', args=[sale.id]),
                reverse('sale_invoice_pdf', args=[sale.id])]

    def test_anonymous_redirected_to_login(self):
        sale = self.make_sale()
        for url in self.urls(sale) + [reverse('sale_cancel', args=[sale.id])]:
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 302)
                self.assertTrue(response['Location'].startswith('/accounts/login/?next='))
        self.client.post(reverse('sale_create'), sale_post_data([(self.mouse, 1)]))
        self.client.post(reverse('sale_cancel', args=[sale.id]))
        self.assertEqual(Sale.objects.count(), 1)
        self.assertEqual(Sale.objects.get().status, Sale.Status.COMPLETED)

    def test_staff_can_use_all_sales_pages_except_cancel(self):
        sale = self.make_sale()
        self.client.force_login(self.staff)
        for url in self.urls(sale):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)

    def test_admin_can_use_all_sales_pages(self):
        sale = self.make_sale()
        self.client.force_login(self.admin)
        for url in self.urls(sale) + [reverse('sale_cancel', args=[sale.id])]:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)

    def test_user_without_role_is_denied(self):
        sale = self.make_sale()
        self.client.force_login(make_user('nobody'))
        for url in self.urls(sale):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 403)
        self.client.post(reverse('sale_create'), sale_post_data([(self.mouse, 1)]))
        self.assertEqual(Sale.objects.count(), 1)

    def test_sidebar_links(self):
        self.client.force_login(self.staff)
        page = self.client.get('/').content.decode()
        self.assertIn('href="/sales/"', page)
        self.assertIn('href="/sales/new/"', page)

    def test_sales_are_read_only_in_django_admin(self):
        sale = self.make_sale()
        self.client.force_login(User.objects.create_superuser('root', password='Str0ng-Pass-2026'))
        self.assertEqual(self.client.get('/admin/sales/sale/').status_code, 200)
        self.assertEqual(self.client.get('/admin/sales/sale/add/').status_code, 403)
        self.assertEqual(self.client.post(f'/admin/sales/sale/{sale.id}/delete/', {'post': 'yes'}).status_code, 403)
        self.assertEqual(Sale.objects.count(), 1)


# ---------------------------------------------------------------------------
# History, details, dashboard, invoice
# ---------------------------------------------------------------------------

class SalesPagesTests(SalesTestBase):

    def setUp(self):
        self.client.force_login(self.staff)

    def test_history_search_filters_and_pagination(self):
        first = self.make_sale(items=[(self.mouse.id, 1)])
        Sale.objects.filter(id=first.id).update(customer_name='Asha Traders',
                                                created_at=timezone.now() - timedelta(days=10))
        second = self.make_sale(items=[(self.mouse.id, 1)])
        cancel_sale(sale_id=second.id, user=self.admin)

        def invoices(**params):
            response = self.client.get(reverse('sale_history'), params)
            return [s.invoice_number for s in response.context['page_obj']]

        self.assertEqual(invoices(), [second.invoice_number, first.invoice_number])
        self.assertEqual(invoices(q='asha'), [first.invoice_number])
        self.assertEqual(invoices(q=second.invoice_number), [second.invoice_number])
        self.assertEqual(invoices(status='CANCELLED'), [second.invoice_number])
        self.assertEqual(invoices(status='COMPLETED'), [first.invoice_number])
        today = timezone.localdate().isoformat()
        self.assertEqual(invoices(start_date=today, end_date=today), [second.invoice_number])

        # 2 sales so far + 20 more = 22 sales -> 2 pages of 20
        Product.objects.filter(id=self.mouse.id).update(quantity=100)
        for _ in range(20):
            self.make_sale(items=[(self.mouse.id, 1)])
        response = self.client.get(reverse('sale_history'))
        self.assertEqual(response.context['page_obj'].paginator.num_pages, 2)
        self.assertContains(response, 'Page 1 of 2')

    def test_detail_page(self):
        sale = self.make_sale(discount=Decimal('10'))
        response = self.client.get(reverse('sale_detail', args=[sale.id]))
        for text in [sale.invoice_number, 'Ravi Kumar', 'Laptop', 'LP001', '₹499.50', '₹50989.00']:
            self.assertContains(response, text)

    def test_dashboard_numbers_count_completed_sales_only(self):
        kept = self.make_sale(items=[(self.mouse.id, 2)])                       # 999.00
        cancelled = self.make_sale(items=[(self.laptop.id, 1)])                 # 50000 -> cancelled
        cancel_sale(sale_id=cancelled.id, user=self.admin)
        context = self.client.get(reverse('sales_dashboard')).context
        self.assertEqual(context['total'], {'amount': Decimal('999.00'), 'count': 1})
        self.assertEqual(context['today']['count'], 1)
        self.assertEqual(context['month']['amount'], Decimal('999.00'))
        self.assertEqual(list(context['best_sellers'])[0]['product__product_code'], 'MS01')
        self.assertEqual(len(context['recent_sales']), 2)
        self.assertEqual(kept.status, Sale.Status.COMPLETED)

    def test_invoice_page(self):
        sale = self.make_sale(discount=Decimal('99'))
        response = self.client.get(reverse('sale_invoice', args=[sale.id]))
        for text in ['INVOICE', sale.invoice_number, 'Ravi Kumar', 'Laptop', 'Mouse',
                     '₹50999.00', '₹99.00', '₹50900.00', 'Print Invoice', 'window.print()', 'Download PDF']:
            self.assertContains(response, text)

    def test_invoice_pdf_download(self):
        sale = self.make_sale()
        response = self.client.get(reverse('sale_invoice_pdf', args=[sale.id]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'application/pdf')
        self.assertIn(f'{sale.invoice_number}.pdf', response['Content-Disposition'])
        content = response.content
        self.assertTrue(content.startswith(b'%PDF-'))
        self.assertTrue(content.rstrip().endswith(b'%%EOF'))
        self.assertIn(f'Invoice {sale.invoice_number}'.encode(), content)     # PDF title

    def test_long_invoice_pdf_uses_several_pages(self):
        products = [Product.objects.create(product_name=f'Item {n}', product_code=f'IT{n:03d}',
                                           category='X', price='10', quantity=5) for n in range(40)]
        sale = self.make_sale(items=[(p.id, 1) for p in products])
        pdf = render_invoice(sale, settings.BUSINESS_DETAILS)
        self.assertEqual(pdf.page_count, 2)
        self.assertIn(b'/Count 2', pdf.build())


NIRMALA = Path(os.environ.get('WINDIR', 'C:/Windows')) / 'Fonts' / 'Nirmala.ttc'


@skipUnless(NIRMALA.exists(), 'Nirmala UI font not installed on this computer')
class UnicodeInvoicePDFTests(SalesTestBase):

    def test_rupee_sign_and_indian_languages(self):
        hindi = Product.objects.create(product_name='बासमती चावल', product_code='HI01',
                                       category='Food', price='1250.00', quantity=10)
        tamil = Product.objects.create(product_name='தமிழ் காபி', product_code='TA01',
                                       category='Food', price='320.50', quantity=10)
        sale = self.make_sale(items=[(hindi.id, 2), (tamil.id, 1)])
        Sale.objects.filter(id=sale.id).update(customer_name='राहुल शर्मा')
        sale.refresh_from_db()

        pdf = render_invoice(sale, settings.BUSINESS_DETAILS)
        self.assertTrue(pdf.unicode)
        for text in ['राहुल शर्मा', 'बासमती चावल', 'தமிழ் காபி', '₹1,250.00', '₹2,500.00', '₹2,820.50']:
            self.assertIn(text, pdf.texts)
        self.assertFalse(any('Rs.' in t for t in pdf.texts))
        content = pdf.build()
        self.assertIn(b'NirmalaUI', content)            # the Unicode font is embedded
        self.assertNotIn(b'Rs.', content)

    def test_long_hindi_name_is_shortened_without_broken_vowel_sign(self):
        pdf = render_invoice(self.make_sale(), settings.BUSINESS_DETAILS)
        short = pdf.fit('प्रीमियम बासमती चावल ' * 6, 9, 120)
        self.assertTrue(short.endswith('...'))
        self.assertFalse(unicodedata.category(short[:-3].rstrip()[-1]).startswith('M'))


class FallbackFontPDFTests(SalesTestBase):

    @override_settings(INVOICE_PDF_FONTS={'regular': {'path': ''}})
    def test_pdf_still_works_without_unicode_font(self):
        sale = self.make_sale()
        pdf = render_invoice(sale, settings.BUSINESS_DETAILS)
        self.assertFalse(pdf.unicode)
        content = pdf.build()
        self.assertTrue(content.startswith(b'%PDF-'))
        self.assertIn(b'Helvetica', content)


# ---------------------------------------------------------------------------
# Existing inventory features still work
# ---------------------------------------------------------------------------

class ExistingFeaturesTests(SalesTestBase):

    def test_stock_in_out_history_and_product_protection_still_work(self):
        self.client.force_login(self.staff)
        self.client.post(reverse('stock_in'), {'product': self.mouse.id, 'quantity': '5'})
        self.client.post(reverse('stock_out'), {'product': self.mouse.id, 'quantity': '2'})
        self.assertEqual(self.stock(self.mouse), 13)
        self.make_sale(items=[(self.mouse.id, 3)])
        self.assertEqual(self.stock(self.mouse), 10)
        history = self.client.get(reverse('transaction_history'))
        self.assertEqual(history.context['page_obj'].paginator.count, 3)

        # A product that was sold cannot be deleted (its sales and history are kept)
        self.client.force_login(self.admin)
        response = self.client.post(reverse('delete_product', args=[self.mouse.id]), follow=True)
        self.assertContains(response, 'cannot be deleted')
        self.assertTrue(Product.objects.filter(id=self.mouse.id).exists())


# ---------------------------------------------------------------------------
# Demo data command
# ---------------------------------------------------------------------------

from io import StringIO                                   # noqa: E402
from unittest import mock                                 # noqa: E402

from django.core.management import call_command           # noqa: E402
from django.core.management.base import CommandError      # noqa: E402
from django.db import connection                          # noqa: E402
from django.db.models import Count, Q, Sum                # noqa: E402

from .management.commands.seed_demo_data import check_database_is_safe   # noqa: E402


class SeedDemoDataTests(TestCase):

    def seed(self):
        out = StringIO()
        call_command('seed_demo_data', stdout=out)
        return out.getvalue()

    def test_creates_consistent_demo_data_and_is_idempotent(self):
        real = Product.objects.create(product_name='Real', product_code='REAL1', category='A', price='5', quantity=7)
        first = self.seed()
        self.assertIn('Products:   20 created, 0 skipped', first)
        self.assertIn('Sales:      25 created (4 of them cancelled), 0 skipped', first)

        demo_sales = Sale.objects.filter(note__startswith='Demo data')
        self.assertEqual(demo_sales.count(), 25)
        self.assertEqual(demo_sales.filter(status=Sale.Status.CANCELLED).count(), 4)
        self.assertEqual(Product.objects.filter(product_code__startswith='DEMO-').count(), 20)

        # Running again adds nothing
        second = self.seed()
        self.assertIn('Products:   0 created, 20 skipped', second)
        self.assertIn('Sales:      0 created (0 of them cancelled), 25 skipped', second)
        self.assertIn('Deliveries: 0 created, 3 skipped', second)
        self.assertEqual(Sale.objects.count(), 25)

        # Real data untouched
        real.refresh_from_db()
        self.assertEqual(real.quantity, 7)
        self.assertFalse(real.stock_transactions.exists())

        # Invoice numbers unique
        invoices = list(Sale.objects.values_list('invoice_number', flat=True))
        self.assertEqual(len(invoices), len(set(invoices)))

        # Stock = In - Out for every demo product, and never negative
        for p in Product.objects.filter(product_code__startswith='DEMO-').annotate(
                i=Sum('stock_transactions__quantity', filter=Q(stock_transactions__transaction_type='IN')),
                o=Sum('stock_transactions__quantity', filter=Q(stock_transactions__transaction_type='OUT'))):
            self.assertEqual(p.quantity, p.i - (p.o or 0), p.product_code)
            self.assertGreaterEqual(p.quantity, 0)

        for sale in demo_sales:
            lines = list(sale.items.all())
            self.assertEqual(sale.subtotal, sum(l.line_total for l in lines))
            self.assertEqual(sale.grand_total, sale.subtotal - sale.discount + sale.tax_amount)
            outs = StockTransaction.objects.filter(transaction_type='OUT', note__contains=f'(sale #{sale.id})')
            ins = StockTransaction.objects.filter(transaction_type='IN', note__contains=f'(sale #{sale.id})')
            self.assertEqual(sorted(outs.values_list('product_id', 'quantity')),
                             sorted((l.product_id, l.quantity) for l in lines))
            if sale.is_cancelled:
                self.assertEqual(sorted(ins.values_list('product_id', 'quantity')),
                                 sorted(outs.values_list('product_id', 'quantity')))
                self.assertGreater(sale.cancelled_at, sale.created_at)
            else:
                self.assertFalse(ins.exists())
            for record in outs:
                self.assertEqual(record.date, sale.created_at)

        # Dates spread over recent weeks, demo users cannot log in
        dates = [s.created_at for s in demo_sales]
        self.assertGreater(max(dates) - min(dates), timedelta(days=35))
        self.assertLessEqual(max(dates), timezone.now())
        for username in ['demo_cashier', 'demo_manager']:
            self.assertFalse(User.objects.get(username=username).has_usable_password())

    def test_refuses_the_original_database(self):
        original = str(Path(settings.BASE_DIR) / 'db.sqlite3')
        with mock.patch.dict(connection.settings_dict, {'NAME': original}):
            with mock.patch.dict(os.environ, {'DJANGO_DB_PATH': 'db.sqlite3'}):
                with self.assertRaisesMessage(CommandError, 'ORIGINAL database'):
                    check_database_is_safe()
            with mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop('DJANGO_DB_PATH', None)
                with self.assertRaisesMessage(CommandError, 'DJANGO_DB_PATH is not set'):
                    check_database_is_safe()

    def test_refuses_backups_and_missing_files(self):
        with mock.patch.dict(os.environ, {'DJANGO_DB_PATH': 'x'}):
            backup = str(Path(settings.BASE_DIR) / 'backups' / 'db_before_phase5_2026-12-06.sqlite3')
            with mock.patch.dict(connection.settings_dict, {'NAME': backup}):
                with self.assertRaisesMessage(CommandError, 'backup file'):
                    check_database_is_safe()
            missing = str(Path(settings.BASE_DIR) / 'no_such_database.sqlite3')
            with mock.patch.dict(connection.settings_dict, {'NAME': missing}):
                with self.assertRaisesMessage(CommandError, 'does not exist'):
                    check_database_is_safe()


class SeedDemoDataOriginalDatabaseTests(TestCase):

    def test_original_database_allowed_only_with_the_option(self):
        original = str(Path(settings.BASE_DIR) / 'db.sqlite3')
        with mock.patch.dict(connection.settings_dict, {'NAME': original}):
            self.assertIn('THE ORIGINAL DATABASE', check_database_is_safe(allow_original=True))
            with mock.patch.dict(os.environ, {'DJANGO_DB_PATH': 'db.sqlite3'}):
                with self.assertRaisesMessage(CommandError, 'ORIGINAL database'):
                    check_database_is_safe(allow_original=False)

    def test_option_never_allows_a_backup_file(self):
        backup = str(Path(settings.BASE_DIR) / 'backups' / 'db_before_phase5_2026-12-06.sqlite3')
        with mock.patch.dict(connection.settings_dict, {'NAME': backup}), \
                mock.patch.dict(os.environ, {'DJANGO_DB_PATH': 'x'}):
            with self.assertRaisesMessage(CommandError, 'backup file'):
                check_database_is_safe(allow_original=True)

    def test_typed_confirmation_is_required(self):
        target = 'sales.management.commands.seed_demo_data'
        with mock.patch(f'{target}.is_original_database', return_value=True), \
                mock.patch(f'{target}.check_database_is_safe', return_value='db.sqlite3 (THE ORIGINAL DATABASE)'):
            for answer in ['', 'yes', 'import demo data']:
                with mock.patch('builtins.input', return_value=answer):
                    with self.assertRaisesMessage(CommandError, 'Nothing was changed'):
                        call_command('seed_demo_data', '--allow-original-database', stdout=StringIO())
            self.assertEqual(Product.objects.count(), 0)
            self.assertEqual(Sale.objects.count(), 0)
            with mock.patch('builtins.input', return_value='IMPORT DEMO DATA'):
                call_command('seed_demo_data', '--allow-original-database', stdout=StringIO())
            self.assertEqual(Product.objects.filter(product_code__startswith='DEMO-').count(), 20)

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models

from products.models import Product


class Sale(models.Model):

    class Status(models.TextChoices):
        COMPLETED = 'COMPLETED', 'Completed'
        CANCELLED = 'CANCELLED', 'Cancelled'

    # Filled in automatically right after the sale is saved, e.g. INV-2026-000001.
    # It is built from the sale's unique id, so two sales can never share it.
    invoice_number = models.CharField(
        max_length=30,
        unique=True,
        null=True,
        blank=True,
        editable=False
    )

    # A random code sent with the "Confirm Sale" form. If the same form is
    # submitted twice (double click, refresh), the second one is ignored,
    # so stock is never reduced twice for the same sale.
    submission_token = models.UUIDField(
        unique=True,
        null=True,
        blank=True,
        editable=False
    )

    # Customer details
    customer_name = models.CharField(max_length=100, default='Walk-in Customer')
    customer_phone = models.CharField(max_length=20, blank=True)
    customer_address = models.TextField(blank=True)

    status = models.CharField(
        max_length=10,
        choices=Status.choices,
        default=Status.COMPLETED
    )

    # Money: always DecimalField (never float), 2 decimal places
    subtotal = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    discount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=0,
        validators=[MinValueValidator(0)]
    )
    tax_rate = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    tax_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    grand_total = models.DecimalField(max_digits=12, decimal_places=2, default=0)

    note = models.TextField(blank=True)

    # Who made the sale and when (PROTECT: a user with sales can't be deleted,
    # so the record of who sold what is never lost)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='sales'
    )
    created_at = models.DateTimeField(auto_now_add=True)

    # Cancellation details (empty while the sale is completed)
    cancelled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='cancelled_sales'
    )
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancel_reason = models.TextField(blank=True)

    class Meta:
        ordering = ['-created_at', '-id']
        permissions = [
            ('cancel_sale', 'Can cancel a sale'),
        ]

    def __str__(self):
        return f'{self.invoice_number} - {self.customer_name}'

    @property
    def is_cancelled(self):
        return self.status == self.Status.CANCELLED

    @property
    def taxable_amount(self):
        return self.subtotal - self.discount


class SaleItem(models.Model):

    sale = models.ForeignKey(
        Sale,
        on_delete=models.CASCADE,
        related_name='items'
    )

    # PROTECT: a product that was sold can't be deleted
    product = models.ForeignKey(
        Product,
        on_delete=models.PROTECT,
        related_name='sale_items'
    )

    # Copies of the product details AT THE TIME OF SALE.
    # If the product is renamed or its price changes later,
    # old invoices still show what the customer actually paid.
    product_name = models.CharField(max_length=100)
    product_code = models.CharField(max_length=20)
    unit_price = models.DecimalField(max_digits=10, decimal_places=2)

    quantity = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    line_total = models.DecimalField(max_digits=12, decimal_places=2)

    class Meta:
        ordering = ['id']

    def __str__(self):
        return f'{self.product_name} x {self.quantity}'

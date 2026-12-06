"""
The business rules for sales: creating and cancelling.

Views call these functions; all stock changes for sales happen here,
inside database transactions, so a sale is saved completely or not at all.
"""

from decimal import Decimal, ROUND_HALF_UP

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import F
from django.utils import timezone

from inventory.models import StockTransaction
from products.models import Product
from .models import Sale, SaleItem


TWO_PLACES = Decimal('0.01')


class SaleError(Exception):
    """A problem the user can fix (shown as a message on the page)."""


class InsufficientStockError(SaleError):

    def __init__(self, product, available, requested):
        self.product = product
        self.available = available
        self.requested = requested
        super().__init__(
            f'Not enough stock for {product.product_name} ({product.product_code}). '
            f'Available: {available}, requested: {requested}.'
        )


class SaleAlreadyCancelledError(SaleError):
    pass


def money(value):
    """Round to 2 decimal places the way people expect (0.005 -> 0.01)."""
    return Decimal(value).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


def get_tax_rate():
    """Tax rate in percent from settings.py (SALES_TAX_RATE). 0 means no tax."""
    return money(getattr(settings, 'SALES_TAX_RATE', 0))


def calculate_totals(line_totals, discount, tax_rate):
    """
    subtotal    = sum of all lines
    taxable     = subtotal - discount
    tax         = taxable x tax_rate %
    grand_total = taxable + tax
    """
    subtotal = money(sum(line_totals, Decimal('0')))
    discount = money(discount)

    if discount < 0:
        raise SaleError('Discount cannot be negative.')

    if discount > subtotal:
        raise SaleError(f'Discount (₹{discount}) cannot be more than the subtotal (₹{subtotal}).')

    taxable = subtotal - discount
    tax_amount = money(taxable * tax_rate / Decimal('100'))
    grand_total = money(taxable + tax_amount)

    return {
        'subtotal': subtotal,
        'discount': discount,
        'tax_rate': tax_rate,
        'tax_amount': tax_amount,
        'grand_total': grand_total,
    }


def create_sale(*, user, items, customer_name='', customer_phone='', customer_address='',
                discount=Decimal('0'), note='', submission_token=None):
    """
    Create a sale and reduce stock.

    items: list of (product_id, quantity)

    Returns (sale, created). If the same submission_token was already used,
    the existing sale is returned with created=False and NOTHING changes.
    """

    # Same form submitted again? Return the sale that was already made.
    if submission_token:
        existing = Sale.objects.filter(submission_token=submission_token).first()
        if existing:
            return existing, False

    if not items:
        raise SaleError('Add at least one product to the sale.')

    # Combine repeated products and sort by id. Sorting means every sale
    # locks products in the same order, which avoids database deadlocks.
    quantities = {}
    for product_id, quantity in items:
        if quantity < 1:
            raise SaleError('Quantity must be at least 1.')
        quantities[product_id] = quantities.get(product_id, 0) + quantity

    try:
        with transaction.atomic():

            # Lock the products being sold until this sale is finished,
            # and read their CURRENT price and stock from the database.
            products = {
                product.id: product
                for product in Product.objects.select_for_update().filter(id__in=quantities).order_by('id')
            }

            if len(products) != len(quantities):
                raise SaleError('One of the selected products no longer exists.')

            # Check stock for every product before changing anything
            for product_id in sorted(quantities):
                product = products[product_id]
                if quantities[product_id] > product.quantity:
                    raise InsufficientStockError(product, product.quantity, quantities[product_id])

            line_totals = [
                products[pid].price * qty for pid, qty in quantities.items()
            ]
            totals = calculate_totals(line_totals, discount, get_tax_rate())

            # 1. Save the sale (the unique submission_token stops duplicates)
            sale = Sale.objects.create(
                submission_token=submission_token,
                customer_name=customer_name.strip() or 'Walk-in Customer',
                customer_phone=customer_phone.strip(),
                customer_address=customer_address.strip(),
                note=note.strip(),
                created_by=user,
                **totals,
            )

            # 2. Give it an invoice number built from its unique id
            year = timezone.localtime(sale.created_at).year
            sale.invoice_number = f'INV-{year}-{sale.id:06d}'
            sale.save(update_fields=['invoice_number'])

            for product_id in sorted(quantities):
                product = products[product_id]
                quantity = quantities[product_id]

                # 3. Reduce stock ONLY if there is still enough (checked by the
                #    database itself, so stock can never go below zero)
                updated = Product.objects.filter(
                    id=product_id,
                    quantity__gte=quantity
                ).update(quantity=F('quantity') - quantity)

                if not updated:
                    # Raising here undoes EVERYTHING in this sale
                    product.refresh_from_db()
                    raise InsufficientStockError(product, product.quantity, quantity)

                # 4. Save the sale line with the price AT THE TIME OF SALE
                SaleItem.objects.create(
                    sale=sale,
                    product=product,
                    product_name=product.product_name,
                    product_code=product.product_code,
                    unit_price=product.price,
                    quantity=quantity,
                    line_total=money(product.price * quantity),
                )

                # 5. Record the stock movement in the history
                StockTransaction.objects.create(
                    product=product,
                    transaction_type=StockTransaction.TransactionType.STOCK_OUT,
                    quantity=quantity,
                    note=f'Sale {sale.invoice_number} (sale #{sale.id}) - {sale.customer_name}',
                )

    except IntegrityError:
        # Two copies of the same form arrived at the same moment:
        # the other one won, so return that sale instead.
        if submission_token:
            existing = Sale.objects.filter(submission_token=submission_token).first()
            if existing:
                return existing, False
        raise

    return sale, True


def cancel_sale(*, sale_id, user, reason=''):
    """
    Cancel a completed sale: return its items to stock and record
    Stock In transactions. The sale and invoice are kept (status = Cancelled).
    """

    with transaction.atomic():

        # Only ONE request can change the status from Completed to Cancelled.
        # A second attempt (double click, two admins) updates 0 rows.
        updated = Sale.objects.filter(
            id=sale_id,
            status=Sale.Status.COMPLETED
        ).update(
            status=Sale.Status.CANCELLED,
            cancelled_by=user,
            cancelled_at=timezone.now(),
            cancel_reason=reason.strip(),
        )

        if not updated:
            raise SaleAlreadyCancelledError('This sale has already been cancelled.')

        sale = Sale.objects.get(id=sale_id)

        for item in sale.items.order_by('product_id'):

            Product.objects.filter(id=item.product_id).update(
                quantity=F('quantity') + item.quantity
            )

            StockTransaction.objects.create(
                product_id=item.product_id,
                transaction_type=StockTransaction.TransactionType.STOCK_IN,
                quantity=item.quantity,
                note=f'Cancelled sale {sale.invoice_number} (sale #{sale.id}) - stock returned',
            )

    return sale

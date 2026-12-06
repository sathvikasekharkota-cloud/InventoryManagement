from django.db import models
from django.core.validators import MinValueValidator

from products.models import Product


class StockTransaction(models.Model):

    # The two kinds of stock movement
    class TransactionType(models.TextChoices):
        STOCK_IN = 'IN', 'Stock In'
        STOCK_OUT = 'OUT', 'Stock Out'

    # Which product this transaction is for
    # related_name lets us write: product.stock_transactions.all()
    # PROTECT: a product that has stock history cannot be deleted,
    # so the history is never lost.
    product = models.ForeignKey(
        Product,
        on_delete=models.PROTECT,
        related_name='stock_transactions'
    )

    # IN = stock added, OUT = stock removed
    transaction_type = models.CharField(
        max_length=3,
        choices=TransactionType.choices
    )

    # How many items moved (must be at least 1)
    quantity = models.PositiveIntegerField(
        validators=[MinValueValidator(1)]
    )

    # Date and time of the transaction (filled in automatically)
    date = models.DateTimeField(auto_now_add=True)

    # Optional note, e.g. "Received from supplier"
    note = models.TextField(
        blank=True,
        null=True
    )

    class Meta:
        # Newest transactions first
        ordering = ['-date']

    # Example: "Stock In - Laptop (10)"
    def __str__(self):
        return (
            f'{self.get_transaction_type_display()} - '
            f'{self.product.product_name} ({self.quantity})'
        )

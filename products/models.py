
from django.db import models
from django.core.validators import MinValueValidator


class Product(models.Model):

    # Product name
    product_name = models.CharField(max_length=100)

    # Unique product code
    product_code = models.CharField(
        max_length=20,
        unique=True
    )

    # Product category
    category = models.CharField(max_length=50)

    # Product price (cannot be negative)
    price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(0)]
    )

    # Available product quantity
    quantity = models.PositiveIntegerField(default=0)

    # Product description
    description = models.TextField(
        blank=True,
        null=True
    )

    # Product creation date and time
    created_at = models.DateTimeField(auto_now_add=True)

    # Display product name in Django Admin
    def __str__(self):
        return self.product_name

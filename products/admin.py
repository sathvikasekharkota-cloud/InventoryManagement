from django.contrib import admin
from .models import Product


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):

    list_display = (
        'product_name',
        'product_code',
        'category',
        'price',
        'quantity',
        'created_at'
    )

    search_fields = (
        'product_name',
        'product_code',
        'category'
    )

    list_filter = ('category',)

    # Stock may only change through Stock In / Stock Out on the website,
    # so every change is recorded in the transaction history.
    readonly_fields = ('quantity',)

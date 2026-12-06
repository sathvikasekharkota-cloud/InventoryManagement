from django.contrib import admin
from .models import StockTransaction


@admin.register(StockTransaction)
class StockTransactionAdmin(admin.ModelAdmin):

    list_display = (
        'product',
        'transaction_type',
        'quantity',
        'date',
        'note'
    )

    search_fields = (
        'product__product_name',
        'product__product_code',
        'note'
    )

    list_filter = ('transaction_type', 'date')

    # The history is read-only in Django Admin.
    # Adding a transaction here would NOT change the product's stock,
    # and editing or deleting one would break the history.
    # Use Stock In / Stock Out on the website instead.

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

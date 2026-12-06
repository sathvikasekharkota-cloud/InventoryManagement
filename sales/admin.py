from django.contrib import admin
from .models import Sale, SaleItem


# Sales are read-only in Django Admin.
# Creating, editing or deleting a sale here would NOT update stock or
# stock history. Use the Sales pages on the website instead.

class ReadOnlyAdminMixin:

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class SaleItemInline(ReadOnlyAdminMixin, admin.TabularInline):
    model = SaleItem
    fields = ('product_name', 'product_code', 'unit_price', 'quantity', 'line_total')
    extra = 0


@admin.register(Sale)
class SaleAdmin(ReadOnlyAdminMixin, admin.ModelAdmin):

    list_display = (
        'invoice_number',
        'customer_name',
        'grand_total',
        'status',
        'created_by',
        'created_at'
    )

    search_fields = ('invoice_number', 'customer_name')

    list_filter = ('status', 'created_at')

    inlines = [SaleItemInline]

import uuid

from django import forms
from django.core.validators import MinValueValidator

from products.models import Product
from .models import Sale


class ProductSelect(forms.Select):

    # Adds the price and stock to each <option>, e.g.
    # <option value="3" data-price="599.00" data-stock="10">
    # so the page can show them instantly. The server never trusts these:
    # it reads the real price and stock from the database when saving.

    def create_option(self, name, value, label, selected, index, subindex=None, attrs=None):
        option = super().create_option(name, value, label, selected, index, subindex, attrs)
        product = getattr(value, 'instance', None)
        if product is not None:
            option['attrs']['data-price'] = str(product.price)
            option['attrs']['data-stock'] = str(product.quantity)
        return option


class ProductChoiceField(forms.ModelChoiceField):

    def label_from_instance(self, product):
        stock = 'Out of stock' if product.quantity == 0 else f'In stock: {product.quantity}'
        return f'{product.product_name} ({product.product_code}) - ₹{product.price} - {stock}'


class SaleForm(forms.Form):

    submission_token = forms.UUIDField(widget=forms.HiddenInput)

    customer_name = forms.CharField(
        max_length=100,
        required=False,
        widget=forms.TextInput(attrs={'placeholder': 'Walk-in Customer'})
    )

    customer_phone = forms.CharField(max_length=20, required=False)

    customer_address = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={'rows': 2})
    )

    discount = forms.DecimalField(
        max_digits=12,
        decimal_places=2,
        initial=0,
        validators=[MinValueValidator(0)],
        help_text='Amount in ₹ taken off the subtotal (before tax).'
    )

    note = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={'rows': 2})
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.is_bound:
            # A fresh random code for every new sale form
            self.initial['submission_token'] = uuid.uuid4()


class SaleItemForm(forms.Form):

    product = ProductChoiceField(
        queryset=Product.objects.order_by('product_name'),
        empty_label='-- Select a product --',
        widget=ProductSelect(attrs={'class': 'sale-product'})
    )

    quantity = forms.IntegerField(
        min_value=1,
        widget=forms.NumberInput(attrs={'class': 'sale-quantity', 'min': 1})
    )


class BaseSaleItemFormSet(forms.BaseFormSet):

    def clean(self):
        super().clean()

        if any(self.errors):
            return

        seen = set()
        count = 0

        for form in self.forms:

            if self.can_delete and self._should_delete_form(form):
                continue

            product = form.cleaned_data.get('product')
            if not product:
                continue

            if product.id in seen:
                raise forms.ValidationError(
                    f'"{product.product_name}" is added more than once. '
                    f'Please use one row and enter the total quantity.'
                )

            seen.add(product.id)
            count += 1

        if count == 0:
            raise forms.ValidationError('Add at least one product to the sale.')

    def get_items(self):
        """Return [(product_id, quantity), ...] for the rows that are kept."""
        items = []
        for form in self.forms:
            if self.can_delete and self._should_delete_form(form):
                continue
            product = form.cleaned_data.get('product')
            if product:
                items.append((product.id, form.cleaned_data['quantity']))
        return items


SaleItemFormSet = forms.formset_factory(
    SaleItemForm,
    formset=BaseSaleItemFormSet,
    extra=1,
    can_delete=True,
    max_num=50,
    validate_max=True,
)


class SaleFilterForm(forms.Form):

    # Used by the Sales History page (GET form). Empty = no filter.

    q = forms.CharField(
        required=False,
        max_length=100,
        widget=forms.TextInput(attrs={'placeholder': 'Invoice number or customer name...'})
    )

    status = forms.ChoiceField(
        required=False,
        choices=[('', 'All Sales')] + Sale.Status.choices
    )

    start_date = forms.DateField(
        required=False,
        widget=forms.DateInput(attrs={'type': 'date'})
    )

    end_date = forms.DateField(
        required=False,
        widget=forms.DateInput(attrs={'type': 'date'})
    )

    def clean(self):
        cleaned_data = super().clean()
        start_date = cleaned_data.get('start_date')
        end_date = cleaned_data.get('end_date')

        if start_date and end_date and start_date > end_date:
            raise forms.ValidationError(
                'The "From" date must be before or the same as the "To" date.'
            )

        return cleaned_data


class CancelSaleForm(forms.Form):

    reason = forms.CharField(
        required=False,
        max_length=500,
        widget=forms.Textarea(attrs={'rows': 3, 'placeholder': 'e.g. Customer returned the items'})
    )

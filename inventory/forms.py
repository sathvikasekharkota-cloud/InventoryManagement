from django import forms

from products.models import Product
from .models import StockTransaction


class ProductChoiceField(forms.ModelChoiceField):

    # Show the code and current stock in the dropdown,
    # e.g. "Laptop (LP001) - In stock: 3"
    def label_from_instance(self, product):
        return (
            f'{product.product_name} ({product.product_code}) '
            f'- In stock: {product.quantity}'
        )


class StockTransactionForm(forms.ModelForm):

    product = ProductChoiceField(
        queryset=Product.objects.order_by('product_name'),
        empty_label='-- Select a product --'
    )

    # Quantity must be 1 or more
    quantity = forms.IntegerField(min_value=1)

    class Meta:
        model = StockTransaction

        # transaction_type is set by the view (IN or OUT),
        # and date is filled in automatically.
        fields = [
            'product',
            'quantity',
            'note',
        ]

        widgets = {
            'note': forms.Textarea(attrs={'rows': 3}),
        }


class TransactionFilterForm(forms.Form):

    # Used by the Transaction History page (GET form).
    # Every field is optional: an empty field means "no filter".

    q = forms.CharField(
        required=False,
        max_length=100,
        widget=forms.TextInput(attrs={
            'placeholder': 'Search by product name or code...'
        })
    )

    type = forms.ChoiceField(
        required=False,
        choices=[('', 'All Transactions')] + StockTransaction.TransactionType.choices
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

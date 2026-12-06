/*
 * New Sale page helper.
 * - Shows price, stock and line totals as you choose products.
 * - "+ Add Product" adds a row; "Remove" takes a row out of the sale.
 * - Warns when the quantity is more than the stock.
 * The server checks everything again when the sale is confirmed.
 */
(function () {

    var form = document.getElementById('sale-form');
    if (!form) {
        return;
    }

    var rows = document.getElementById('item-rows');
    var template = document.getElementById('item-template');
    var totalForms = document.getElementById('id_items-TOTAL_FORMS');
    var discountInput = document.getElementById('id_discount');
    var confirmButton = document.getElementById('confirm-sale');
    var taxRate = parseFloat(form.dataset.taxRate || '0');

    function rupees(amount) {
        return '₹' + amount.toLocaleString('en-IN', {
            minimumFractionDigits: 2,
            maximumFractionDigits: 2
        });
    }

    function update() {
        var subtotal = 0;

        rows.querySelectorAll('.item-row').forEach(function (row) {
            var select = row.querySelector('select');
            var quantityInput = row.querySelector('input[type="number"]');
            var removeBox = row.querySelector('input[type="checkbox"]');
            var option = select.options[select.selectedIndex];

            var hasProduct = option && option.dataset.price !== undefined;
            var price = hasProduct ? parseFloat(option.dataset.price) : 0;
            var stock = hasProduct ? parseInt(option.dataset.stock, 10) : 0;
            var quantity = parseInt(quantityInput.value, 10) || 0;
            var removed = removeBox && removeBox.checked;
            var lineTotal = price * quantity;

            row.classList.toggle('removed', !!removed);
            row.querySelector('.item-price').textContent = hasProduct ? rupees(price) : '-';
            row.querySelector('.item-stock').textContent = hasProduct ? stock : '-';
            row.querySelector('.item-total').textContent = hasProduct ? rupees(lineTotal) : '-';

            var warning = row.querySelector('.stock-warning');
            if (hasProduct && !removed && quantity > stock) {
                warning.textContent = stock === 0
                    ? 'This product is out of stock.'
                    : 'Only ' + stock + ' in stock.';
            } else {
                warning.textContent = '';
            }

            if (hasProduct && !removed) {
                subtotal += lineTotal;
            }
        });

        var discount = parseFloat(discountInput.value) || 0;
        var taxable = Math.max(subtotal - discount, 0);
        var tax = Math.round(taxable * taxRate) / 100;

        document.getElementById('subtotal').textContent = rupees(subtotal);
        document.getElementById('tax').textContent = rupees(tax);
        document.getElementById('grand-total').textContent = rupees(taxable + tax);
        document.getElementById('discount-warning').textContent =
            discount > subtotal ? 'Discount cannot be more than the subtotal.' : '';
    }

    document.getElementById('add-item').addEventListener('click', function () {
        var index = parseInt(totalForms.value, 10);
        var html = template.innerHTML.replace(/__prefix__/g, index);
        rows.insertAdjacentHTML('beforeend', html);
        totalForms.value = index + 1;
        update();
    });

    rows.addEventListener('change', update);
    rows.addEventListener('input', update);
    discountInput.addEventListener('input', update);

    // Stop a double click from sending the form twice
    // (the server also ignores repeated submissions).
    form.addEventListener('submit', function () {
        confirmButton.disabled = true;
        confirmButton.textContent = 'Saving...';
    });

    update();
})();

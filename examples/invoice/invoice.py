"""Calculate a small invoice using integer cents."""


def invoice_total(unit_price: int, quantity: int, discount_percent: int = 0) -> int:
    if unit_price < 0 or quantity < 0 or not 0 <= discount_percent <= 100:
        raise ValueError("Expected a nonnegative price and quantity, and a discount of 0–100%.")
    subtotal = unit_price * quantity
    discount = subtotal * discount_percent // 100
    return subtotal - discount

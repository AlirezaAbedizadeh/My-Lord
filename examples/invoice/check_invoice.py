"""Run with Python. No external packages are required."""

from invoice import invoice_total


def main() -> None:
    examples = (
        ("three units with a discount", (1250, 3, 10), 3375),
        ("no discount", (500, 2), 1000),
        ("empty invoice", (1250, 0, 10), 0),
        ("full discount", (500, 2, 100), 0),
    )
    for label, args, expected in examples:
        total = invoice_total(*args)
        assert total == expected, f"{label}: expected {expected}, got {total}"
        print(f"PASS: {label} -> {total} cents")
    print(f"{len(examples)} invoice cases passed.")


if __name__ == "__main__":
    main()


"""One-shot script to place a Buy Limit order grid on WBTCUSDT (spot)."""

import argparse
import math
import sys

from pybit.unified_trading import HTTP
from config import load_config

MIN_BELOW_MARKET_PCT = 0.1
MIN_SPAN_PCT = 0.5
MIN_STEPS = 3
MIN_ORDER_USDT = 50.0


def floor_to(val: float, decimals: int) -> float:
    factor = 10**decimals
    return math.floor(round(val, 8) * factor) / factor


def build_grid(
    market_price: float, max_price: float, min_price: float, usdt: float, steps: int, split: str = "usdt"
) -> list[tuple[float, float]]:
    max_allowed = market_price * (1 - MIN_BELOW_MARKET_PCT / 100)
    if max_price <= 0 or max_price > max_allowed:
        raise ValueError(f"Макс. цена должна быть > 0 и <= {max_allowed:.1f} (рынок -{MIN_BELOW_MARKET_PCT}%).")
    min_allowed = max_price * (1 - MIN_SPAN_PCT / 100)
    if min_price <= 0 or min_price > min_allowed:
        raise ValueError(f"Мин. цена должна быть > 0 и <= {min_allowed:.1f} (макс. цена -{MIN_SPAN_PCT}%).")
    if usdt <= 0:
        raise ValueError("Бюджет в USDT должен быть > 0.")
    if steps < MIN_STEPS:
        raise ValueError(f"Количество шагов должно быть >= {MIN_STEPS}.")
    if split not in ("usdt", "wbtc"):
        raise ValueError("Режим разбивки должен быть 'usdt' или 'wbtc'.")

    step_size = (max_price - min_price) / (steps - 1)
    prices = [floor_to(max_price - i * step_size, 1) for i in range(steps)]
    equal_qty = floor_to(usdt / sum(prices), 5) if split == "wbtc" else 0.0
    usdt_per_order = usdt / steps

    orders: list[tuple[float, float]] = []
    for price in prices:
        qty = equal_qty if split == "wbtc" else floor_to(usdt_per_order / price, 5)
        if qty <= 0:
            raise ValueError(f"Объём WBTC на уровне {price:.1f} после округления до 5 знаков равен 0.")
        if price * qty < MIN_ORDER_USDT:
            raise ValueError(
                f"Сумма ордера @ {price:.1f} ({price * qty:.2f} USDT) < {MIN_ORDER_USDT:.0f} USDT. "
                "Измените количество шагов или бюджет."
            )
        orders.append((price, qty))
    return orders


def ask_value(prompt: str, cast, check, preset=None):
    if preset is not None:
        err = check(preset)
        if err:
            sys.exit(f"Ошибка: {err}")
        return preset
    while True:
        raw = input(prompt).strip().replace(",", ".")
        try:
            val = cast(raw)
        except ValueError:
            print("Неверный формат числа, попробуйте ещё раз.")
            continue
        err = check(val)
        if err:
            print(f"Ошибка: {err}")
            continue
        return val


def main() -> None:
    p = argparse.ArgumentParser(description="Сетка лимитных ордеров Buy на WBTCUSDT (spot).")
    p.add_argument("--max-price", type=float)
    p.add_argument("--min-price", type=float)
    p.add_argument("--usdt", type=float)
    p.add_argument("--split", choices=["usdt", "wbtc"], help="Режим разбивки: usdt или wbtc")
    p.add_argument("--steps", type=int)
    p.add_argument("--dry-run", action="store_true", help="Показать расчёт без отправки ордеров")
    args = p.parse_args()

    config = load_config()
    session = HTTP(
        testnet=config.testnet,
        api_key=config.api_key,
        api_secret=config.api_secret,
        rsa_authentication=config.rsa_authentication,
    )

    ticker = session.get_tickers(category="spot", symbol="WBTCUSDT")
    market = float(ticker["result"]["list"][0]["lastPrice"])
    max_allowed = market * (1 - MIN_BELOW_MARKET_PCT / 100)

    usdt_info = "н/д"
    try:
        bal = session.get_wallet_balance(accountType="UNIFIED", coin="USDT")
        coins = bal.get("result", {}).get("list", [{}])[0].get("coin", [])
        if coins:
            total = float(coins[0].get("walletBalance") or 0)
            locked = float(coins[0].get("locked") or 0)
            usdt_info = f"{total:.2f} USDT (свободно: {max(0.0, total - locked):.2f})"
    except Exception as e:
        usdt_info = f"ошибка ({e})"

    print(f"Режим: {'TESTNET' if config.testnet else 'MAINNET'} | Рыночная цена WBTCUSDT: {market:.1f} USDT | Баланс: {usdt_info}")

    max_price = ask_value(
        f"Максимальная цена (<= {max_allowed:.1f} USDT): ",
        float,
        lambda v: None if 0 < v <= max_allowed else f"должна быть > 0 и <= {max_allowed:.1f} (-{MIN_BELOW_MARKET_PCT}% от рынка)",
        args.max_price,
    )
    min_allowed = max_price * (1 - MIN_SPAN_PCT / 100)
    min_price = ask_value(
        f"Минимальная цена (<= {min_allowed:.1f} USDT): ",
        float,
        lambda v: None if 0 < v <= min_allowed else f"должна быть > 0 и <= {min_allowed:.1f} (-{MIN_SPAN_PCT}% от макс. цены)",
        args.min_price,
    )
    usdt = ask_value("Суммарный бюджет в USDT: ", float, lambda v: None if v > 0 else "должен быть > 0", args.usdt)
    split = ask_value(
        "Режим разбивки [usdt/wbtc] (Enter = usdt): ",
        lambda s: (s.lower() or "usdt"),
        lambda v: None if v in ("usdt", "wbtc") else "введите usdt или wbtc",
        args.split,
    )
    steps = ask_value(
        f"Количество шагов (>= {MIN_STEPS}): ",
        int,
        lambda v: None if v >= MIN_STEPS else f"должно быть >= {MIN_STEPS}",
        args.steps,
    )

    try:
        orders = build_grid(market, max_price, min_price, usdt, steps, split)
    except ValueError as e:
        sys.exit(f"Ошибка: {e}")

    total_cost = sum(price * qty for price, qty in orders)
    print("-" * 55)
    for i, (price, qty) in enumerate(orders, 1):
        print(f"  #{i:02d}: Buy {qty:.5f} WBTC @ {price:.1f} USDT (~{price * qty:.2f} USDT)")
    print(f"Итого: ~{total_cost:.2f} USDT | {sum(q for _, q in orders):.5f} WBTC")
    print("-" * 55)

    if args.dry_run:
        print("DRY-RUN: ордера не отправлены.")
        return

    if input("Выставить ордера на биржу? [y/N]: ").strip().lower() not in ("y", "yes", "д", "да"):
        print("Отменено.")
        return

    for i, (price, qty) in enumerate(orders, 1):
        try:
            resp = session.place_order(
                category="spot",
                symbol="WBTCUSDT",
                side="Buy",
                orderType="Limit",
                price=f"{price:.1f}",
                qty=f"{qty:.5f}",
                timeInForce="GTC",
            )
            print(f"[OK] #{i:02d} @ {price:.1f} -> orderId={resp.get('result', {}).get('orderId', '?')}")
        except Exception as e:
            print(f"[ERR] #{i:02d} @ {price:.1f} -> {e}")


if __name__ == "__main__":
    main()

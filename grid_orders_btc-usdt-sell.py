"""One-shot script to place a Sell Limit order grid on BTCUSDT (spot)."""

import argparse
import math
import sys

from pybit.unified_trading import HTTP
from config import load_config

MIN_ABOVE_MARKET_PCT = 0.1
MIN_SPAN_PCT = 0.5
MIN_STEPS = 3
MIN_ORDER_USDT = 50.0


def floor_to(val: float, decimals: int) -> float:
    factor = 10**decimals
    return math.floor(round(val, 8) * factor) / factor


def build_grid(
    market_price: float, min_price: float, max_price: float, btc: float, steps: int
) -> tuple[list[float], float]:
    min_allowed = market_price * (1 + MIN_ABOVE_MARKET_PCT / 100)
    if min_price < min_allowed:
        raise ValueError(f"Мин. цена должна быть >= {min_allowed:.1f} (рынок +{MIN_ABOVE_MARKET_PCT}%).")
    max_allowed = min_price * (1 + MIN_SPAN_PCT / 100)
    if max_price < max_allowed:
        raise ValueError(f"Макс. цена должна быть >= {max_allowed:.1f} (мин. цена +{MIN_SPAN_PCT}%).")
    if btc <= 0:
        raise ValueError("Сумма в BTC должна быть > 0.")
    if steps < MIN_STEPS:
        raise ValueError(f"Количество шагов должно быть >= {MIN_STEPS}.")

    qty = floor_to(btc / steps, 5)
    if qty <= 0:
        raise ValueError("Объём на один ордер после округления до 5 знаков равен 0.")

    step_size = (max_price - min_price) / (steps - 1)
    prices = [floor_to(min_price + i * step_size, 1) for i in range(steps)]
    for price in prices:
        if price * qty < MIN_ORDER_USDT:
            raise ValueError(
                f"Сумма ордера @ {price:.1f} ({price * qty:.2f} USDT) < {MIN_ORDER_USDT:.0f} USDT. "
                "Измените количество шагов или объём."
            )
    return prices, qty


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
    p = argparse.ArgumentParser(description="Сетка лимитных ордеров Sell на BTCUSDT (spot).")
    p.add_argument("--min-price", type=float)
    p.add_argument("--max-price", type=float)
    p.add_argument("--btc", type=float)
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

    ticker = session.get_tickers(category="spot", symbol="BTCUSDT")
    market = float(ticker["result"]["list"][0]["lastPrice"])
    min_allowed = market * (1 + MIN_ABOVE_MARKET_PCT / 100)

    btc_info = "н/д"
    try:
        bal = session.get_wallet_balance(accountType="UNIFIED", coin="BTC")
        coins = bal.get("result", {}).get("list", [{}])[0].get("coin", [])
        if coins:
            total = float(coins[0].get("walletBalance") or 0)
            locked = float(coins[0].get("locked") or 0)
            btc_info = f"{total:.5f} BTC (свободно: {max(0.0, total - locked):.5f})"
    except Exception as e:
        btc_info = f"ошибка ({e})"

    print(f"Режим: {'TESTNET' if config.testnet else 'MAINNET'} | Рыночная цена BTCUSDT: {market:.1f} USDT | Баланс: {btc_info}")

    min_price = ask_value(
        f"Минимальная цена (>= {min_allowed:.1f} USDT): ",
        float,
        lambda v: None if v >= min_allowed else f"должна быть >= {min_allowed:.1f} (+{MIN_ABOVE_MARKET_PCT}% от рынка)",
        args.min_price,
    )
    max_allowed = min_price * (1 + MIN_SPAN_PCT / 100)
    max_price = ask_value(
        f"Максимальная цена (>= {max_allowed:.1f} USDT): ",
        float,
        lambda v: None if v >= max_allowed else f"должна быть >= {max_allowed:.1f} (+{MIN_SPAN_PCT}% от мин. цены)",
        args.max_price,
    )
    btc = ask_value("Сумма в BTC: ", float, lambda v: None if v > 0 else "должна быть > 0", args.btc)
    steps = ask_value(
        f"Количество шагов (>= {MIN_STEPS}): ",
        int,
        lambda v: None if v >= MIN_STEPS else f"должно быть >= {MIN_STEPS}",
        args.steps,
    )

    try:
        prices, qty = build_grid(market, min_price, max_price, btc, steps)
    except ValueError as e:
        sys.exit(f"Ошибка: {e}")

    print("-" * 50)
    for i, price in enumerate(prices, 1):
        print(f"  #{i:02d}: Sell {qty:.5f} BTC @ {price:.1f} USDT (~{price * qty:.2f} USDT)")
    print("-" * 50)

    if args.dry_run:
        print("DRY-RUN: ордера не отправлены.")
        return

    if input("Выставить ордера на биржу? [y/N]: ").strip().lower() not in ("y", "yes", "д", "да"):
        print("Отменено.")
        return

    for i, price in enumerate(prices, 1):
        try:
            resp = session.place_order(
                category="spot",
                symbol="BTCUSDT",
                side="Sell",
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

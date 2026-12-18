"""
Standalone one-shot script to place a grid of manual Limit orders on BTCUSDT (spot).
Uses the same API credentials from .env via config.load_config().
"""

import argparse
import math
import sys
from pybit.unified_trading import HTTP
from config import load_config


def floor_to(val: float, decimals: int) -> float:
    factor = 10**decimals
    return math.floor(round(val, 8) * factor) / factor


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Выставить сетку лимитных ордеров на BTCUSDT (spot)."
    )
    parser.add_argument("--min-price", type=float, required=True, help="Минимальная цена (USDT)")
    parser.add_argument("--max-price", type=float, required=True, help="Максимальная цена (USDT)")
    parser.add_argument("--btc", type=float, required=True, help="Общий объём в BTC")
    parser.add_argument("--steps", type=int, required=True, help="Количество ордеров (шагов)")
    parser.add_argument(
        "--side",
        choices=["Buy", "Sell"],
        default="Sell",
        help="Направление ордеров: Buy или Sell (по умолчанию: Sell)",
    )
    parser.add_argument("--dry-run", action="store_true", help="Только показать расчёт без отправки на биржу")
    parser.add_argument("--yes", "-y", action="store_true", help="Не спрашивать подтверждение перед отправкой")
    return parser.parse_args()


def main() -> None:
    args = parse_args()

    if args.min_price <= 0 or args.max_price <= 0:
        sys.exit("Ошибка: цены должны быть > 0.")
    if args.max_price <= args.min_price:
        sys.exit("Ошибка: --max-price должен быть больше --min-price.")
    if args.btc <= 0:
        sys.exit("Ошибка: --btc должен быть > 0.")
    if args.steps < 1:
        sys.exit("Ошибка: --steps должен быть >= 1.")

    qty_per_order = floor_to(args.btc / args.steps, 5)
    if qty_per_order <= 0:
        sys.exit("Ошибка: объём на один ордер после округления до 5 знаков равен 0.")

    if args.steps == 1:
        prices = [floor_to(args.min_price, 1)]
    else:
        step_size = (args.max_price - args.min_price) / (args.steps - 1)
        prices = [floor_to(args.min_price + i * step_size, 1) for i in range(args.steps)]

    config = load_config()
    mode = "TESTNET" if config.testnet else "MAINNET"
    print(f"Режим: {mode} | Пара: BTCUSDT | Сторона: {args.side}")
    print(f"Ордеров: {len(prices)} | Объём каждого: {qty_per_order:.5f} BTC")
    print("-" * 50)
    for idx, price in enumerate(prices, 1):
        usdt_val = price * qty_per_order
        print(f"  #{idx:02d}: {args.side} {qty_per_order:.5f} BTC @ {price:.1f} USDT (~{usdt_val:.2f} USDT)")
    print("-" * 50)

    if args.dry_run:
        print("DRY-RUN: ордера не отправлены.")
        return

    if not args.yes:
        confirm = input("Выставить эти ордера на биржу? [y/N]: ").strip().lower()
        if confirm not in ("y", "yes", "д", "да"):
            print("Отменено.")
            return

    session = HTTP(
        testnet=config.testnet,
        api_key=config.api_key,
        api_secret=config.api_secret,
        rsa_authentication=config.rsa_authentication,
    )

    for idx, price in enumerate(prices, 1):
        try:
            resp = session.place_order(
                category="spot",
                symbol="BTCUSDT",
                side=args.side,
                orderType="Limit",
                price=f"{price:.1f}",
                qty=f"{qty_per_order:.5f}",
                timeInForce="GTC",
            )
            order_id = resp.get("result", {}).get("orderId", "?")
            print(f"[OK] #{idx:02d} @ {price:.1f} -> orderId={order_id}")
        except Exception as e:
            print(f"[ERR] #{idx:02d} @ {price:.1f} -> {e}")


if __name__ == "__main__":
    main()

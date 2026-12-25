"""One-shot script to place a Buy Limit order grid on any allowed spot pair."""

import argparse
from decimal import Decimal, ROUND_DOWN
import sys

from pybit.unified_trading import HTTP
from config import load_config

ALLOWED_PAIRS = (
    "MNT/USDT",
    "STETH/USDT",
    "STRK/USDT",
    "XAUT/USDT",
)
MIN_BELOW_MARKET_PCT = 0.1
MIN_SPAN_PCT = 0.5
MIN_STEPS = 3
MIN_ORDER_USDT = 10.0


def floor_step(val: float | Decimal, step_str: str) -> Decimal:
    step = Decimal(step_str)
    return ((Decimal(str(val)) / step).to_integral_value(rounding=ROUND_DOWN) * step).quantize(step)


def build_grid(
    market_price: float,
    max_price: float,
    min_price: float,
    usdt: float,
    steps: int,
    tick_size: str,
    base_precision: str,
    split: str = "usdt",
) -> list[tuple[Decimal, Decimal]]:
    max_allowed = market_price * (1 - MIN_BELOW_MARKET_PCT / 100)
    if max_price <= 0 or max_price > max_allowed:
        raise ValueError(f"Макс. цена должна быть > 0 и <= {floor_step(max_allowed, tick_size)} (рынок -{MIN_BELOW_MARKET_PCT}%).")
    min_allowed = max_price * (1 - MIN_SPAN_PCT / 100)
    if min_price <= 0 or min_price > min_allowed:
        raise ValueError(f"Мин. цена должна быть > 0 и <= {floor_step(min_allowed, tick_size)} (макс. цена -{MIN_SPAN_PCT}%).")
    if usdt <= 0:
        raise ValueError("Бюджет в USDT должен быть > 0.")
    if steps < MIN_STEPS:
        raise ValueError(f"Количество шагов должно быть >= {MIN_STEPS}.")
    if split not in ("usdt", "base"):
        raise ValueError("Режим разбивки должен быть 'usdt' или 'base'.")

    step_size = (max_price - min_price) / (steps - 1)
    prices = [floor_step(max_price - i * step_size, tick_size) for i in range(steps)]
    if any(p <= 0 for p in prices):
        raise ValueError("Цена одного из уровней после округления <= 0.")

    usdt_dec = Decimal(str(usdt))
    equal_qty = floor_step(usdt_dec / sum(prices), base_precision) if split == "base" else Decimal(0)
    usdt_per_order = usdt_dec / Decimal(steps)

    orders: list[tuple[Decimal, Decimal]] = []
    for price in prices:
        qty = equal_qty if split == "base" else floor_step(usdt_per_order / price, base_precision)
        if qty <= 0:
            raise ValueError(f"Объём на уровне {price} после округления по шагу {base_precision} равен 0.")
        if price * qty < Decimal(str(MIN_ORDER_USDT)):
            raise ValueError(
                f"Сумма ордера @ {price} ({price * qty:.2f} USDT) < {MIN_ORDER_USDT:.0f} USDT. "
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
            print("Неверный формат, попробуйте ещё раз.")
            continue
        err = check(val)
        if err:
            print(f"Ошибка: {err}")
            continue
        return val


def normalize_pair(raw: str) -> str:
    s = raw.strip().upper()
    if s.isdigit():
        idx = int(s) - 1
        if 0 <= idx < len(ALLOWED_PAIRS):
            return ALLOWED_PAIRS[idx]
    for pair in ALLOWED_PAIRS:
        if s in (pair, pair.replace("/", "")):
            return pair
    raise ValueError("unknown pair")


def fetch_instrument(session: HTTP, pair: str) -> tuple[str, str, str]:
    symbol = pair.replace("/", "")
    try:
        items = session.get_instruments_info(category="spot", symbol=symbol).get("result", {}).get("list", [])
    except Exception as e:
        raise ValueError(f"Пара {pair} ({symbol}) не найдена на споте Bybit: {e}") from e
    if not items:
        raise ValueError(f"Пара {pair} ({symbol}) не найдена на споте Bybit.")
    info = items[0]
    status = info.get("status", "")
    if status and status != "Trading":
        raise ValueError(f"Пара {pair} ({symbol}) недоступна для торговли (status={status}).")
    return symbol, info["priceFilter"]["tickSize"], info["lotSizeFilter"]["basePrecision"]


def main() -> None:
    p = argparse.ArgumentParser(description="Универсальная сетка лимитных ордеров Buy на споте.")
    p.add_argument("--pair", help=f"Торговая пара: {', '.join(ALLOWED_PAIRS)}")
    p.add_argument("--max-price", type=float)
    p.add_argument("--min-price", type=float)
    p.add_argument("--usdt", type=float)
    p.add_argument("--split", help="Режим разбивки: usdt или название монеты (например, mnt / base)")
    p.add_argument("--steps", type=int)
    p.add_argument("--dry-run", action="store_true", help="Показать расчёт без отправки ордеров")
    p.add_argument("--check-all-pair", action="store_true", help="Проверить все пары из ALLOWED_PAIRS и выйти")
    args = p.parse_args()

    config = load_config()
    session = HTTP(
        testnet=config.testnet,
        api_key=config.api_key,
        api_secret=config.api_secret,
        rsa_authentication=config.rsa_authentication,
    )

    if args.check_all_pair:
        print(f"Проверка пар ({'TESTNET' if config.testnet else 'MAINNET'}):")
        has_err = False
        for item in ALLOWED_PAIRS:
            try:
                sym, tick, prec = fetch_instrument(session, item)
                print(f"  [OK]  {item} -> {sym} (tickSize={tick}, basePrecision={prec})")
            except ValueError as e:
                has_err = True
                print(f"  [ERR] {e}")
        sys.exit(1 if has_err else 0)

    pairs_menu = ", ".join(f"{i}) {pair}" for i, pair in enumerate(ALLOWED_PAIRS, 1))
    if args.pair:
        try:
            pair = normalize_pair(args.pair)
        except ValueError:
            sys.exit(f"Ошибка: недопустимая пара '{args.pair}'. Доступные: {', '.join(ALLOWED_PAIRS)}")
    else:
        pair = ask_value(
            f"Выберите пару [{pairs_menu}]: ",
            normalize_pair,
            lambda v: None if v in ALLOWED_PAIRS else f"доступные пары: {', '.join(ALLOWED_PAIRS)}",
        )

    base, quote = pair.split("/")
    try:
        symbol, tick_size, base_precision = fetch_instrument(session, pair)
    except ValueError as e:
        sys.exit(f"Ошибка: {e}")

    ticker = session.get_tickers(category="spot", symbol=symbol)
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

    print(
        f"Режим: {'TESTNET' if config.testnet else 'MAINNET'} | "
        f"Пара: {pair} | Рынок: {floor_step(market, tick_size)} {quote} | Баланс: {usdt_info}"
    )

    max_price = ask_value(
        f"Максимальная цена (<= {floor_step(max_allowed, tick_size)} {quote}): ",
        float,
        lambda v: None if 0 < v <= max_allowed else f"должна быть > 0 и <= {floor_step(max_allowed, tick_size)} (-{MIN_BELOW_MARKET_PCT}% от рынка)",
        args.max_price,
    )
    min_allowed = max_price * (1 - MIN_SPAN_PCT / 100)
    min_price = ask_value(
        f"Минимальная цена (<= {floor_step(min_allowed, tick_size)} {quote}): ",
        float,
        lambda v: None if 0 < v <= min_allowed else f"должна быть > 0 и <= {floor_step(min_allowed, tick_size)} (-{MIN_SPAN_PCT}% от макс. цены)",
        args.min_price,
    )
    usdt = ask_value("Суммарный бюджет в USDT: ", float, lambda v: None if v > 0 else "должен быть > 0", args.usdt)

    base_lower = base.lower()
    parse_split = lambda s: "usdt" if s.lower() in ("", "usdt") else ("base" if s.lower() in (base_lower, "base") else s.lower())
    split = ask_value(
        f"Режим разбивки [usdt/{base_lower}] (Enter = usdt): ",
        parse_split,
        lambda v: None if v in ("usdt", "base") else f"введите usdt или {base_lower}",
        parse_split(args.split) if args.split is not None else None,
    )
    steps = ask_value(
        f"Количество шагов (>= {MIN_STEPS}): ",
        int,
        lambda v: None if v >= MIN_STEPS else f"должно быть >= {MIN_STEPS}",
        args.steps,
    )

    try:
        orders = build_grid(market, max_price, min_price, usdt, steps, tick_size, base_precision, split)
    except ValueError as e:
        sys.exit(f"Ошибка: {e}")

    total_cost = sum(price * qty for price, qty in orders)
    total_qty = sum(qty for _, qty in orders)
    print("-" * 55)
    for i, (price, qty) in enumerate(orders, 1):
        print(f"  #{i:02d}: Buy {qty} {base} @ {price} {quote} (~{price * qty:.2f} {quote})")
    print(f"Итого: ~{total_cost:.2f} {quote} | {total_qty} {base}")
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
                symbol=symbol,
                side="Buy",
                orderType="Limit",
                price=str(price),
                qty=str(qty),
                timeInForce="GTC",
            )
            print(f"[OK] #{i:02d} @ {price} -> orderId={resp.get('result', {}).get('orderId', '?')}")
        except Exception as e:
            print(f"[ERR] #{i:02d} @ {price} -> {e}")


if __name__ == "__main__":
    main()

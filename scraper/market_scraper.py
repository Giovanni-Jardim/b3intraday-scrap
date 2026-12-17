
import argparse
import time
from pathlib import Path

import pandas as pd
import yfinance as yf

ASSETS = {
    "IBOV": "^BVSP",
    "DOLAR": "BRL=X"
}

PERIODS = {
    "1m": "7d",
    "5m": "60d",
    "15m": "60d",
    "30m": "60d",
    "1h": "730d",
    "1d": "max"
}

COLS = [
    "Ticker", "Date", "Time",
    "Open", "High", "Low", "Close", "Volume"
]

KEY = ["Ticker", "Date", "Time"]


def fetch(name, symbol, interval):

    for attempt in range(3):
        try:
            df = yf.download(
                symbol,
                period=PERIODS[interval],
                interval=interval,
                auto_adjust=False,
                progress=False,
                threads=False,
                ignore_tz=(interval == "1d")
            )

            if df is None or df.empty:
                raise ValueError("Sem dados")

            if isinstance(df.columns, pd.MultiIndex):
                df.columns = df.columns.get_level_values(0)

            df = df.copy()

            if interval != "1d":
                if df.index.tz is None:
                    df.index = df.index.tz_localize("UTC")

                df.index = (
                    df.index
                    .tz_convert("America/Sao_Paulo")
                    .tz_localize(None)
                )

            df["Ticker"] = name
            df["Date"] = df.index.strftime("%Y-%m-%d")

            if interval == "1d":
                df["Time"] = "00:00:00"
            else:
                df["Time"] = df.index.strftime("%H:%M:%S")

            if "Volume" not in df.columns:
                df["Volume"] = 0

            df["Volume"] = df["Volume"].fillna(0)

            df = df[COLS].reset_index(drop=True)

            df = df.dropna(
                subset=["Open", "High", "Low", "Close"]
            )

            if df.empty:
                raise ValueError("Sem registros validos")

            return df

        except Exception as exc:
            print(
                f"{name} {interval} - "
                f"Tentativa {attempt + 1}: {exc}"
            )

            if attempt < 2:
                time.sleep(5)

    return None


def save_monthly(df, name, interval, root):

    root.mkdir(parents=True, exist_ok=True)

    for month, group in df.groupby(df["Date"].str[:7]):

        suffix = month.replace("-", "_")

        path = root / f"{name}_{interval}_{suffix}.txt"

        if path.exists():
            old = pd.read_csv(
                path,
                header=None,
                names=COLS,
                dtype={
                    "Ticker": str,
                    "Date": str,
                    "Time": str
                }
            )

            group = pd.concat(
                [old, group],
                ignore_index=True
            )

        group = group.drop_duplicates(
            subset=KEY,
            keep="last"
        )

        group = group.sort_values(KEY)

        temp = path.with_suffix(".tmp")

        group.to_csv(
            temp,
            index=False,
            header=False,
            float_format="%.8f"
        )

        temp.replace(path)

        print(f"{path}: {len(group)} registros")


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--interval",
        choices=list(PERIODS) + ["all"],
        default="all"
    )

    parser.add_argument(
        "--asset",
        choices=list(ASSETS) + ["all"],
        default="all"
    )

    parser.add_argument(
        "--data-dir",
        default="data/market/consolidated"
    )

    args = parser.parse_args()

    intervals = (
        list(PERIODS)
        if args.interval == "all"
        else [args.interval]
    )

    assets = (
        ASSETS
        if args.asset == "all"
        else {args.asset: ASSETS[args.asset]}
    )

    root = Path(args.data_dir)

    failures = []

    for name, symbol in assets.items():

        for interval in intervals:

            print(f"\nColetando {name} - {interval}")

            df = fetch(name, symbol, interval)

            if df is None:
                failures.append(f"{name} {interval}")
                continue

            save_monthly(df, name, interval, root)

            print(
                f"OK {name} {interval}: "
                f"{len(df)} registros coletados; "
                f"{df['Date'].min()} a "
                f"{df['Date'].max()}"
            )

            time.sleep(2)

    if failures:
        print("\nFalhas:", ", ".join(failures))
        return 1

    print("\nCOLETA FINALIZADA COM SUCESSO")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

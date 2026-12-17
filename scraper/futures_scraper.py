#!/usr/bin/env python3
"""Dow Jones futures (YM=F) -> AmiBroker monthly ASCII files."""
import argparse
from pathlib import Path
import time
import pandas as pd
import yfinance as yf

PERIODS = {'1m':'7d','5m':'60d','15m':'60d','30m':'60d','1h':'730d','1d':'max'}
COLS = ['Ticker','Date','Time','Open','High','Low','Close','Volume']
KEY = COLS[:3]

def collect(interval, root):
    for attempt in range(3):
        try:
            df = yf.download('YM=F', period=PERIODS[interval], interval=interval,
                             auto_adjust=False, progress=False, threads=False)
            if df.empty:
                raise RuntimeError('Yahoo retornou zero registros')
            if isinstance(df.columns, pd.MultiIndex):
                df.columns = df.columns.get_level_values(0)
            df = df.dropna(subset=COLS[3:]).copy()
            if df.empty:
                raise RuntimeError('Nenhum registro OHLCV valido')
            if interval != '1d':
                if df.index.tz is None:
                    raise RuntimeError('Timestamp intraday sem fuso: conversao insegura')
                df.index = df.index.tz_convert('America/Sao_Paulo')
            df['Ticker'] = 'DOWFUT'
            df['Date'] = df.index.strftime('%Y-%m-%d')
            df['Time'] = '00:00:00' if interval == '1d' else df.index.strftime('%H:%M:%S')
            df = df[COLS].reset_index(drop=True)
            break
        except Exception as exc:
            print(f'Tentativa {attempt+1}: {exc}', flush=True)
            if attempt == 2:
                raise
            time.sleep(5)
    root.mkdir(parents=True, exist_ok=True)
    for month, rows in df.groupby(df['Date'].str[:7]):
        path = root / f'DOWFUT_{interval}_{month.replace("-", "_")}.txt'
        if path.exists():
            old = pd.read_csv(path, header=None, names=COLS, dtype={'Ticker':str,'Date':str,'Time':str})
            rows = pd.concat([old, rows], ignore_index=True)
        rows = rows.drop_duplicates(KEY, keep='last').sort_values(KEY)
        temp = path.with_suffix('.tmp')
        rows.to_csv(temp, index=False, header=False)
        temp.replace(path)
        print(f'{path}: {len(rows)} registros', flush=True)
    print(f'OK {interval}: {len(df)} registros coletados; {df.Date.min()} a {df.Date.max()}', flush=True)

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--interval', choices=[*PERIODS,'all'], default='5m')
    parser.add_argument('--data-dir', type=Path, default=Path('data/futures/consolidated'))
    args = parser.parse_args()
    failures = []
    for interval in PERIODS if args.interval == 'all' else [args.interval]:
        try:
            collect(interval, args.data_dir)
        except Exception as exc:
            failures.append(interval)
            print(f'ERRO {interval}: {exc}', flush=True)
    if failures:
        raise SystemExit('Falhas: ' + ', '.join(failures))

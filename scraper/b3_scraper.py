#!/usr/bin/env python3
"""B3 intraday scraper — ASCII AmiBroker, horários de Brasília."""
import argparse
import json
import os
import re
import shutil
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import yfinance as yf

COLS = ['Ticker', 'Date', 'Time', 'Open', 'High', 'Low', 'Close', 'Volume']
KEY = COLS[:3]
INTERVALS = {'1m': '5d', '5m': '20d', '15m': '30d', '30m': '60d', '1h': '730d'}
DEFAULT = 'PETR4,VALE3,ITUB4,BBDC4,ABEV3,WEGE3,RENT3,LREN3,PRIO3,SUZB3,RADL3,RAIL3,BBAS3,VIVT3,TOTS3'
LIMIT = 90 * 1024**2

def now():
    return datetime.now(ZoneInfo('America/Sao_Paulo'))

def read(path):
    df = pd.read_csv(path, header=None, dtype=str, keep_default_na=False)
    if df.shape[1] != 8:
        raise ValueError(f'Formato inválido: {path}')
    df.columns = COLS
    pd.to_datetime(df['Date'] + ' ' + df['Time'], format='%Y-%m-%d %H:%M:%S', errors='raise')
    return df

def clean(df):
    return df.drop_duplicates(KEY, keep='last').sort_values(KEY).reset_index(drop=True)

def write(df, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.tmp')
    df.to_csv(tmp, index=False, header=False)
    if tmp.stat().st_size >= LIMIT:
        tmp.unlink()
        raise ValueError(f'Arquivo excede limite preventivo de 90 MiB: {path}')
    tmp.replace(path)

def merge(path, df):
    if path.exists():
        df = pd.concat([read(path), df], ignore_index=True)
    write(clean(df), path)

def tickers(args):
    if args:
        values = args
    elif os.getenv('B3_TICKERS', '').strip():
        values = os.environ['B3_TICKERS'].split(',')
    elif Path('config/tickers.json').exists():
        values = json.loads(Path('config/tickers.json').read_text())['tickers']
    else:
        values = DEFAULT.split(',')
    return list(dict.fromkeys(x.strip().upper() for x in values if x.strip()))

def fetch(ticker, interval):
    for attempt in range(3):
        try:
            df = yf.download(ticker + '.SA', period=INTERVALS[interval], interval=interval,
                             progress=False, auto_adjust=False, threads=False)
            if df.empty:
                raise ValueError('Sem dados')
            if isinstance(df.columns, pd.MultiIndex):
                df.columns = df.columns.get_level_values(0)
            if df.index.tz is None:
                df.index = df.index.tz_localize('UTC')
            df.index = df.index.tz_convert('America/Sao_Paulo').tz_localize(None)
            df = df.dropna(subset=COLS[3:]).copy()
            if df.empty:
                raise ValueError('Sem registros válidos')
            df['Ticker'] = ticker
            df['Date'] = df.index.strftime('%Y-%m-%d')
            df['Time'] = df.index.strftime('%H:%M:%S')
            return df[COLS].astype(str)
        except Exception as exc:
            print(f'{ticker}: tentativa {attempt+1}: {exc}', flush=True)
            if attempt < 2:
                time.sleep(5)
    return None

def rebuild(root):
    """Reconstroi por timeframe identificado no nome dos arquivos individuais."""
    groups = {}
    coverage = []
    # Inclui snapshots históricos para recuperar registros eventualmente ausentes.
    pattern = re.compile(r'^([A-Z0-9]+)_(1m|5m|15m|30m|1h)_(consolidated|\d{8})\.txt$')
    sources = {}
    for path in sorted(root.glob('*.txt')):
        match = pattern.fullmatch(path.name)
        if match:
            ticker, interval, suffix = match.groups()

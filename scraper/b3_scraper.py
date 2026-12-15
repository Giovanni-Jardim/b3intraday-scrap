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
            sources.setdefault((ticker, interval), []).append((suffix, path))
    if not sources:
        raise ValueError('Nenhum arquivo individual encontrado')
    for (ticker, interval), paths in sorted(sources.items()):
        frames = []
        # Consolidado individual tem precedência sobre snapshots anteriores.
        for _, path in sorted(paths, key=lambda p: (p[0] == 'consolidated', p[0])):
            df = read(path)
            if not df['Ticker'].eq(ticker).all():
                raise ValueError(f'Ticker incompatível: {path}')
            frames.append(df)
        df = clean(pd.concat(frames, ignore_index=True))
        coverage.append(dict(ticker=ticker, interval=interval, records=len(df), first=df.Date.min(), last=df.Date.max()))
        for month, part in df.groupby(df.Date.str[:7]):
            groups.setdefault((interval, month), []).append(part)
    expected = sum(x['records'] for x in coverage)
    actual = 0
    for (interval, month), frames in sorted(groups.items()):
        df = clean(pd.concat(frames, ignore_index=True))
        path = root / 'consolidated' / f'UNIFIED_ALL_{interval}_{month.replace("-", "_")}.txt'
        write(df, path)
        if not read(path).equals(df):
            raise ValueError(f'Validação de conteúdo falhou: {path}')
        actual += len(df)
    if actual != expected:
        raise ValueError(f'Validação de contagem falhou: {actual} != {expected}')
    # O legado tem timeframe ambíguo. Preserva integralmente em backup externo ao Git.
    backup = Path('migration_backup')
    for path in root.glob('UNIFIED_ALL_*_consolidated.txt'):
        backup.mkdir(exist_ok=True)
        target = backup / path.name
        shutil.copy2(path, target)
        if path.stat().st_size != target.stat().st_size:
            raise ValueError(f'Backup incompleto: {path}')
        # Somente consolidados antigos são retirados da estrutura ativa.
        if path.name.endswith('_consolidated.txt'):
            path.unlink()
    (root / 'coverage.json').write_text(json.dumps(coverage, indent=2), encoding='utf-8')
    print(f'Migração validada: {actual} registros em {len(groups)} arquivos mensais')

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--interval', choices=INTERVALS, default='5m')
    parser.add_argument('--tickers', nargs='+')
    parser.add_argument('--data-dir', default='data/intraday')
    parser.add_argument('--migrate-only', action='store_true')
    args = parser.parse_args()
    root = Path(args.data_dir)
    root.mkdir(parents=True, exist_ok=True)
    if args.migrate_only:
        rebuild(root)
        return 0
    selected = tickers(args.tickers)
    if not selected or any(not re.fullmatch(r'[A-Z0-9]+', t) for t in selected):
        raise ValueError('Lista de tickers inválida')
    if list(root.glob('UNIFIED_ALL_*_consolidated.txt')):
        rebuild(root)
    stamp = now().strftime('%Y%m%d')
    results = {'timestamp': now().isoformat(), 'interval': args.interval, 'total_tickers': len(selected), 'success': [], 'failed': []}
    frames = []
    for ticker in selected:
        df = fetch(ticker, args.interval)
        if df is None:
            results['failed'].append(ticker)
        else:
            write(clean(df), root / f'{ticker}_{args.interval}_{stamp}.txt')
            merge(root / f'{ticker}_{args.interval}_consolidated.txt', df)
            frames.append(df)
            results['success'].append({'ticker': ticker, 'records': len(df), 'first': df.Date.min(), 'last': df.Date.max()})
        time.sleep(2)
    if frames:
        unified = clean(pd.concat(frames, ignore_index=True))
        for month, part in unified.groupby(unified.Date.str[:7]):
            merge(root / 'consolidated' / f'UNIFIED_ALL_{args.interval}_{month.replace("-", "_")}.txt', part)
        coverage = []
        for path in sorted(root.glob('*_consolidated.txt')):
            match = re.fullmatch(r'([A-Z0-9]+)_(1m|5m|15m|30m|1h)_consolidated.txt', path.name)
            if match:
                df = read(path)
                coverage.append(dict(ticker=match[1], interval=match[2], records=len(df), first=df.Date.min(), last=df.Date.max()))
        (root / 'coverage.json').write_text(json.dumps(coverage, indent=2), encoding='utf-8')
    (root / f'summary_{now():%Y%m%d_%H%M%S}.json').write_text(json.dumps(results, indent=2), encoding='utf-8')
    print(json.dumps(results, indent=2))
    if os.getenv('GITHUB_OUTPUT'):
        with open(os.environ['GITHUB_OUTPUT'], 'a') as f:
            f.write(f"success_count={len(results['success'])}\nfailed_count={len(results['failed'])}\n")
    return 0 if frames else 1

if __name__ == '__main__':
    raise SystemExit(main())

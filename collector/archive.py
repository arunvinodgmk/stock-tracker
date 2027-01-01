"""Keeps a permanent record of daily closing prices: archive/prices-<year>.csv

Usage: archive.py <data folder> <archive folder>
Adds every day that is not recorded yet, so a missed run is filled in by the next one.
A day is added once history.json was collected on a later day, when its closing price is final.
Days already recorded are never changed.
"""
import csv, datetime as dt, json, pathlib, sys

data, archive = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
h = json.loads((data / 'history.json').read_text(encoding='utf-8'))
ist = dt.timezone(dt.timedelta(hours=5, minutes=30))
collected_on = dt.datetime.fromisoformat(h['updated']).astimezone(ist).strftime('%Y-%m-%d')
archive.mkdir(exist_ok=True)

years = {}
for i, day in enumerate(h['dates']):
    if day >= collected_on:
        continue
    rows = [(day, s, r['close'][i - r['from']]) for s, r in sorted(h['shares'].items()) if i >= r['from']]
    years.setdefault(day[:4], []).extend(r for r in rows if r[2] is not None)

added = 0
for year, rows in years.items():
    path = archive / f'prices-{year}.csv'
    have = set()
    if path.exists():
        with path.open(encoding='utf-8', newline='') as f:
            have = {(r['date'], r['symbol']) for r in csv.DictReader(f)}
    new = [r for r in rows if (r[0], r[1]) not in have]
    if not new:
        continue
    fresh = not path.exists()
    with path.open('a', encoding='utf-8', newline='') as f:
        w = csv.writer(f, lineterminator='\n')
        if fresh:
            w.writerow(['date', 'symbol', 'close'])
        w.writerows(new)
    added += len(new)
print('archive: added', added, 'prices')

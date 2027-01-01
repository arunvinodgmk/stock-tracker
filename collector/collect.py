"""Collects share prices, 2-year history and news for the stock tracker.

Writes into the folder given as the first argument (kept between runs):
  quotes.json   latest price and 2-year high of every share
  history.json  daily closing prices for 2 years
  news/<symbol>.json  recent headlines
  metrics.json  figures behind the scorecard (trend, daily movement, dividends)
  sizes.json    number of shares of each company, to work out its market cap
Share symbols and names come from shares.json. No personal data is used here.
"""
import datetime as dt, email.utils, json, os, pathlib, re, statistics, sys, time
import urllib.error, urllib.parse, urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor

OUT = pathlib.Path(sys.argv[1])
SHARES = json.loads((pathlib.Path(__file__).parent / 'shares.json').read_text(encoding='utf-8'))
NOW = dt.datetime.now(dt.timezone.utc)
AGENTS = ['Mozilla/5.0', 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36']
failures = {}  # consecutive failures per site; a site that keeps refusing is skipped


def get(url, tries=3):
    site = urllib.parse.urlsplit(url).hostname
    err = 'skipped, site keeps refusing'
    for n in range(tries):
        if failures.get(site, 0) >= 12:
            break
        u = url.replace('query1.', 'query2.') if n % 2 else url
        try:
            req = urllib.request.Request(u, headers={'User-Agent': AGENTS[(n // 2) % 2], 'Accept': '*/*'})
            with urllib.request.urlopen(req, timeout=12) as r:
                body = r.read()
            failures[site] = 0
            return body
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            err = f'HTTP {e.code}'
        except Exception as e:
            err = repr(e)
        failures[site] = failures.get(site, 0) + 1
        time.sleep(1.5 * (n + 1))
    print('failed', url[:120], err, flush=True)
    return None


def load(name):
    try:
        return json.loads((OUT / name).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def store(name, data):
    path = OUT / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')


def age_hours(stamp):
    return (NOW - dt.datetime.fromisoformat(stamp)).total_seconds() / 3600 if stamp else 1e9


def day(ts):
    return dt.datetime.fromtimestamp(ts + 19800, dt.timezone.utc).strftime('%Y-%m-%d')


def metrics(row, drop):
    """Plain facts from past prices, volume and dividends. The scores are worked out in index.html."""
    days = sorted(row['closes'])
    c = [row['closes'][d] for d in days]
    mean = statistics.fmean
    m = {'days': len(c), 'first': days[0]}
    bars = row['bars'][-20:]
    if len(bars) >= 10:
        m['range'] = round(mean((h - l) / x * 100 for h, l, x, _ in bars), 2)     # average daily high-low, %
        m['turnover'] = round(mean(x * v for _, _, x, v in bars) / 1e7, 1)          # average traded value, Rs crore
        avg = mean(v for *_, v in bars)
        m['volume'] = round(bars[-1][3] / avg, 2) if avg else 0                     # last day against the average
    year = (NOW - dt.timedelta(days=365)).strftime('%Y-%m-%d')
    if len(c) >= 240 and not (drop and drop > year):
        last = c[-245:]
        m['avg50'], m['avg200'] = round(mean(c[-50:]), 2), round(mean(c[-200:]), 2)
        m['return1y'] = round((last[-1] / last[0] - 1) * 100, 1)
        marks = [last[-1 - 20 * i] for i in range(13) if 20 * i < len(last)][::-1]
        m['upMonths'] = sum(b > a for a, b in zip(marks, marks[1:]))
        m['volatility'] = round(statistics.stdev(b / a - 1 for a, b in zip(last, last[1:])) * 252 ** 0.5 * 100, 1)
    m['divs'] = row['divs']
    return m


def collect_history(old):
    """Daily closes, plus the highest traded price, for 2 years."""
    rows = {}

    def one(sym):
        raw = get(f'https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(sym)}?range=2y&interval=1d&events=div%7Csplit')
        try:
            r = json.loads(raw)['chart']['result'][0]
            q = r['indicators']['quote'][0]
            closes = {day(t): round(c, 2) for t, c in zip(r['timestamp'], q['close']) if c is not None}
            high = max([h for h in q['high'] if h is not None] + list(closes.values()))
            divs = sorted((day(d['date']), round(d['amount'], 4)) for d in (r.get('events') or {}).get('dividends', {}).values())
            splits = sorted((day(d['date']), d['numerator'] / d['denominator']) for d in (r.get('events') or {}).get('splits', {}).values())
            rows[sym] = {'splits': splits, 'closes': closes, 'high': round(high, 2), 'divs': divs,
                         'bars': [b for b in zip(q['high'], q['low'], q['close'], q['volume']) if None not in b and b[2]]}
        except (TypeError, KeyError, IndexError, ValueError):
            print('no history', sym)

    with ThreadPoolExecutor(4) as pool:
        list(pool.map(one, SHARES))
    print('history', len(rows), 'of', len(SHARES))
    if len(rows) < len(SHARES) * 0.5:
        print('too few histories, keeping the old file')
        return old
    dates = sorted({d for r in rows.values() for d in r['closes']})
    at = {d: i for i, d in enumerate(dates)}
    shares = {}
    for sym, r in rows.items():
        first = at[min(r['closes'])]
        shares[sym] = {'from': first, 'high': r['high'], 'close': [r['closes'].get(d) for d in dates[first:]]}
        # A very large one-day drop is often a split, bonus or demerger, not a real fall.
        days = sorted(r['closes'])
        for a, b in zip(days, days[1:]):
            if r['closes'][b] < r['closes'][a] * 0.77:
                shares[sym]['drop'] = b
    for sym, r in rows.items():
        if r['splits']:
            shares[sym]['splits'] = r['splits']
    store('metrics.json', {'updated': NOW.isoformat(timespec='seconds'),
                           'shares': {s: metrics(r, shares[s].get('drop')) for s, r in rows.items()}})
    return {'updated': NOW.isoformat(timespec='seconds'), 'dates': dates, 'shares': shares}


def collect_sizes(old, history):
    """Number of shares from each company's latest results, as [count, date]."""
    sizes, kinds = dict(old.get('shares', {})), ('quarterlyOrdinarySharesNumber', 'annualOrdinarySharesNumber')
    end = int(NOW.timestamp())

    def one(sym):
        s = urllib.parse.quote(sym)
        raw = get(f'https://query1.finance.yahoo.com/ws/fundamentals-timeseries/v1/finance/timeseries/{s}?symbol={s}'
                  f'&type={",".join(kinds)}&period1={end - 800 * 86400}&period2={end}')
        try:
            found = [(x['asOfDate'], x['reportedValue']['raw']) for r in json.loads(raw)['timeseries']['result']
                     for k in kinds for x in r.get(k) or [] if x and x['reportedValue']['raw'] > 0]
            when, count = max(found)
        except (TypeError, KeyError, ValueError):
            print('no share count', sym)
            return 0
        # Splits and bonus shares after that date
        for d, times in history.get('shares', {}).get(sym, {}).get('splits', []):
            if d > when:
                print('split after results', sym, d, times)
                count *= times
        sizes[sym] = [round(count), when]
        return 1

    with ThreadPoolExecutor(4) as pool:
        done = sum(pool.map(one, SHARES))
    # Known counts that Yahoo does not have yet. Used only until results from a later date arrive.
    known = json.loads((pathlib.Path(__file__).parent / 'share_counts.json').read_text(encoding='utf-8'))
    for sym, (count, when) in known.items():
        if sym not in sizes or sizes[sym][1] < when:
            sizes[sym] = [count, when]
    print('share counts', done, 'of', len(SHARES))
    if done > len(SHARES) / 2:
        store('sizes.json', {'updated': NOW.isoformat(timespec='seconds'), 'shares': sizes})


def collect_quotes(old, history):
    quotes = dict(old.get('quotes', {}))
    syms, fresh = list(SHARES), 0
    for i in range(0, len(syms), 20):
        part = ','.join(urllib.parse.quote(s) for s in syms[i:i + 20])
        raw = get(f'https://query1.finance.yahoo.com/v7/finance/spark?symbols={part}&range=1d&interval=1d')
        try:
            result = json.loads(raw)['spark']['result'] or []
        except (TypeError, KeyError, ValueError):
            continue
        for item in result:
            m = item['response'][0]['meta']
            price = m.get('regularMarketPrice')
            if not price:
                continue
            high = max(price, m.get('regularMarketDayHigh') or 0, history.get('shares', {}).get(item['symbol'], {}).get('high', 0),
                       m.get('fiftyTwoWeekHigh') or 0)
            quotes[item['symbol']] = {'price': round(price, 2), 'high': round(high, 2), 'time': m.get('regularMarketTime'),
                                      'change': round(m.get('regularMarketChangePercent') or 0, 2)}
            fresh += 1
        time.sleep(0.3)
    print('quotes', fresh, 'of', len(syms))
    return {'updated': NOW.isoformat(timespec='seconds') if fresh else old.get('updated'), 'quotes': quotes}


# Plain price pages are not news
JUNK = re.compile(r'(share|stock) price(\s*(today|live|target)?\s*($|[-,|:&(]|nse|bse|and news))|stock price (live|today)', re.I)


def collect_news():
    def one(pair):
        sym, name = pair
        clean = name.split('(')[0].strip()
        q = urllib.parse.quote(f'"{clean}" (shares OR NSE OR Nifty OR Sensex) when:30d')
        raw = get(f'https://news.google.com/rss/search?q={q}&hl=en-IN&gl=IN&ceid=IN:en', tries=2)
        items = []
        try:
            for it in ET.fromstring(raw).iter('item'):
                src = (it.findtext('source') or '').strip()
                title = (it.findtext('title') or '').strip()
                if src and title.endswith(' - ' + src):
                    title = title[:-len(src) - 3]
                if JUNK.search(title) or 'sport' in src.lower() or src.startswith('Google'):
                    continue
                when = email.utils.parsedate_to_datetime(it.findtext('pubDate'))
                items.append({'title': title, 'source': src, 'time': when.isoformat(), 'link': it.findtext('link')})
        except (TypeError, ValueError, ET.ParseError):
            return 0
        items.sort(key=lambda x: x['time'], reverse=True)
        store(f'news/{sym}.json', {'updated': NOW.isoformat(timespec='seconds'), 'items': items[:15]})
        return 1

    with ThreadPoolExecutor(3) as pool:
        done = sum(pool.map(one, SHARES.items()))
    print('news', done, 'of', len(SHARES))
    return done


state = load('state.json')
history = load('history.json')
FORMAT = 4  # raise this to rebuild the history and news files
if state.get('format') != FORMAT:
    history, state = {}, {'format': FORMAT, 'news': state.get('news')}
stale = age_hours(history.get('updated')) > 20 or (NOW.hour >= 10 and history.get('updated', '')[:13] < NOW.strftime('%Y-%m-%dT10'))
if stale or set(SHARES) - set(history.get('shares', {})) - set(state.get('missing', [])):
    history = collect_history(history)
    state['missing'] = sorted(set(SHARES) - set(history.get('shares', {})))
    store('history.json', history)
if age_hours(load('sizes.json').get('updated')) > 20 or set(SHARES) - set(load('sizes.json').get('shares', {})):
    collect_sizes(load('sizes.json'), history)
store('quotes.json', collect_quotes(load('quotes.json'), history))
if age_hours(state.get('news')) > 3.5 and collect_news() > len(SHARES) / 2:
    state['news'] = NOW.isoformat(timespec='seconds')
store('state.json', state)
if not load('quotes.json').get('quotes'):
    sys.exit('No prices were collected')

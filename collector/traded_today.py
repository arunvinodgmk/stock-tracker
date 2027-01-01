"""Exit code 0 if any share has a price from today (Indian time)."""
import json, sys, time
day = lambda ts: int((ts + 19800) // 86400)
times = [q.get('time') or 0 for q in json.load(open(sys.argv[1], encoding='utf-8'))['quotes'].values()]
sys.exit(0 if times and day(max(times)) == day(time.time()) else 1)

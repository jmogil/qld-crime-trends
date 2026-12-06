"""Record the QPS 'Persons Currently In Watchhouse Custody' snapshots.

QPS publishes the report as one PDF that it replaces twice a day, with snapshots taken at 6 am and
6 pm Brisbane time. This script downloads it, reads its tables, checks that the watch-house rows add up to the Queensland rows, and appends the
snapshot to data/watchhouse.csv unless that snapshot is already recorded. The PDF's extracted
text is kept in archive/watchhouse/ so the figures can be re-checked later. With --save-pdf DIR the
PDF itself is also copied into DIR, named by its snapshot (2026-12-07_0600.pdf), whether or not the
snapshot is new; a PDF that cannot be read is kept as unparsed_<sha256 prefix>.pdf. The workflow
stores these as GitHub release files (one release per year).

The source column says where a snapshot came from: qps_daily (collected on the day by this script) or
internet_archive (an earlier copy of the PDF recovered from the Wayback Machine; kept in the CSV, not
shown on the tab).

Usage: python build_watchhouse.py [--pdf FILE] [--source qps_daily|internet_archive] [--csv data/watchhouse.csv] [--archive archive/watchhouse] [--save-pdf DIR]
Exit codes: 0 = new snapshot added, 3 = snapshot already recorded, 1 = download, parse or check failed.
"""
import argparse, csv, datetime as dt, hashlib, os, re, shutil, subprocess, sys, tempfile, urllib.request

URL = 'https://open-crime-data.s3.ap-southeast-2.amazonaws.com/Crime%20Statistics/Persons%20Currently%20In%20Watchhouse%20Custody.pdf'
STATE = 'Queensland (all watch-houses)'
COLS = ['snapshot_date', 'snapshot_time', 'watch_house', 'age_group', 'in_custody', 'male', 'female', 'sex_other',
        'first_nations', 'non_indigenous', 'first_nations_status_other', 'days_0_2', 'days_3_7', 'days_over_7', 'longest_days', 'source']
ROW = re.compile(r'^(\S.*?)?\s+(Adult|Child)\s+((?:\d+\s+){10}\d+)\s*$')
WHEN = re.compile(r'\b(?:Mon|Tues|Wednes|Thurs|Fri|Satur|Sun)day (\d{2} \w+ \d{4}) (\d{2}:\d{2})\b')


def fetch(path):
    req = urllib.request.Request(URL, headers={'User-Agent': 'qld-crime-trends dashboard (github.com/jmogil/qld-crime-trends)'})
    with urllib.request.urlopen(req, timeout=60) as r, open(path, 'wb') as f:
        f.write(r.read())


def parse(text):
    m = WHEN.search(text)
    if not m:
        raise ValueError('snapshot date and time not found')
    day = dt.datetime.strptime(m.group(1), '%d %B %Y').date()
    rows, current = [], None
    for line in text.splitlines():
        r = ROW.match(line)
        if not r:
            continue
        name = (r.group(1) or '').strip() or current  # a Child row under an Adult row leaves the name blank
        if not name:
            raise ValueError('row without a watch-house name: ' + line.strip())
        current = name
        rows.append([STATE if name == 'Queensland' else name, r.group(2)] + [int(x) for x in r.group(3).split()])
    if not rows:
        raise ValueError('no table rows found')
    return day, m.group(2), rows


def check(rows):
    """Watch-house rows must add up to the Queensland rows for custody, sex and First Nations status;
    that is what shows the columns were read correctly. Within a row a breakdown may fall short of the
    total (someone not recorded) but never exceed it. The days-in-custody split is not compared with
    the Queensland row: QPS's statewide split differs from the sum of the watch-house rows (see README)."""
    state = {r[1]: r for r in rows if r[0] == STATE}
    houses = [r for r in rows if r[0] != STATE]
    if not state or not houses:
        raise ValueError('missing Queensland or watch-house rows')
    seen = set()
    for r in houses:
        if (r[0], r[1]) in seen:
            raise ValueError(f'duplicate row: {r[0]} {r[1]}')
        seen.add((r[0], r[1]))
        for what, part in (('sex', r[3] + r[4] + r[5]), ('First Nations status', r[6] + r[7] + r[8]), ('days in custody', r[9] + r[10] + r[11])):
            if part > r[2]:
                raise ValueError(f'{what} adds to more than the total: {r}')
            if part < r[2]:  # QPS sometimes leaves a person out of a breakdown (e.g. November 2024); kept as published
                print(f'Note: {r[0]} {r[1]}: {what} adds to {part} of {r[2]} (as published).')
    for g, s in state.items():
        sums = [sum(r[i] for r in houses if r[1] == g) for i in range(2, 9)]
        if sums != s[2:9]:
            raise ValueError(f'{g} rows sum to {sums}, Queensland row says {s[2:9]}')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--pdf', help='use this PDF instead of downloading')
    ap.add_argument('--source', default='qps_daily', choices=['qps_daily', 'internet_archive'])
    ap.add_argument('--csv', default='data/watchhouse.csv')
    ap.add_argument('--archive', default='archive/watchhouse')
    ap.add_argument('--save-pdf', metavar='DIR', help='also copy the PDF into DIR, named by its snapshot')
    a = ap.parse_args()
    tag = '' if a.source == 'qps_daily' else '_internet-archive'

    def keep(pdf, name):
        if a.save_pdf:
            os.makedirs(a.save_pdf, exist_ok=True)
            shutil.copyfile(pdf, os.path.join(a.save_pdf, name))

    with tempfile.TemporaryDirectory() as tmp:
        pdf = a.pdf or os.path.join(tmp, 'watchhouse.pdf')
        if not a.pdf:
            fetch(pdf)
        try:
            text = subprocess.run(['pdftotext', '-layout', pdf, '-'], check=True, capture_output=True, text=True).stdout
            day, hhmm, rows = parse(text)
        except Exception:
            with open(pdf, 'rb') as f:
                keep(pdf, f'unparsed_{hashlib.sha256(f.read()).hexdigest()[:12]}.pdf')
            raise
        keep(pdf, f'{day.isoformat()}_{hhmm.replace(":", "")}{tag}.pdf')
    check(rows)
    old = []
    if os.path.exists(a.csv):
        with open(a.csv, newline='') as f:
            old = [dict(r, source=r.get('source') or 'qps_daily') for r in csv.DictReader(f)]  # files from before the source column
    if (day.isoformat(), hhmm) in {(r['snapshot_date'], r['snapshot_time']) for r in old}:
        print(f'Snapshot {day} {hhmm} is already recorded.')
        return 3
    new = [dict(zip(COLS, [day.isoformat(), hhmm] + r + [a.source])) for r in rows]
    allrows = sorted(old + new, key=lambda r: (r['snapshot_date'], r['snapshot_time'], r['watch_house'] != STATE, r['watch_house'], r['age_group']))
    os.makedirs(os.path.dirname(a.csv) or '.', exist_ok=True)
    with open(a.csv, 'w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=COLS, lineterminator='\n')
        w.writeheader()
        w.writerows(allrows)
    folder = os.path.join(a.archive, str(day.year))
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, f'{day.isoformat()}_{hhmm.replace(":", "")}{tag}.txt'), 'w') as f:
        f.write(text)
    total = sum(r[2] for r in rows if r[0] == STATE)
    print(f'Added snapshot {day} {hhmm} ({a.source}): {total} people in custody, {len(rows) - 2} watch-house rows.')
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except Exception as e:  # noqa: BLE001 - report any failure as a failed run
        print('Watch-house update failed:', e, file=sys.stderr)
        sys.exit(1)

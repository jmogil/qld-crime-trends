#!/usr/bin/env python3
"""Forecasts for the dashboard's Forecasts tab: writes data/forecast.json.

Runs after build_data.py in the monthly refresh. For each QPS offence category it forecasts the
Queensland offence rate per 100,000 (monthly, and as a rolling 12-month total) as far ahead as
back-testing supports, from one year up to five, with 95% prediction intervals.

Method (the tab's "How the forecasts are made" section describes it for readers):

1. Series. Statewide monthly count / ABS estimated resident population x 100,000, from data/o/*.json
   and data/pop.json. The newest PROVISIONAL months are left out of everything below, because QPS
   revises recent months upward as late reports are recorded.
2. Which offences. At least MIN_MONTH offences a month on average over the last 36 months, no month
   with none in the last CLEAN_YEARS years, and no month with none anywhere in the fitted history
   (the model works on the log scale).
3. Model. ETS(A,Ad,A) (additive errors, additive damped trend, additive 12-month seasonality) fitted
   by maximum likelihood with statsmodels to the log of the monthly rate. The forecast is the
   back-transformed mean of the log forecast (a median); the rolling 12-month forecast is the sum
   of 12 monthly values, observed months included where the window reaches back before the forecast.
4. Back-testing. The model is refitted at every June and December from December 2009 (training data
   ending there), forecasting up to 60 months ahead, and compared with what was later recorded and
   with a benchmark that repeats the last 12 months.
5. Intervals. For each offence and horizon, the root mean square of the back-test log errors
   (smoothed over horizons and kept non-decreasing); the 95% interval is forecast x exp(+/-1.96 RMS).
   The leave-one-origin-out coverage of these intervals is reported. The model's own simulated
   intervals are also back-tested, for the method note only.
6. Horizon. The longest of 12, 24, 36 or 60 months at which, at that and every shorter horizon, the
   offence's back-test forecasts of the 12-month rate had a lower mean absolute percentage error than
   the benchmark, and the 95% interval for the 12-month rate has upper / lower <= WIDTH_MAX. Offences
   that fail at 12 months are listed as not forecast.

Usage: python build_forecast.py [--data data] [--out data/forecast.json] [--workers N]
Needs numpy, pandas and statsmodels. Exit code 0 on success, 1 on failure (the old file is kept).
"""
import argparse, datetime as dt, json, multiprocessing as mp, os, sys, time, warnings
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

MIN_MONTH = 50          # offences a month, average over the last 36 months
CLEAN_YEARS = 10        # no month with none recorded in the last 10 years
PROVISIONAL = 2         # newest months left out: QPS revises them upward later
WIDTH_MAX = 2.0         # the 95% interval for the 12-month rate: upper end at most twice the lower
HORIZONS = (12, 24, 36, 60)
FIRST_ORIGIN = 108      # first back-test uses data to December 2009 (month index 108 is January 2010)
MAX_H = 60
SIMS = 1000             # simulated futures per back-test, used only for the model-interval check
Z = 1.959964

# set in main() before the worker pool forks
LOGR, NF, DIDX = {}, 0, None


def rle(a, n):
    out = []
    for i in range(0, len(a), 2):
        out += [a[i]] * a[i + 1]
    return np.array(out[:n], float)


def ets(y, index):
    from statsmodels.tsa.exponential_smoothing.ets import ETSModel
    # statsmodels needs a dated series: with a bare array its prediction intervals fail
    return ETSModel(pd.Series(y, index=index), error='add', trend='add', damped_trend=True,
                    seasonal='add', seasonal_periods=12).fit(disp=False)


def backtest_one(args):
    """One offence, one origin: monthly log forecasts and simulated 12-month intervals."""
    o, T = args
    warnings.filterwarnings('ignore')
    y = LOGR[o]
    H = min(MAX_H, NF - T)
    try:
        m = ets(y[:T], DIDX[:T])
        f = m.get_prediction(start=T, end=T + H - 1).summary_frame(alpha=0.05)['mean'].values
        sim = np.exp(np.asarray(m.simulate(nsimulations=H, repetitions=SIMS, anchor='end',
                                           rng=np.random.default_rng(T * 1000 + o))))
    except Exception:
        return [], []
    rows = [(o, T, h, y[T + h - 1], f[h - 1]) for h in range(1, H + 1)]
    ann = []
    naive = np.exp(y[T - 12:T]).sum()
    for K in HORIZONS:
        if K <= H:
            s = sim[K - 12:K].sum(axis=0)
            ann.append((o, T, K, np.exp(y[T + K - 12:T + K]).sum(), naive,
                        np.quantile(s, .025), np.quantile(s, .975)))
    return rows, ann


def rolling(f, obs, H):
    """Rolling 12-month sums of monthly forecasts f[0..H-1], with the 11 observed months before them."""
    return np.array([f[max(0, h - 11):h + 1].sum() + (obs[h:].sum() if h < 11 else 0.0) for h in range(H)])


def smooth(s):
    return np.maximum.accumulate(pd.Series(s).rolling(5, center=True, min_periods=1).mean().values)


def main():
    global LOGR, NF, DIDX
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--data', default='data')
    ap.add_argument('--out', default=None)
    ap.add_argument('--workers', type=int, default=os.cpu_count() or 1)
    a = ap.parse_args()
    out = a.out or os.path.join(a.data, 'forecast.json')
    warnings.filterwarnings('ignore')
    import statsmodels
    t0 = time.time()

    meta = json.load(open(os.path.join(a.data, 'meta.json')))
    pop = json.load(open(os.path.join(a.data, 'pop.json')))
    N, Y0 = meta['months'], meta['start_year']
    QPOP = rle(pop['q'], N)
    idx = pd.period_range(f'{Y0}-01', periods=N, freq='M')
    DIDX = pd.date_range(f'{Y0}-01-01', periods=N + MAX_H, freq='MS')
    NF = N - PROVISIONAL
    t_fit = NF - 1

    cnt = {}
    for o in meta['offences']:
        s = json.load(open(os.path.join(a.data, 'o', f"{o['id']}.json")))['q']
        cnt[o['id']] = np.array([float(x) if x else 0.0 for x in s.split(',')])
    C = pd.DataFrame(cnt)
    name = {o['id']: o['name'] for o in meta['offences']}

    keep = [o for o in C.columns if C[o].iloc[-36:].mean() >= MIN_MONTH and (C[o].iloc[-12 * CLEAN_YEARS:] > 0).all()]
    few = [int(o) for o in C.columns if o not in keep]
    gaps = [int(o) for o in keep if (C[o].iloc[:NF] <= 0).any()]
    fitted = [o for o in keep if o not in gaps]
    LOGR = {o: np.log(C[o].values / QPOP * 1e5) for o in fitted}
    origins = [T for T in range(FIRST_ORIGIN, NF - 11) if T % 6 == 0]
    print(f'{len(fitted)} offences to model ({len(few)} too rare, {len(gaps)} with empty months); '
          f'data to {idx[N - 1]}, fitted to {idx[t_fit]}; {len(origins)} back-test origins, {args_workers(a)} workers')

    # ---- back-test
    jobs = [(o, T) for o in fitted for T in origins]
    with mp.get_context('fork').Pool(args_workers(a)) as pool:
        res = list(pool.imap_unordered(backtest_one, jobs, chunksize=8))
    BT = pd.DataFrame([r for x, _ in res for r in x], columns=['o', 'T', 'h', 'y', 'f'])
    AN = pd.DataFrame([r for _, x in res for r in x], columns=['o', 'T', 'K', 'act', 'naive', 'slo', 'shi'])
    failed = len(jobs) - BT.groupby(['o', 'T']).ngroups
    print(f'back-test: {len(jobs)} fits, {failed} failed, {(time.time() - t0) / 60:.1f} min')

    recs = []
    for (o, T), g in BT.sort_values(['o', 'T', 'h']).groupby(['o', 'T']):
        y = LOGR[o]; f = np.exp(g.f.values); act = np.exp(g.y.values); obs = np.exp(y[T - 11:T])
        rf, ra = rolling(f, obs, len(f)), rolling(act, obs, len(f))
        for h in range(1, len(f) + 1):
            recs.append((o, T, h, np.log(act[h - 1] / f[h - 1]), np.log(ra[h - 1] / rf[h - 1])))
    E = pd.DataFrame(recs, columns=['o', 'T', 'h', 'em', 'er'])
    g = E.groupby(['o', 'h'])
    n = g.er.transform('size'); ss = g.er.transform(lambda e: (e ** 2).sum())
    E['sloo'] = np.sqrt((ss - E.er ** 2) / (n - 1))
    cover_loo = float((np.abs(E.er) <= Z * E.sloo).mean())
    S_M, S_R = {}, {}
    for o, d in E.groupby('o'):
        r = d.groupby('h')[['em', 'er']].apply(lambda x: np.sqrt((x ** 2).mean()))
        sm, sr = smooth(r.em.values), smooth(r.er.values)
        S_M[o] = np.concatenate([sm, np.full(MAX_H - len(sm), sm[-1])])
        S_R[o] = np.concatenate([sr, np.full(MAX_H - len(sr), sr[-1])])

    ER = E[E.h.isin(HORIZONS)].merge(AN.rename(columns={'K': 'h'}), on=['o', 'T', 'h'])
    ER['ape_m'] = np.abs(np.exp(-ER.er) - 1) * 100
    ER['ape_n'] = np.abs(ER.naive / ER.act - 1) * 100
    ER['inside'] = np.abs(ER.er) <= Z * ER.sloo
    PS = ER.groupby(['o', 'h']).agg(n=('T', 'size'), mape_m=('ape_m', 'mean'), mape_n=('ape_n', 'mean'), cover=('inside', 'mean'))
    AN['inside'] = (AN.act >= AN.slo) & (AN.act <= AN.shi)

    # ---- final forecasts
    series, noskill, hcount = {}, [], {}
    for o in fitted:
        y = LOGR[o][:NF]
        try:
            m = ets(y, DIDX[:NF])
            f = np.exp(m.get_prediction(start=NF, end=NF + MAX_H - 1).summary_frame(alpha=0.05)['mean'].values)
        except Exception as e:
            print(f'  final fit failed for {name[o]}: {e}')
            noskill.append([int(o), 'fit']); continue
        rf = rolling(f, np.exp(y[-11:]), MAX_H)
        sm, sr = S_M[o], S_R[o]
        H, stop = 0, None
        for K in HORIZONS:
            skill = (o, K) in PS.index and PS.loc[(o, K), 'mape_m'] < PS.loc[(o, K), 'mape_n']
            tight = np.exp(2 * Z * sr[K - 1]) <= WIDTH_MAX
            if skill and tight:
                H = K
            else:
                stop = [K, 'skill' if not skill else 'width']; break
        if not H:
            noskill.append([int(o), stop[1]]); continue
        hcount[H] = hcount.get(H, 0) + 1
        r2 = lambda v: [round(float(x), 2) for x in v[:H]]
        acc = {int(K): [round(float(r.mape_m), 1), round(float(r.mape_n), 1), int(round(r.cover * 100)), int(r.n)]
               for (oo, K), r in PS.loc[[o]].iterrows()}
        series[str(int(o))] = dict(H=H, med=r2(f), lo=r2(f * np.exp(-Z * sm)), hi=r2(f * np.exp(Z * sm)),
                                   rmed=r2(rf), rlo=r2(rf * np.exp(-Z * sr)), rhi=r2(rf * np.exp(Z * sr)), acc=acc, stop=stop)

    # how far the provisional months sit below the year-on-year change of months 7 to 12 back
    prov = {}
    for lag in range(1, PROVISIONAL + 1):
        t = N - lag; d = []
        for o in fitted:
            v = C[o].values / QPOP
            base = np.mean([v[s] / v[s - 12] for s in range(N - 12, N - 6)])
            d.append(v[t] / v[t - 12] / base - 1)
        prov[str(idx[t])] = round(float(-np.median(d) * 100), 1)

    F = dict(made=dt.datetime.now(ZoneInfo('Australia/Brisbane')).date().isoformat(), t_last=int(N - 1), t_fit=int(t_fit),
             series=series, excluded=dict(few=few, gaps=gaps, noskill=noskill),
             stats=dict(n_origins=len(origins), origin_first=str(idx[origins[0] - 1]), origin_last=str(idx[origins[-1] - 1]),
                        cover_loo=round(cover_loo * 100, 1), n_fitted=len(fitted), n_shown=len(series),
                        horizons={int(k): v for k, v in sorted(hcount.items())}, statsmodels=statsmodels.__version__,
                        prov_below=prov,
                        model_cover={int(K): round(float(g.inside.mean() * 100), 1) for K, g in AN.groupby('K')},
                        skill_pooled={int(K): [round(float(g.ape_m.mean()), 1), round(float(g.ape_n.mean()), 1)] for K, g in ER.groupby('h')},
                        min_month=MIN_MONTH, clean_years=CLEAN_YEARS, width_max=WIDTH_MAX if WIDTH_MAX % 1 else int(WIDTH_MAX)))
    if not series:
        raise RuntimeError('no offence passed the tests; forecast.json not written')
    tmp = out + '.tmp'
    with open(tmp, 'w') as fh:
        json.dump(F, fh, separators=(',', ':'))
    os.replace(tmp, out)
    print(f"wrote {out}: {len(series)} offences forecast {F['stats']['horizons']}, {len(noskill)} failed the tests; "
          f"interval coverage (leave one out) {F['stats']['cover_loo']}%; {(time.time() - t0) / 60:.1f} min")
    return 0


def args_workers(a):
    return max(1, min(a.workers, os.cpu_count() or 1))


if __name__ == '__main__':
    try:
        sys.exit(main())
    except Exception as e:
        print(f'Forecasts failed: {e}', file=sys.stderr)
        sys.exit(1)

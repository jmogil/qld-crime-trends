<img src="assets/readme-banner.svg" width="100%" alt="Queensland crime trends: offences, offenders, victims and custody, built from public QPS, ABS and AIHW data" />

An interactive dashboard of reported offences, offenders and victims in Queensland, per 100,000
population, by crime type and location, with area disadvantage (ABS SEIFA) and people in custody alongside. Built from publicly available
Queensland Police Service (QPS), Australian Bureau of Statistics (ABS) and Australian Institute of Health and Welfare (AIHW) data sets.

Views: Trends (offence rate; adult and juvenile offender and victim rates, by sex), Biggest changes, Forecasts
(offence rates one to five years ahead, with 95% prediction intervals), Map
(rates or SEIFA disadvantage), Funnel plot (areas against the Queensland rate), Offence mix, Disadvantage
(rates against SEIFA), Victims (QPS monthly by place; ABS annual detail), Custody (adults in prison and young people in detention,
by sex and Indigenous status), Watch-house data (QPS watch-house custody snapshots at 6 am and 6 pm,
collected automatically), and About the data (sources and method).

## How this repository works

- `index.html` and `data/` are the whole site. There is no server-side code.
- `.github/workflows/refresh-and-deploy.yml` publishes the site to GitHub Pages on every push to `main`.
  On the 20th of each month it also downloads the latest QPS files (eight offence and offender CSVs and two
  victim workbooks), rebuilds `data/`, rebuilds the forecasts (`build_forecast.py`), commits the result
  and publishes. It can be run by hand from the Actions tab (Run workflow).
- `build_data.py` turns the source files into `data/`. `source-files/` holds the inputs that change rarely:
  two ABS population workbooks and the two boundary files.
- `refresh_report.md` summarises the latest month after each refresh.

One-time setup after the first push: Settings > Pages > Build and deployment > Source: GitHub Actions.

Each monthly refresh adds a commit of the rebuilt data (a few megabytes compressed), so the repository
grows slowly over time.

## Updating the ABS files (about once a year)

When ABS releases new population estimates, replace the two workbooks in `source-files/`:

- `3101053.xlsx`: National, state and territory population, Table 53 (ERP by single year of age, Queensland)
- `32350DS0006_*.xlsx`: Regional population by age and sex (ERP by age and sex, LGAs, 2001 onwards)

Until then, offender-rate denominators for months after the latest 30 June estimate are extrapolated.

## The Victims tab (about once a year)

The Victims tab reads `data/victims.json`, which is built from the ABS release Recorded Crime – Victims.
It is not part of the monthly refresh, because ABS publishes it once a year and does not offer it through an API.

When ABS publishes a new release (https://www.abs.gov.au/statistics/people/crime-and-justice/recorded-crime-victims/latest-release):

1. Move `victims-source/current/2. Victims of crime, states and territories (Tables 9 to 16).xlsx`
   to `victims-source/earlier/victims_<its year>.xlsx` (for example `victims_2025.xlsx`). The age series from 2010 is assembled from one such file per year.
2. Download the new data cubes 2, 3 and 5 into `victims-source/current/`, keeping the ABS file names.
3. Make sure `source-files/3101053.xlsx` (Queensland population by age and sex) covers 30 June of the new year.
4. Run `python build_victims.py --victims victims-source --erp source-files/3101053.xlsx --out data/victims.json`
5. Commit and push. The build prints how closely its age-specific rates match those ABS publishes; it should be within about half a per cent.

## Area disadvantage (SEIFA, every five years)

`data/seifa.json` holds ABS SEIFA 2021 (all four indexes) for LGAs and police divisions. It is built by
`build_seifa.py` and is not part of the monthly refresh. Police division scores are population-weighted
averages of SA1 scores; the build checks the method by comparing LGA averages with the published LGA scores.
Its inputs are kept outside the repository because the SA1 boundary file is larger than GitHub allows:

    pip install pandas openpyxl shapely pyshp
    python build_seifa.py --raw <folder with the inputs> --meta data/meta.json --out data/seifa.json

Inputs: `SEIFA2021_LGA_Indexes.xlsx` and `SEIFA2021_SA1_Indexes.xlsx` (ABS SEIFA 2021 data cubes),
`SA1_2021_AUST_SHP_GDA2020.zip` (ABS SA1 boundaries), `LGA_2025_AUST_GDA2020.zip` and `QPS_DIVISIONS.zip`.
Rebuild when ABS publishes SEIFA from the 2026 Census, or if QPS division boundaries change.

## The Custody tab (about once a year)

`data/custody.json` holds Queensland adult prisoner numbers at 30 June from 2000 (ABS, Prisoners in Australia)
and young people in detention on an average night in each quarter from June 2021 (AIHW, Youth detention
population in Australia). It is built by `build_custody.py` from the files in `custody-source/` and is not part
of the monthly refresh. Before 2016, adult numbers by sex and Indigenous status are estimated from published
shares and rates; the build prints how well that method reproduces the published counts from 2016.

When ABS publishes a new Prisoners in Australia release
(https://www.abs.gov.au/statistics/people/crime-and-justice/prisoners-australia/latest-release):

1. Move `custody-source/current/abs_prisoner_characteristics_<year>.xlsx` to `custody-source/earlier/`
   (keep its name; older years drop out of each new ten-year table, so earlier releases are kept).
2. Save data cube 2 (Prisoner characteristics, States and territories, Tables 15–35) of the new release as
   `custody-source/current/abs_prisoner_characteristics_<new year>.xlsx`.

When AIHW publishes a new Youth detention population in Australia report, replace the supplementary tables in
`custody-source/aihw/`. Then run:

    python build_custody.py --current custody-source/current/abs_prisoner_characteristics_<year>.xlsx \
      --earlier custody-source/earlier --aihw custody-source/aihw/<file>.xlsx \
      --erp source-files/3101053.xlsx --out data/custody.json

Check the dates in the About text (the Custody section names the releases used) and commit.

## The Watch-house data tab (twice daily, automatic)

QPS publishes a PDF, Persons Currently In Watchhouse Custody
(https://open-crime-data.s3.ap-southeast-2.amazonaws.com/Crime%20Statistics/Persons%20Currently%20In%20Watchhouse%20Custody.pdf),
that QPS replaces twice a day, with snapshots taken at 6 am and 6 pm Brisbane time (QPS's answer to Question
on Notice 619 of 2025 describes the report as a snapshot in time at 6am and 6pm daily). `build_watchhouse.py`
downloads it, reads the
tables with `pdftotext -layout` (poppler-utils), checks that the watch-house rows add up to the Queensland rows
for custody, sex and First Nations status, and appends the snapshot to `data/watchhouse.csv`. The PDF's
extracted text is kept in `archive/watchhouse/YEAR/` (not published to the site) so a snapshot can be
re-checked. With `--save-pdf DIR` (as the workflow runs it) the PDF itself is copied into `DIR`, named by its
snapshot (`2026-12-07_0600.pdf`; an unreadable PDF becomes `unparsed_<sha256 prefix>.pdf`), and the workflow
uploads it to the GitHub release `watch-house-pdfs-<year>` unless that file is already there. Release files
sit outside the git history, so the repository stays small (GitHub allows up to 1,000 files per release; two
snapshots a day is about 730 a year). A snapshot already in the CSV is skipped (exit code 3); a download, parsing or checking failure
exits with code 1 and fails the workflow run (shown in red in the Actions tab; your GitHub notification
settings decide whether failed runs are emailed).

The workflow runs at 8:07 pm, 12:07 am and 3:37 am Brisbane time for the 6 pm snapshot, and at 6:07 am,
12:07 pm and 5:37 pm for the 6 am snapshot. GitHub often starts scheduled runs an hour or more late, and
sometimes drops them, so each PDF (up for about 12 hours) gets three chances; any one success records it.
The site is republished only when a new snapshot was committed.

The tab shows one count per day: the 6 pm snapshot, or the 6 am one when that day has no 6 pm snapshot (as
on the current day until the evening report appears, or if the evening collection failed). The headline
changes compare like with like (6 am with 6 am, 6 pm with 6 pm). The CSV keeps every snapshot. To record a
snapshot by hand: Actions > Refresh data and deploy > Run workflow, task `watchhouse`.

`data/watchhouse.csv` has one row per watch-house, age group (Adult, Child) and snapshot, plus the
Queensland rows (`Queensland (all watch-houses)`): snapshot_date, snapshot_time, watch_house, age_group,
in_custody, male, female, sex_other, first_nations, non_indigenous, first_nations_status_other, days_0_2,
days_3_7, days_over_7, longest_days, source. QPS lists only watch-houses holding someone. Its statewide split by days
in custody does not equal the sum of the watch-house rows (on 3 December 2026: 193 adults at 3 to 7 days
statewide, 221 summed across watch-houses); QPS does not explain why, so both are kept as published.

`source` is `qps_daily` for snapshots collected on the day, or `internet_archive` for three earlier copies of
the PDF recovered from the Wayback Machine on 4 December 2026 (29 November 2024 06:00, 15 May 2025 06:00 and
18 September 2025 18:00; the archive holds no other captures of this URL). Those three are kept in the CSV
only: the tab shows `qps_daily` snapshots. To add one by hand:
`python build_watchhouse.py --pdf FILE --source internet_archive`. Within a row, a breakdown may add to less
than the total when QPS left someone out (the November 2024 copy has three such people); it may never add to
more, and the watch-house rows must still add up to the Queensland rows.

GitHub disables scheduled workflows in a public repository after 60 days with no repository activity. The
snapshot commits count as activity, but if the PDF stops changing the schedule could lapse; re-enable it
from the Actions tab.

## The Forecasts tab (monthly, automatic)

`build_forecast.py` writes `data/forecast.json` after each monthly refresh (the workflow step *Rebuild the
forecasts*, about 3 to 6 minutes; it can also be run alone: Run workflow, task `forecast`). It needs numpy,
pandas and statsmodels (pinned to 0.15.0 in the workflow). If it fails, the refreshed data are still
published, the previous `forecast.json` is kept, and the run is flagged.

- **Series.** The Queensland monthly offence rate per 100,000 for each QPS category. The two newest months
  are left out, because QPS revises recent months upward as late reports are recorded (in the November 2026
  release, September and October 2026 sat a median 5.3% and 12.1% below the year-on-year change of the
  months before them, across the categories modelled).
- **Which categories.** At least 50 offences a month on average over the last three years, no month with
  none in the last ten years, and none at all in the fitted history (the model works on the log scale).
- **Model.** ETS(A,Ad,A): additive errors, damped additive trend, 12-month additive seasonality, fitted by
  maximum likelihood to the log of the monthly rate (statsmodels `ETSModel`).
- **Back-tests.** Refitted at every June and December from December 2009, forecasting up to 60 months
  ahead, against a benchmark that repeats the last 12 months.
- **Intervals.** 95% prediction intervals from each category's own back-test errors at each horizon:
  forecast × exp(±1.96 × root mean square log error), smoothed over horizons. The script prints and stores
  their leave-one-origin-out coverage (94.2% in the first run). The model's own intervals were too narrow.
- **Horizon.** The longest of 1, 2, 3 or 5 years at which, there and at every shorter horizon, the back-test
  forecasts of the 12-month rate beat the benchmark on mean absolute percentage error and the 95% interval's
  upper end is no more than twice its lower end. Categories that fail at one year are listed on the tab as
  not forecast.

The constants at the top of `build_forecast.py` (`MIN_MONTH`, `CLEAN_YEARS`, `PROVISIONAL`, `WIDTH_MAX`) hold
these rules.

## Running it yourself

    pip install pandas numpy openpyxl
    mkdir -p raw && cp source-files/* raw/
    python build_data.py --raw raw --out data --download-qps --report refresh_report.md
    python -m http.server 8000      # then open http://localhost:8000

Add `--tidy tidy` to also write long-format analysis files (gzipped CSV): offences by location, offence
and month for Queensland, LGAs and police divisions, offenders by age group and sex for Queensland
and LGAs, and victims (all victims, and by age group and sex for offences against the person) for
Queensland and LGAs. They are too large to keep in the repository.

## Sources

- Queensland Police Service, Maps and statistics: https://www.police.qld.gov.au/maps-and-statistics
- ABS, National, state and territory population: https://www.abs.gov.au/statistics/people/population/national-state-and-territory-population/latest-release
- ABS, Regional population by age and sex: https://www.abs.gov.au/statistics/people/population/regional-population-age-and-sex/latest-release
- ABS, ASGS Edition 3 digital boundary files (LGA 2025, SA1 2021)
- ABS, Socio-Economic Indexes for Areas (SEIFA), 2021: https://www.abs.gov.au/statistics/people/people-and-communities/socio-economic-indexes-areas-seifa-australia/latest-release
- ABS, Recorded Crime – Victims: https://www.abs.gov.au/statistics/people/crime-and-justice/recorded-crime-victims/latest-release
- ABS, Prisoners in Australia (2010, 2015 and 2025 releases): https://www.abs.gov.au/statistics/people/crime-and-justice/prisoners-australia/latest-release
- AIHW, Youth detention population in Australia 2025: https://www.aihw.gov.au/reports/youth-justice/youth-detention-population-in-australia-2025/contents/trends-in-sentenced-and-unsentenced-detention
- Spearman confidence intervals: Bonett DG, Wright TA (2000). Sample size requirements for estimating
  Pearson, Kendall and Spearman correlations. Psychometrika. https://doi.org/10.1007/BF02294183
- Funnel plot method: Spiegelhalter DJ (2005). Funnel plots for comparing institutional performance.
  Statistics in Medicine. https://doi.org/10.1002/sim.1970

## Disclaimer

This dashboard is an independent analysis by James Ogilvie. It is not produced, checked or endorsed by the
Queensland Police Service, the Australian Bureau of Statistics or the Australian Institute of Health and Welfare,
and any errors in processing, analysis or presentation are mine, not theirs. Figures are provided as is, without
warranty, and may differ from official publications because agencies revise their data and because of the methods
used here. For official statistics, use the agencies' own releases.

The site summarises crime recorded by police in the past, for general information. It is not updated in real time
and is not for operational use. To report a crime: call Triple Zero (000) if a crime is happening now or a life is
threatened; contact Policelink on 131 444 (24 hours, 7 days) or online for non-urgent matters; or contact Crime
Stoppers on 1800 333 000 to report anonymously (https://www.police.qld.gov.au/contact-us).

## Data attribution

The source data are used under Creative Commons Attribution licences. Their publishers have not reviewed or
endorsed this work.

- Contains data from the Queensland Police Service, published on the Queensland Government open data portal
  (https://www.data.qld.gov.au/organization/police) and QPS Maps and statistics (https://www.police.qld.gov.au/maps-and-statistics).
- Based on Australian Bureau of Statistics data (https://www.abs.gov.au/website-privacy-copyright-and-disclaimer).
- Based on Australian Institute of Health and Welfare material (https://www.aihw.gov.au/copyright).

The Map tab's basemap is © OpenStreetMap contributors (https://www.openstreetmap.org/copyright), available under
the Open Database Licence. The map is drawn with Leaflet 1.9.4 (https://leafletjs.com), included in
`vendor/leaflet-1.9.4/` under its BSD 2-Clause licence.

## Licence

© 2026 James Ogilvie.

- Content (the text, charts and derived data, including `data/`): Creative Commons Attribution 4.0 International
  (CC BY 4.0); see [LICENSE](LICENSE). You may share and adapt it for any purpose, provided you give credit, link
  to the licence and indicate what you changed.
- Code (the scripts and styles in `index.html`, the `build_*.py` scripts and the workflow files): MIT; see
  [LICENSE-CODE](LICENSE-CODE).
- Agency files kept in `source-files/`, `victims-source/` and `custody-source/` remain under their publishers'
  licences.

Suggested citation: Ogilvie, J. (2026). *Queensland crime trends* [Interactive dashboard].
https://jmogil.github.io/qld-crime-trends/

## Comments and corrections

If you spot an error, please [open an issue](https://github.com/jmogil/qld-crime-trends/issues) so it can be
tracked and fixed. For other comments and enquiries, email j.ogilvie.psychology@gmail.com.

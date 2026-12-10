# Implementation plan – "Személyes pénzügyi elemző" BI system

## Context
This is the optional BI homework (BME AUT, 2026 ősz). The approved spec (`../Fehér Anna - … specifikáció.pdf`) defines:
- **Sources:** transaction CSV, KSH CPI CSV and the MNB exchange-rate web service.
- **Layers:** landing → raw → stage → dwh (star schema) → mart, in PostgreSQL.
- **ETL jobs:** six of them.
- **Reports:** three Power BI reports (overview, spending analysis, planning/forecast).
- **Tests:** unit tests for CSV/XML parsing, plus data-quality and freshness tests.
- **Stack:** Python, dbt, PostgreSQL, Power BI Desktop.

The repo `finance-bi-project/` is empty. Nothing is installed except Python 3.13 and `uv`.

To aim for the *megajánlott jegy* level, the plan targets these grading criteria:
- several sources handled together;
- a complex ETL process;
- real conclusions drawn from the data;
- drill-down and dynamic filtering in the reports.

### Decisions taken (confirmed with the user)
- **Postgres** runs in **Docker Compose**.
- **Orchestration** uses **Dagster**. It provides the scheduling the template asks for, with schedules, a sensor and lineage.
- **Forecast** is **hybrid**: a dbt SQL run-rate forecast plus a Python statsmodels model, compared against each other and backtested.
- **Transaction data: real + synthetic.**
  - **Real user (the author):**
    - an **Erste** export, which has only HUF rows;
    - a **Revolut** export.
  - **Synthetic users:** 2–3 generated users, written in the **same two real formats** (Erste and Revolut), so the whole pipeline is uniform.
  - **Why not a public dataset:** the Kaggle candidates are [Digital Wallet](https://baselight.app/u/kaggle/dataset/harunrai_digital_wallet_transactions), [IBM credit card](https://yawetse.github.io/data-protection-exploration/docs/examples/understanding-sample-datasets/credit-card-transactions), [Personal Budget](https://baselight.app/u/kaggle/dataset/ismetsemedov_personal_budget_transactions_dataset) and [priyamchoksi](https://baselight.app/u/kaggle/dataset/priyamchoksi_credit_card_transactions_dataset). All are US or INR based, have one currency and no account dimension, so none fits.
- **Core business problem (from real life).**
  - The author uses Erste and Revolut side by side and has no combined view of the two.
  - Money usually moves Erste → Revolut.
  - **The headline feature is a consolidated cross-bank view.** Transfers between the two banks are matched and removed, so spending is counted once, where it actually happens (mostly on Revolut).

### Findings from the real exports (`../csv/`, profiled 2026-12-10)

**Erste** (`erste_2023..2026.csv`, one file per year, 1,609 rows, 2023-01 → 2026-12)

*File format:*
- UTF-16 LE, `,` delimiter, quoted, LF line endings.
- The export has **15 columns, not 27**:
  - `Felhasználónév` (actually the account name), `Számlaszám`, `Könyvelés dátuma`, `Összeg`, `Devizanem`;
  - `Partner név`, `Partner IBAN száma`, `Partner számlaszáma`, `Partner bankkódja` (always empty);
  - `Tranzakcióazonosító`, `Közlemény`, `Tranzakció dátuma és ideje`, `Kategória`, `Cím`, `Tranzakció típusa`.
- Dates are `YYYY.MM.DD` and `YYYY.MM.DD HH:MM:SS`. The transaction datetime is empty for fees and interest (98 rows), so fall back to the booking date.
- Amounts are whole HUF, signed, with a **non-breaking space (U+00A0)** as the thousands separator.
- Everything is in HUF, in one account.

*Gotchas:*
- **`Tranzakcióazonosító` is only filled for transfers (≈8%)**, so it can't be the key.
  - The key becomes hash(account, booking date, tx datetime, amount, partner, type) + an occurrence number.
  - There is 1 fully identical row. It is probably a genuine repeat purchase, so it is **not deduped blindly**.
- There are 20 `Tranzakció típusa` values (card payment, instant transfer, direct debit, ATM, several fee types, interest, reversal…). They map to the canonical types.
- There are 49 Erste categories (e.g. Élelmiszer, Éttermek és kávézók, Finanszírozás, Besorolatlan). These map to ~12 category groups with a seed.

*How money moves to Revolut:*
- **Erste → Revolut moves are *card payments*, not transfers.**
  - They have partner `Revolut**NNNN*`, category `Finanszírozás` and type `Bankkártya használat`.
  - There are 95 rows, all in 2025–26.
- **Revolut → Erste** moves are incoming `Átutalás` rows from the account owner's own name (2 rows).

**Revolut** (`revolut_2025-26.csv`, 703 rows, 2025-01 → 2026-12)

*File format:*
- The file is **double-encoded: UTF-8 bytes were decoded as Latin-1 and re-saved.**
  - The parser repairs it with `text.encode('latin-1').decode('utf-8')` when it detects `Ã` mojibake.
  - There is a unit test for this.
- The **Hungarian-language export** has the headers `Típus, Termék, Kezdés dátuma, Teljesítés dátuma, Leírás, Összeg, Díj, Pénznem, State, Egyenleg`.
- Datetimes are ISO, with no zero padding on the hour (`2025-01-10 9:05:01`).
- Amounts use a decimal point.

*Values:*
- Types: Kártyás fizetés 461, Átutalás 138, Feltöltés 94, Kártyás visszatérítés 5, Átváltás 4, Jutalom 1.
- Products: Folyószámla 689, Megtakarítások 14. The latter is the savings pocket, so moves into it are internal.
- State: ELVÉGEZVE 699, VISSZATÉRÍTVE 4. The reverted rows have no balance → exclude them.
- `Díj` is non-zero on 10 rows. It is booked as a separate fee amount.

*Currency:* the **combined HUF + EUR export** is `revolut_huf_eur_2025-26.csv`, with 718 rows.
- It **supersedes** `revolut_2025-26.csv`: its 703 HUF rows are identical to that file. Only the combined file goes into landing, and stage dedupe protects against both being loaded.
- **The EUR pocket** (15 rows, 2025-02 → 2026-09):
  - card payments (Amazon, Google Play);
  - a `Rev‑fizetés` (Booking.com). The type name contains a **non-breaking hyphen U+2011**, so it is normalised;
  - a refund;
  - 1 EUR top-up from Erste;
  - transfers;
  - a "Balance migration" ± pair, which nets to 0 → internal.
- **Exchanges.** There are 4 `Átváltás` pairs. Both legs (HUF and EUR) have the **identical timestamp**, so they pair exactly on (start datetime, type).
  - The fee is in the currency of one leg: `Díj` 0.62 EUR on one, 998.69 HUF on another.
  - The effective rates were ≈ 406.5, 401.1, 394.7 and 369.6 HUF/EUR → compared with MNB in `mart_fx_cost`.
- The EUR volume is real but small. The synthetic users add more EUR/GBP activity so the MNB conversion and the FX analysis have mass.

**Erste ↔ Revolut matching (tested on the real data)**
- The rule:
  - Erste card payment to `Revolut**…*` ↔ Revolut `Feltöltés`;
  - same currency: |amount difference| ≤ 1 HUF, because Erste rounds and Revolut keeps fillér;
  - **cross-currency** (an EUR-pocket top-up paid by an HUF Erste card): Revolut amount × MNB rate within ±5% of the Erste HUF amount;
  - Revolut start time within −1 h … +6 days of the Erste transaction datetime;
  - nearest candidate first, each used once.
- **The result: 95 of 95 matched.**
  - 94 are HUF ↔ HUF.
  - The last one is the 64,641 HUF Erste payment on 2026-08-10 ↔ the **172 EUR** Revolut top-up a minute earlier. Its implied rate of ≈ 375.8 HUF/EUR is compared with MNB, giving the card top-up FX cost.
- The card digits in the two descriptions do **not** correspond (`Revolut**1493*` vs `*9454-os feltöltés`), so they are not used.

### Deviations from the spec (improvements)
1. **Landing** is a file folder (`data/landing/…`) holding the original files, not a PG schema. A `raw.load_log` table (file, sha256, rows, batch_id, loaded_at) makes loading idempotent and gives the audit trail.
2. **Two real bank formats** (Erste and Revolut) are unified into one canonical transaction model, so the stage layer has real work to do.
   - The two formats have different columns, date formats, sign conventions and fee handling.
   - Revolut exports have **no category**, so its category comes from merchant rules.
3. **Cross-bank transfer matching.** An Erste outgoing transfer to Revolut is paired with the matching Revolut top-up/transfer-in (same amount ±1 HUF or FX-converted ±5%, −1 h … +6 days, one-to-one).
   - Matched pairs and Revolut currency exchanges count as internal moves and are excluded from income/expense KPIs. Otherwise every forint would be counted twice.
   - Unmatched candidates are surfaced as a data-quality report.
4. **FX cost analysis** (a real conclusion). Revolut `Átváltás` pairs and cross-currency top-ups give the effective rate actually received. It is compared with the MNB mid rate for the same day → the "hidden cost of currency exchange" in HUF.
5. **A budget seed** (`budgets.csv`, per user × category) adds real *tervezés*: budget vs actual vs forecast.
6. **Forecast backtesting** (MAPE per method) is a "valós következtetés" deliverable.
7. **Privacy by design.**
   - The ingest keeps only whitelisted columns, so card numbers, IBANs, addresses and BIC never reach the database.
   - Own account numbers and partner account numbers are stored only as SHA-256 hashes (needed for transfer matching).
   - `data/landing/` and any Power BI cache/pbix holding real data are git-ignored.
   - The real user can be shown under a pseudonym in the demo.
8. **Python is pinned to 3.12** with uv, for dbt and Dagster compatibility.

---

## Target repo structure
```
finance-bi-project/
  docker-compose.yml          postgres:16 (+ pgAdmin); init.sql creates schemas raw, stage, dwh, mart
  .env.example                PG creds, MNB currencies, date ranges
  pyproject.toml              uv: dagster, dagster-dbt, dagster-webserver, dbt-postgres, psycopg[binary],
                              pandas, sqlalchemy, requests, lxml, statsmodels, faker, pytest
  data/landing/{erste,revolut,mnb,ksh}/   (git-ignored; real exports go here)
  src/finbi/
    config.py, db.py          connection + generic "load file → raw table + load_log" helper
    generator/                personas.py, merchants.py, generate.py → synthetic users in Erste + Revolut formats
    ingest/
      erste.py                whitelisted columns, hashing → raw.erste_transactions
      revolut.py              → raw.revolut_transactions
      (the file owner/user comes from the file name convention or a `users.yml` mapping)
      mnb.py                  SOAP GetExchangeRates call; raw XML archived to landing; parse → raw.mnb_rates
      ksh.py                  STADAT CPI CSV (HU number format, multi-row header) → raw.ksh_cpi
    forecast/ml_forecast.py   statsmodels ETS per user×category on daily spend → mart.forecast_ml (+ backtest)
    orchestration/definitions.py   Dagster assets, jobs, schedules, sensor, dbt integration
  dbt/finbi/
    dbt_project.yml, profiles.yml (env_var based), macros/generate_schema_name.sql
    seeds/  merchant_mapping.csv (regex → canonical merchant + category), erste_category_mapping.csv,
            own_accounts.csv (hashed account → user, bank, type, opening balance), budgets.csv
    models/staging/      stg_erste__transactions, stg_revolut__transactions, stg_mnb__rates, stg_ksh__cpi
    models/intermediate/ int_transactions_unioned (canonical model), int_fx_daily_filled, int_transfer_matches,
                         int_revolut_exchanges, int_transactions_enriched (HUF, merchant/category, real value, is_internal)
    models/dwh/          dim_date, dim_user, dim_account, dim_category, dim_merchant, dim_currency,
                         fact_transaction, fact_fx_rate, fact_cpi_monthly
    models/mart/         mart_monthly_kpi, mart_category_month, mart_daily_spend, mart_forecast_runrate,
                         mart_forecast_comparison, mart_budget_vs_actual, mart_consolidated_balance,
                         mart_money_flow, mart_fx_cost, mart_unmatched_transfers
    tests/ (singular), models/**/_schema.yml (generic tests + unit tests)
  tests/                pytest: test_erste_csv.py, test_revolut_csv.py, test_mnb_xml.py, test_ksh_csv.py,
                        fixtures/ (small anonymised/synthetic samples only)
  powerbi/              finance.pbip (git-friendly project format; data cache git-ignored)
  docs/                 architecture diagram, ≤5-page documentation
```

---

## Steps

### 1. Environment & skeleton
- Install Docker Desktop and Power BI Desktop (the latter from the Microsoft Store).
- Set up the Python env: `uv init` with Python 3.12.
- Write `docker-compose.yml` with:
  - postgres:16 and a volume;
  - `init.sql` creating the schemas `raw`, `stage`, `dwh` and `mart`, plus a read-only `powerbi` role;
  - pgAdmin.
- Add `.gitignore` (data/landing/*, .env, target/, .dagster/) and a README with the run commands.
- **Done when:** `docker compose up -d` is running and `uv run python -c "import dbt, dagster"` succeeds.

### 2. Inspect real exports + synthetic generator (`src/finbi/generator`)
- **Inspect the real files first.**
  - Check the Erste export's delimiter, encoding, date and number formats, and sign convention.
  - Check what the Erste `Dátum` column holds.
  - Check the Revolut CSV columns. Expected: `Type, Product, Started Date, Completed Date, Description, Amount, Fee, Currency, State, Balance`.
  - Check whether Revolut has non-HUF pockets.
  - Write small anonymised fixtures for the tests.
- **Synthetic users.** 2–3 personas, e.g.:
  - a student with a single bank;
  - a family with Erste + Revolut;
  - a freelancer with EUR income in Revolut, so MNB conversion has real EUR/USD rows to work on.
- **Generated content.**
  - Recurring salary, rent and utilities.
  - Hungarian merchants (Tesco, Lidl, SPAR, MOL, BKK, Wolt…).
  - Foreign trips paid in EUR/GBP.
  - Erste → Revolut top-ups.
  - Revolut HUF→EUR exchanges at a slightly worse-than-MNB rate.
  - Seasonality.
- **Period.** It matches the real data (2023 →), so the ~25% inflation of 2023 shows up in the nominal vs real comparison.
- **Deliberately dirty data.**
  - Merchant name variants.
  - Whitespace.
  - Duplicate rows.
  - REVERTED/PENDING Revolut rows.
  - A few unmatched transfers.
- **Output.** Monthly files in the exact Erste and Revolut formats, so the Dagster sensor can "receive" new files.
- **Done when:** the output is deterministic for a given seed.

### 3. Ingestion jobs → raw (Python)
- **Common helper.** Hash the file and skip it if it is already in `raw.load_log`. Load all columns as text, adding `_source_file`, `_batch_id` and `_loaded_at`.
- **Job 1 – Bank transactions (Erste + Revolut).**
  - Detect the format from the header.
  - Keep only the whitelisted columns and hash the account numbers.
  - Assign the user from `users.yml`/file name.
  - **Erste columns kept:**
    - Tranzakcióazonosító, Saját számlanév, Saját számlaszám#, Könyvelés dátuma;
    - Tranzakció dátuma és ideje, Összeg, Devizanem, Partner neve, Kategória;
    - Tranzakciótípus, Közlemény, Kedvezményezett számlaszáma/IBAN#, Cím (optional).
    - `#` = hashed.
  - **Revolut has no transaction id.** A deterministic hash of (product, started date, amount, currency, description, row position within duplicates) serves as one.
- **Job 2 – MNB rates.**
  - Call `GetExchangeRates(startDate, endDate, currencyNames)` on `https://www.mnb.hu/arfolyamok.asmx` (the [MNB service docs](https://www.mnb.hu/letoltes/documentation-on-the-mnb-s-web-service-on-current-and-historic-exchange-rates.pdf)), using a plain `requests` SOAP envelope and `lxml`.
  - Load incrementally from the max loaded date. Archive the response XML in the landing folder.
  - The XML carries a per-currency `unit` (e.g. JPY per 100) and decimal commas. Both are handled.
- **Job 3 – KSH CPI.**
  - Load the monthly CPI table from STADAT. The exact table is to be confirmed: the monthly index with previous month = 100 and same month of previous year = 100.
  - Download it automatically if a stable URL exists; otherwise drop the file manually into the landing folder.
  - Parse the HU format: `;` separators, decimal comma, BOM and a multi-row header.

### 4. dbt: stage layer (Job 4 – Tisztítás)
- **`stg_erste__transactions` / `stg_revolut__transactions`:**
  - cast types and parse dates;
  - Revolut: keep only `State = COMPLETED`, and split `Fee` into a separate fee row/column;
  - dedupe.
- **`int_transactions_unioned`.** The canonical model has:
  - user, bank, account, booking date and transaction datetime;
  - amount and currency;
  - the merchant from the raw partner/description;
  - the bank category (Erste only);
  - the canonical transaction type: card_payment, transfer_out, transfer_in, topup, exchange, fee, atm, refund, interest.
- **`int_transfer_matches`.**
  - Candidates: an Erste outgoing transfer (partner = Revolut / LT IBAN / an own account) paired with a Revolut `TOPUP`/transfer-in from the same user.
  - Rules: equal amount, Revolut date within 0–3 days after the Erste date.
  - Each pair matched once, using `row_number()` over the date difference.
  - Other own-account moves are matched by account hash (`own_accounts` seed).
- **`int_revolut_exchanges`.** Pair the two legs of each `Átváltás` on an identical start datetime, giving the effective rate (fee included).
- **`stg_fx_rates`:** compute `rate_per_unit = rate / unit`.
- **`stg_cpi`:** build a chained index level (base = latest month = 100) from the month-over-month indices.
- **`int_fx_daily_filled`:** forward-fill to every calendar day, because MNB publishes no rates on weekends or holidays.
- **`int_transactions_enriched`:**
  - normalise merchants with the `merchant_mapping` seed (regex);
  - categories: map the Erste category with a seed, derive the Revolut category from merchant rules, fall back to "Egyéb";
  - flag `is_internal` (matched transfer or exchange) → excluded from income/expense;
  - convert to HUF;
  - compute `amount_huf_real = amount_huf × cpi_latest / cpi_month`, flagging months whose CPI is not yet published.

### 5. dbt: dwh star schema (Job 5)
- **Dimensions.** `dim_date` (via dbt_utils.date_spine, with the HU month names, weekday and is_weekend), plus user, account (type, bank, currency), category (with a group, e.g. Housing / Food / Transport…), merchant and currency. Surrogate keys come from `dbt_utils.generate_surrogate_key`.
- **`fact_transaction`.** Grain: one transaction. It carries:
  - the FKs;
  - the original amount and currency;
  - the fx rate;
  - `amount_huf` and `amount_huf_real`;
  - `direction` (income / expense / internal);
  - `transfer_pair_id`.
- **Other facts.** `fact_fx_rate` (daily) and `fact_cpi_monthly`.
- **Materialization.** The facts are incremental on `_loaded_at`; the dimensions are tables.

### 6. dbt: mart layer + Python ML forecast (Job 6)
- **`mart_monthly_kpi`.** Per user × account × month:
  - nominal and real income and expense;
  - net savings and savings rate;
  - average daily spend;
  - month-over-month and year-over-year change.
- **`mart_category_month`, `mart_daily_spend`.** Feed the spending analysis and the forecast.
- **`mart_forecast_runrate`.** The SQL forecast for the current month is MTD actual + fixed recurring items not yet booked + the historical average spend for the remaining days per category.
- **`forecast/ml_forecast.py`.** For each user × category, it fits statsmodels ETS (weekly seasonality) to daily spend and writes `mart.forecast_ml`. It also computes a rolling-origin **backtest** over the past 6 months for both methods.
- **`mart_forecast_comparison`.** The two forecasts plus backtest MAPE side by side. `forecast_ml` is a dbt `source`.
- **`mart_budget_vs_actual`.** Budget seed vs actual vs forecast, with an over-budget flag.
- **`mart_consolidated_balance`.** Daily balance per account and in total across banks, in HUF.
  - The Revolut `Balance` column is used directly.
  - The Erste balance is reconstructed as opening balance (seed) + a running sum.
  - Foreign-currency balances are converted at that day's MNB rate.
- **`mart_money_flow`.** Monthly flows income → Erste → Revolut → spending categories, for a Sankey chart.
- **`mart_fx_cost`.** Per exchange, the effective rate vs the MNB mid rate, the hidden cost in HUF and its monthly total.
- **`mart_unmatched_transfers`.** Transfers that look like Erste → Revolut moves but have no match, a data-quality output.

### 7. Tests
- **pytest** (`tests/`), with fixture files:
  - Erste CSV: encoding, HU dates and numbers, column whitelist, hashing;
  - Revolut CSV: state filtering, fee, the deterministic id;
  - bad rows → rejected-row log;
  - MNB XML: multiple days, `unit` ≠ 1, an empty day, a SOAP fault;
  - KSH CSV: header parsing and HU numbers;
  - the idempotency of the load_log.
- **dbt generic tests:**
  - `not_null` and `unique` on the keys;
  - `accepted_values` on currency, direction and account type;
  - `relationships` from the facts to the dimensions;
  - `dbt_utils.expression_is_true` (e.g. fx rate > 0, and expense amounts are negative);
  - `unique_combination_of_columns` (fx date + currency).
- **dbt unit tests** (dbt ≥1.8) for:
  - merchant normalisation;
  - **transfer matching** — edge cases: two identical amounts in a week, a 3-day lag, a missing counterpart;
  - exchange pairing.
- **Freshness.** `dbt source freshness` on `raw.mnb_rates` (warn after 3 days, error after 7) and on transactions (warn after 35 days).
- **Singular tests.**
  - Every transaction gets an fx rate.
  - Each month's KPI total equals the fact table sum, a reconciliation test.
  - The internal pairs net to zero (± fee).
  - The unmatched-transfer ratio stays under a threshold (warn).
  - The reconstructed Erste balance never goes implausibly negative.

### 8. Orchestration – Dagster (`orchestration/definitions.py`)
- **Assets.**
  - The Python assets are `raw_erste_transactions`, `raw_revolut_transactions`, `raw_mnb_rates` and `raw_ksh_cpi`.
  - All dbt models load via `@dbt_assets` (dagster-dbt).
  - `forecast_ml` depends on the dwh assets, and the downstream dbt mart models depend on it. This gives the full lineage graph.
- **dbt tests** surface as Dagster asset checks.
- **Schedules:**
  - MNB daily on weekdays at 12:30, after MNB publishes;
  - KSH monthly, mid-month;
  - a full `dbt build` + forecast nightly.
- **Sensor.** It watches `data/landing/erste/` and `data/landing/revolut/` for new exports and triggers ingest → dbt.
- **Done when:** `uv run dagster dev` shows the asset graph, and materializing everything succeeds.

### 9. Power BI reports (`powerbi/finance.pbip`)
- **Connection.** Import mode, via the PostgreSQL connector with the `powerbi` role. It imports the dwh star and the mart tables.
- **Data model.** The relationships come from dim_date and the other dims. Mark dim_date as the date table.
- **DAX measures.** Income, Expense, Net, Savings rate, YoY %, real vs nominal (a field parameter or toggle) and Forecast vs Budget.
- **Page 1 – Áttekintő.**
  - Slicers: user, bank, account (multi-select) and date range.
  - **Consolidated view:** the default shows all banks together with internal transfers removed; the bank slicer splits them.
  - Total balance across banks over time.
  - KPI cards for income, expense, net and savings rate, each nominal and real.
  - A monthly trend combo chart showing the nominal/real gap.
- **Page 2 – Kiadáselemzés.**
  - A category → merchant matrix, sortable by amount.
  - A drill-down bar chart year → quarter → month → day.
  - A decomposition tree, a weekday × category heatmap and a top-N merchants list.
  - Category slicer.
  - A **drill-through** page with transaction details.
- **Page 3 – Pénzmozgás bankok között (new).**
  - A Sankey chart (AppSource custom visual) of income → Erste → Revolut → categories.
  - Monthly Erste → Revolut transfer volume.
  - FX exchange cost vs MNB.
  - An unmatched-transfers table.
- **Page 4 – Tervezés és előrejelzés.**
  - Current month MTD + forecast (run-rate vs ML) vs budget, per category.
  - A cumulative daily spend line against last month and the average.
  - A backtest accuracy table.
- **Optional.** RLS role per user, to demonstrate personal data separation.

### 10. Documentation & demo
- **Documentation.** Up to 5 pages, in Hungarian:
  - an architecture / data-flow diagram;
  - the star schema ERD;
  - the job list with parameters and schedules;
  - the transformations;
  - the tests;
  - report screenshots;
  - the conclusions drawn (e.g. the inflation effect, the most accurate forecast method).
- **Demo script for the live presentation:**
  1. Drop a new month's CSV into the landing folder.
  2. The sensor triggers the pipeline.
  3. Show the Dagster lineage and the green checks.
  4. Refresh Power BI and show the new data.
- **Optional.** A GitHub Actions CI job that runs pytest and `dbt build` against a postgres service container.

---

## Verification (end-to-end)
1. `docker compose up -d`. Put the real exports into `data/landing/{erste,revolut}/`, then run `uv run python -m finbi.generator.generate --seed 42`.
2. `uv run pytest`: all parsing and idempotency tests pass.
3. `uv run dagster dev`, then materialize all assets. All asset checks (the dbt tests) are green, and `dbt source freshness` passes.
4. Sanity SQL:
   - the row counts reconcile across raw → stage → fact, minus the duplicates and rejected rows;
   - no fact row has a NULL `amount_huf`;
   - the EUR conversion is spot-checked against the MNB rate;
   - **transfer matching:** manually check a few months of real data. Every Erste → Revolut top-up should be paired, and the consolidated monthly spend should equal the sum of non-internal rows in both banks;
   - the reconstructed and Revolut balances match the balances shown in the bank apps for a chosen date.
5. Re-run the ingest: nothing is loaded twice (load_log). Add a new monthly file: the sensor fires, and only the delta flows through.
6. Power BI refresh: the KPIs match the `mart_monthly_kpi` SQL totals for one user and month, and drill-down/drill-through work.

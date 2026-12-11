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
  - **Synthetic users:** 4 generated users, written in the **same two real formats** (Erste and Revolut), so the whole pipeline is uniform. Two of them form a shared household.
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
   - Own account numbers and partner account numbers are stored only as keyed hashes (HMAC-SHA256 with `HASH_KEY` from `.env`), needed for transfer matching. A plain SHA-256 could be reversed by trying every account number of a bank. IBAN and domestic forms are normalised first, so they hash equally.
   - `data/landing/` and any Power BI cache/pbix holding real data are git-ignored.
   - The real user can be shown under a pseudonym in the demo.
8. **Shared households** (added 2026-12-10).
   - Users can be linked into a household (`households.csv` seed, with validity dates).
   - Transfers between members (a monthly shared-cost contribution Erste → Erste; split bills Revolut → Revolut) are matched like own-account transfers.
   - **Transfers between household members are never income or spending**, in either view:
     - in the household view, only money from outside counts as income and only money spent outside counts as spending;
     - in the personal view, those transfers show separately as "sent to / received from household".
   - A transfer's `internal_scope` is `self` (between one user's own accounts), `household` (between members) or empty (real income or spending).
9. **Recurring (fixed monthly) expenses** (added 2026-12-10).
   - Subscriptions (Netflix, Spotify, ChatGPT…) and bills (rent, utilities, phone) are **detected from the data**, not tagged by hand.
   - They are reported separately: monthly fixed cost, status (active / cancelled / new), price rises, the next expected charge.
   - They also feed the run-rate forecast's "fixed items not yet booked this month".
10. **Python is pinned to 3.12** with uv, for dbt and Dagster compatibility.

---

## Target repo structure
```
finance-bi-project/
  docker-compose.yml          postgres:16 (+ pgAdmin); init.sql creates schemas raw, stage, dwh, mart
  .env.example                PG creds, MNB currencies, date ranges
  pyproject.toml              uv: dagster, dagster-dbt, dagster-webserver, dbt-postgres, psycopg[binary],
                              pandas, sqlalchemy, requests, lxml, statsmodels, faker, pytest
  data/landing/{erste,revolut}/<user_id>/, data/landing/{mnb,ksh}/   (git-ignored; real exports go here)
  src/finbi/
    config.py, db.py          connection + generic "load file → raw table + load_log" helper
    generator/                personas.py, merchants.py, generate.py → synthetic users in Erste + Revolut formats
    ingest/
      erste.py                whitelisted columns, hashing → raw.erste_transactions
      revolut.py              → raw.revolut_transactions
      (the file owner comes from the folder: data/landing/<bank>/<user_id>/…)
      mnb.py                  SOAP GetExchangeRates call; raw XML archived to landing; parse → raw.mnb_rates
      ksh.py                  STADAT CPI CSV (HU number format, multi-row header) → raw.ksh_cpi
    forecast/ml_forecast.py   statsmodels ETS per user×category on daily spend → mart.forecast_ml (+ backtest)
    orchestration/definitions.py   Dagster assets, jobs, schedules, sensor, dbt integration
  dbt/finbi/
    dbt_project.yml, profiles.yml (env_var based), macros/generate_schema_name.sql
    seeds/  merchant_mapping.csv (regex → canonical merchant + category), erste_category_mapping.csv,
            own_accounts.csv (hashed account → user, bank, type, opening balance), budgets.csv,
            users.csv, households.csv (household_id, user_id, valid_from, valid_to),
            recurring_overrides.csv (force a counterparty in or out of recurring detection)
    models/staging/      stg_erste__transactions, stg_revolut__transactions, stg_mnb__rates, stg_ksh__cpi
    models/intermediate/ int_transactions_unioned (canonical model), int_fx_daily_filled, int_transfer_matches,
                         int_revolut_exchanges, int_transactions_enriched (HUF, merchant/category, real value, is_internal),
                         int_recurring_charges (charge series per user × counterparty with intervals)
    models/dwh/          dim_date, dim_user, dim_account, dim_category, dim_merchant, dim_currency,
                         fact_transaction, fact_fx_rate, fact_cpi_monthly
    models/mart/         mart_monthly_kpi, mart_category_month, mart_daily_spend, mart_forecast_runrate,
                         mart_forecast_comparison, mart_budget_vs_actual, mart_consolidated_balance,
                         mart_money_flow, mart_fx_cost, mart_unmatched_transfers,
                         mart_recurring_series, mart_recurring_calendar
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
  - a couple sharing a household: two linked users with their own Erste (+ Revolut) accounts and transfers between them;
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
- **Status: done (2026-12-10).**
  - Code: `src/finbi/generator/` (`catalog.py`, `personas.py`, `simulate.py`, `formats.py`, `generate.py`); tests: `tests/test_generator.py`.
  - Every user has scheduled subscriptions (`personas.Subscription`), with:
    - price rises;
    - cancellations;
    - yearly plans;
    - a card switch from Erste to Revolut;
    - USD/EUR-priced services whose HUF amount drifts;
    - new Erste terminal codes on each charge (`Spotify P{code}`).
  - Users:
    - `syn_diak`: Erste only.
    - Household `hh_nagy_kovacs`:
      - `syn_eszter`: pays rent and utilities; Revolut from 2023-06, EUR trips, savings pocket;
      - `syn_akos`: buys most groceries and fuel; Revolut from 2024-02.
      - Ákos pays a monthly shared-cost contribution to Eszter Erste → Erste ("Azonnali forint átutalás bankon belül", matching account numbers on both sides). Both split bills Revolut → Revolut ("Átutalás neki/tőle", same timestamp; Revolut shows names in Western order, so name matching must ignore word order).
      - The members are simulated on one shared event queue (`simulate_household`).
    - `syn_szabaduszo`: EUR invoices on Revolut, exchanged to HUF and moved back to Erste; one GBP trip.
    - The real user is `anna`.
  - Seeds: `dbt/finbi/seeds/users.csv` and `households.csv`. A test checks that the household seed agrees with the generator.
  - Checked: same header and byte format as the real exports; balances never go negative; savings rates 23–37%; the plan's matching rule pairs every Erste top-up; exchange legs pair by timestamp.
  - Amounts follow an assumed inflation path, and FX uses approximate EUR/HUF anchors (`catalog.py`). Both are generator assumptions only; the pipeline uses real KSH and MNB data.

### 3. Ingestion jobs → raw (Python)
**Status: done (2026-12-10).** `src/finbi/ingest/` (`common`, `banks`, `mnb`, `ksh`), CLI `python -m finbi.ingest`, tests in `tests/test_ingest.py`.
- Raw tables: `erste_transactions`, `revolut_transactions`, `mnb_rates`, `ksh_cpi` (long form: period, column, value), plus `load_log` and `rejected_rows` (account numbers masked).
- First load: 7,412 Erste rows, 4,640 Revolut rows (real: 1,609 + 718, as profiled), 3,940 MNB rates (EUR, USD, GBP, CHF from 2023-01-01).
- The MNB service answers over plain HTTP (`MNB_URL`). Every response is archived as XML in `data/landing/mnb/` and loaded from there, so loads are reproducible.
- KSH (ara0040) blocks scripted downloads → the CSV (`stadat-ara0040-1.2.1.2-hu.csv`) is downloaded by hand.
  - Format: cp1250, `;`, CRLF; title row, one header row (9 main groups + Összesen + pensioner CPI).
  - Four **section lines** inside the data give the base: previous year = 100, previous month = 100, previous December = 100, cumulative year-to-date.
  - The year is only on the first month of each year; the latest unpublished month has empty cells.
  - Loaded in long form: 4,194 values, 2017-01 → 2026-11. Stage uses section `Előző hónap = 100,0%`, column `Összesen`.
- For stage (step 4): when a file is re-exported (same path, new hash), use only the latest batch per file path; deduplicate across overlapping files by natural key.

- **Common helper.** Hash the file and skip it if it is already in `raw.load_log`. Load all columns as text, adding `_source_file`, `_batch_id` and `_loaded_at`.
- **Job 1 – Bank transactions (Erste + Revolut).**
  - Detect the format from the header.
  - Keep only the whitelisted columns and hash the account numbers.
  - Assign the user from the subfolder name (`data/landing/<bank>/<user_id>/`).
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
**Status: done (2026-12-10).** `dbt build`: 85 models, seeds and tests pass; `dbt source freshness` passes.
- Models:
  - staging views `stg_erste__transactions`, `stg_revolut__transactions`, `stg_mnb__rates`, `stg_ksh__cpi`;
  - intermediate tables `int_fx_daily_filled`, `int_cpi_monthly`, `int_transactions_unioned`, `int_revolut_exchanges`, `int_transfer_matches`, `int_transactions_enriched`, `int_recurring_charges`.
- Seeds: `categories` (31 canonical categories in 12 groups, kind expense/income/internal), `erste_category_mapping`, `merchant_mapping` (generic chain/keyword regex rules), `recurring_overrides`.
- Results on the loaded data:
  - **Real top-ups: 95/95 matched**, including the cross-currency one. Synthetic: every top-up except the planted ~1% orphans.
  - 98 own-name transfers matched; 372 household transfers matched; 137 exchanges paired.
  - Real exchanges cost 0.4–0.6% vs MNB.
  - Expense categories come from merchant rules (87%), Erste's category (9%), the category learned from Erste for the same merchant (0.4%), or a default (3.4%, mostly transfers to people).
  - 33 recurring series detected, including all scheduled synthetic subscriptions, bills, price rises, the Erste → Revolut switch and both yearly plans.
- Changes against the design above, found on the data:
  - **Dedupe:** the latest batch per file path counts; identical rows within one file are kept (occurrence number in the key) and flagged `is_repeated_row`.
  - **Matching windows by date** for own-name and household transfers, because some Erste transfers carry no time of day.
  - **The user's own name is learned** from matched cross-bank own-name pairs. A one-sided transfer to it (e.g. to an own account at a bank not in the data) is internal (`own_name_unmatched`).
  - **Revolut savings-pocket payouts** to a person are transfers, not pocket moves.
  - **Category kind must fit the sign:** Erste sometimes files an outgoing card payment under "Egyéb bevétel".
  - **Erste's categories are inconsistent for one merchant** (Vinted under 4 categories), so merchant rules win over the bank's category, and the same merchant gets the same category on both banks.
  - **Recurring regularity:** at least 80% of gaps within ±5 days of the median, instead of a standard-deviation limit (one skipped month would break that). Yearly plans allow up to 25% price steps and need a card subscription or at least 3 charges.
  - **Generator FX:** the synthetic data now follows monthly MNB averages (`catalog._MNB_MONTHLY`); the old hand-made curve was ~8% off in 2026.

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
  - Scope `self`: an Erste outgoing transfer (partner = Revolut / LT IBAN / an own account) paired with a Revolut `TOPUP`/transfer-in from the same user.
  - Scope `household`: a transfer whose counterparty is another member of the same household on that date.
    - Erste ↔ Erste: the partner account hash equals the other member's own account hash.
    - Revolut ↔ Revolut: the name in "Átutalás neki/tőle: …" matches the other member's name (token set, accents folded), with the same amount and timestamp.
  - Rules: equal amount, Revolut date within 0–3 days after the Erste date.
  - Each pair matched once, using `row_number()` over the date difference.
  - Other own-account moves are matched by account hash (`own_accounts` seed).
- **`int_recurring_charges`.** Detect recurring expenses per user × normalised counterparty (merchant, or the partner of a transfer or direct debit), across both banks.
  - Look at expenses only, not internal moves, with at least 3 charges.
  - Intervals: monthly if the median gap between charges is 25–35 days with a standard deviation ≤ 4 days; yearly if 350–380 days.
  - Amounts: stable when each charge is within ±8% of the previous one.
    - A lasting step up is a price rise; a single outlier is not.
    - A ±8% band absorbs FX drift on USD/EUR-priced services paid in HUF (e.g. ChatGPT).
  - Applies the `recurring_overrides` seed (e.g. exclude a weekly grocery shop).
  - **Update (2026-12-11):** as built, a monthly series needs ≥ 80% of its gaps within ±5 days of the median gap;
    for merchants in the *Előfizetések* category ≥ 60% (the category is a supporting signal: a subscription whose
    charge date slips now and then is still found, but the category alone never makes a series).
    `int_recurring_overrides` merges the seed with `FINBI_RECURRING_OVERRIDES` (`.env`, real accounts, not in git):
    *exclude* a counterparty, or *include* one the data cannot show yet (one charge of a yearly plan) with its
    cadence, a known status (active / cancelled) and the next charge (date, amount).
- **`int_revolut_exchanges`.** Pair the two legs of each `Átváltás` on an identical start datetime, giving the effective rate (fee included).
- **`stg_fx_rates`:** compute `rate_per_unit = rate / unit`.
- **`stg_cpi`:** build a chained index level (base = latest month = 100) from the month-over-month indices.
- **`int_fx_daily_filled`:** forward-fill to every calendar day, because MNB publishes no rates on weekends or holidays.
- **`int_transactions_enriched`:**
  - normalise merchants with the `merchant_mapping` seed (regex);
  - categories: map the Erste category with a seed, derive the Revolut category from merchant rules, fall back to "Egyéb";
  - set `internal_scope` (`self` / `household` / null). Self moves are excluded from every KPI; household moves are excluded from household KPIs and shown as "household transfer" in personal KPIs;
  - convert to HUF;
  - compute `amount_huf_real = amount_huf × cpi_latest / cpi_month`, flagging months whose CPI is not yet published.

### 5. dbt: dwh star schema (Job 5)
**Status: done (2026-12-11).** The full `dbt build` passes; the `powerbi` role reads `dwh` but not `stage`.
- Dimensions:
  - `dim_date`: 2017 → end of next year, Hungarian month/weekday names, public holidays including the Easter-based ones, `is_workday`;
  - `dim_user`, `dim_household` + `bridge_household_member`, `dim_account`, `dim_category`;
  - `dim_merchant`: one per normalised key across both banks, plus "(nincs)";
  - `dim_currency`, `dim_transaction_type`, `dim_recurring_series`.
- Facts:
  - `fact_transaction`: 12,072 rows. Ready-made report measures `spend_huf`/`income_huf` and their real versions; `is_recurring`, `spend_type` (Fix / Változó), `is_price_change`.
  - `fact_fx_rate`, `fact_cpi_monthly`, `fact_currency_exchange`.
- Tests: a relationships test from every fact foreign key to its dimension; reconciliation with stage (row count and HUF total per user and direction); internal moves are never income or spending.
- **Deviation:** `fact_transaction` is rebuilt in full, not incrementally. New data can change the classification of old rows: a third charge makes the first two recurring, and a late Revolut file matches an older top-up. Incremental loading is used where it is correct: `fact_fx_rate` (delete+insert of the last 7 days).
- Left for step 6: account balances over time. Erste exports carry no balance, so balances need an anchor; the mart will compute them from cumulative flows, anchored to Revolut's reported balance.

- **Dimensions.** `dim_date` (via dbt_utils.date_spine, with the HU month names, weekday and is_weekend), plus user, account (type, bank, currency), category (with a group, e.g. Housing / Food / Transport…), merchant and currency. Surrogate keys come from `dbt_utils.generate_surrogate_key`.
- **`fact_transaction`.** Grain: one transaction. It carries:
  - the FKs;
  - the original amount and currency;
  - the fx rate;
  - `amount_huf` and `amount_huf_real`;
  - `direction` (income / expense / internal);
  - `internal_scope` (self / household / null) and `transfer_pair_id`;
  - `is_recurring` and `recurring_series_id` (from `int_recurring_charges`), so any page can split fixed vs variable spending.
- **`dim_household`** and a user → household bridge with validity dates; a transaction gets its household from the bridge as of its date.
- **Other facts.** `fact_fx_rate` (daily) and `fact_cpi_monthly`.
- **Materialization.** The facts are incremental on `_loaded_at`; the dimensions are tables.

### 6. dbt: mart layer + Python ML forecast (Job 6)
**Status: done (2026-12-11).** 16 marts + `mart.forecast_ml` (Python); `dbt build` 252 checks pass, pytest 28.
- **Forecast design.** Both methods share the month-to-date spending and the recurring charges still due
  (`mart_recurring_calendar`); they differ only in the forecast of the remaining *variable* spending:
  run-rate = 90-day average daily spend × days left; ML = Holt-Winters ETS with weekly seasonality on the user's
  daily variable spend, split across categories by their 90-day share. Backtest: the same day of the previous
  6 months (`mart_forecast_origins`). MAPE on the month total: ETS wins for 4 of 5 users (e.g. 30.0% → 25.2%).
- **Deviations:**
  - ETS is fitted per user (all categories), not per user × category: most category series are too sparse
    for a weekly pattern; the category split uses recent shares.
  - `mart_monthly_kpi` is per user × month (not × account): income and spending are consolidated across banks,
    the per-account view is the balance (`mart_consolidated_balance`).
  - Erste balance: computed from one known balance on any day (anchor) ± the transactions in between, by
    transaction date. Synthetic anchors in a seed, real ones from `FINBI_BALANCE_ANCHORS` in `.env` (not in git).
  - Added `mart_forecast_origins`, `mart_forecast_accuracy`, `mart_household_cost_share`; budgets exist for the
    synthetic users (`seeds/budgets.csv`, per category group, from 2026-01).
  - Run order until Dagster (step 8): dbt build excluding `mart_forecast_comparison+` → `python -m finbi.forecast`
    → dbt build of `mart_forecast_comparison+`.
- **Update (2026-12-11, during step 9):** 17 marts.
  - Added `mart_household_transfers`: one row per matched transfer between household members (sender → receiver,
    amount, memo), for the Háztartás page.
  - `mart_recurring_series` / `mart_recurring_calendar` apply the manual rules: a cancelled item is never expected,
    a known next charge replaces the "same day as last time" guess and a known higher price counts as a price rise;
    with one charge only, the interval is the cadence's (1 month / 1 year). Status order: cancelled → price rise →
    new → active.
  - `mart_household_cost_share` is no longer used by the report (the Háztartás page computes the shares from
    `fact_transaction`, so any period and grain works).

- **`mart_monthly_kpi`.** Per user × account × month, plus a household-grain version `mart_household_monthly_kpi`:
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
- **`mart_recurring_series`.** One row per detected series. It holds:
  - type: subscription (card payments) or bill (direct debit or transfer), plus cadence and category;
  - current amount, monthly equivalent (yearly ÷ 12) and annual cost;
  - first and last charge, the price-rise date with the old and new amount, and the bank of the last charge;
  - a flag when the charge moved banks (e.g. Netflix from Erste to Revolut);
  - next expected date = last charge + median interval;
  - status: active (last charge within the interval + 7 days), cancelled (overdue) or new (first charge within 90 days).
- **`mart_recurring_calendar`.** The current month's expected charges per series, paid or still due. It feeds `mart_forecast_runrate`'s fixed items not yet booked.
- **`mart_unmatched_transfers`.** Transfers that look like Erste → Revolut moves but have no match, a data-quality output.

### 7. Tests
**Status: done (2026-12-11).** pytest 28; dbt 259 (models, seeds, ~220 generic tests, 13 singular, 4 unit tests);
source freshness 5/5.
- **dbt unit tests** (`models/intermediate/_unit_tests.yml`, made-up rows, no real data):
  - transfer matching: two equal top-ups in a week, a EUR top-up vs its HUF card payment, a missing counterpart,
    a 3-day vs a 5-day lag, household transfers inside / outside the membership dates;
  - exchange pairing and its cost vs MNB (incl. a fee on the foreign leg, another user's leg at the same second);
  - recurring detection: price rise vs FX drift, a skipped month, a yearly plan, transfers to a friend a year apart,
    a series moving from Erste to Revolut across February, irregular shopping, an override;
  - merchant and category assignment: both banks' spellings → one merchant key, the category priority, the kind/sign rule.
  - Checked that they catch errors: widening the transfer window to 5 days makes the transfer test fail.
- **Singular tests added:** every transaction has an FX rate; unmatched internal movements ≤ 10% per user (warn);
  reconstructed Erste balance never below −10,000 Ft (warn); plus the earlier reconciliation tests
  (fact = stage, KPI = fact, pairs balance and are two-sided, internal moves are never income or spending).
- **Deviation:** the "cancellation" case is tested via the mart status rather than a unit test (it depends on the as-of date).
- **Update (2026-12-11):** pytest 34; dbt 43 models, 214 data tests, 4 unit tests. The recurring unit test also
  covers a subscription with two slipped charge dates (found in *Előfizetések*, not in another category) and a
  single yearly charge (recurring only when an include rule names it). `mart_household_transfers` has its own
  tests (unique pair, valid household and date, positive amount).
- Note: dbt unit tests compare values as text, so expected numbers are written in Postgres' format (`-5000.00`).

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
  - **transfer matching** — edge cases: two identical amounts in a week, a 3-day lag, a missing counterpart, a household transfer outside the membership dates;
  - exchange pairing;
  - **recurring detection**: a skipped month, a price rise vs. FX drift, a cancellation, a yearly plan, a series that moves bank, a short February gap.
- **Freshness.** `dbt source freshness` on `raw.mnb_rates` (warn after 3 days, error after 7) and on transactions (warn after 35 days).
- **Singular tests.**
  - Every transaction gets an fx rate.
  - Each month's KPI total equals the fact table sum, a reconciliation test.
  - The internal pairs net to zero (± fee).
  - The unmatched-transfer ratio stays under a threshold (warn).
  - The reconstructed Erste balance never goes implausibly negative.

### 8. Orchestration – Dagster (`orchestration/definitions.py`)
**Status: done (2026-12-11).** `full_pipeline` runs end to end through Dagster (~47 s: 54 asset
materializations, 199 asset checks green); `dagster dev` shows 55 assets, the sensor and 3 schedules running.
- **Graph:** `raw/*` (Python, same keys as the dbt sources) → `stage/*`, `dwh/*`, `mart/*` (dbt, grouped by layer)
  → `ml/forecast_ml` (Python) → forecast marts (dbt).
- **Deviation:** dbt is two asset definitions, `dbt_core` (excluding `mart_forecast_comparison+`) and
  `dbt_forecast_marts`, because the Python forecast sits between them. The singular test that checks the ML
  forecast's coverage now hangs off `mart_forecast_comparison`, so it runs after the Python step (it would have
  failed on the first new day of data otherwise).
- **Jobs:** `full_pipeline` (nightly 2:00), `transactions_pipeline` (sensor), `mnb_rates` (weekdays 12:30: raw →
  `int_fx_daily_filled` → incremental `fact_fx_rate`), `ksh_cpi` (15th, 9:00). MNB ingest retries 3× on failure.
- **Sensor:** compares the landing files' SHA-256 with `raw.load_log`, so it reacts to new *content* (a re-export
  too) and the run key (hash of the new files) prevents a second run for the same files.
- **Tests:** `tests/test_orchestration.py`: the graph wiring, the layer groups, dbt tests as asset checks, the jobs and
  schedules, and the sensor (a new file → a run request, same file → same run key). It caught a wrong column name.
- `DAGSTER_HOME` in `.env` (absolute path to `.dagster/`, git-ignored) keeps the run history.
- **Update (2026-12-11):** with the two new dbt models the definitions hold 57 assets and 208 asset checks.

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
**Status: done (2026-12-11).** PBIP project: TMDL semantic model (24 tables, 37 relationships, 105 DAX measures)
+ PBIR report (6 pages + 1 hidden drill-through page, 79 visuals), custom theme. All report JSON validates against
Microsoft's published schemas; every page was refreshed with real + synthetic data in Power BI Desktop 2.160 and
checked on screen, and the key measures were checked with DAX queries against SQL totals.
- **Model:** Hungarian table/column names, keys hidden, `Dátum` marked as date table with the *Naptár* hierarchy
  (év → negyedév → hónap → nap) and *Kategóriák* (csoport → kategória). Disconnected helper tables drive the
  switches: `Értékmód` (Névérték / Reálérték), `Összevetés` (previous year / previous period of the same length,
  capped at the last data day), `Időbontás` (Hónap / Hét / Nap: the period total on the period's first day, so the
  time axis stays continuous). `Egymás közti átutalás` → `Felhasználó` has an active sender and an inactive
  receiver relationship (`USERELATIONSHIP` in the *Kapott* measure).
- **Pages:** as listed in the README.
  - **Áttekintő:** 5 KPI cards with the comparison line (± %, savings rate in percentage points), spending
    nominal vs real by month / week / day, balance per account, top categories.
  - **Kiadáselemzés:** fixed / variable columns with drill-down, donut + full category list (group → category),
    weekday × category heatmap, top merchants; drill-through to *Tranzakció részletek* (merchant, category).
  - **Pénzmozgás:** top-up total and matching rate, Revolut's share of spending, hidden FX cost; income by source
    and spending by category group split by bank; monthly top-ups; exchange table vs MNB.
  - **Tervezés:** month to date, run-rate and ML forecast, budget with per-group status (✓ / ▲ / ●); cumulative
    line (this month, last month, 12-month average, both forecasts, budget); recurring charges due; MAPE per
    backtest month (does not filter the other visuals: those are about the current month).
  - **Rendszeres kiadások:** fixed monthly cost, its share of spending, annual subscription cost, warnings;
    table with status colours (Aktív / Új / Áremelés / Megszűnt) and the change text; changes table.
  - **Háztartás:** shared-household slicer (households with ≥ 2 members), shared spending, money between the
    members (count and amount per direction), who pays which share, and the fifty-fifty settlement
    (spending + transfers sent − received, compared with the average); time charts by month / week / day.
- **Deviations from the plan below:**
  - No Sankey: income by source and spending by category are stacked bars split by bank (no custom visual to
    install; the same flows are readable).
  - No decomposition tree and no category → merchant matrix; instead the donut with drill-down, the full category
    list and the top merchants table, with drill-through to the transactions.
  - Household: a separate *Háztartás* page instead of a person / household switch on the overview.
  - The unmatched-transfer list is not a table on Pénzmozgás: the matching card shows the rate and the number of
    unmatched items (the full list is `mart_unmatched_transfers`).
  - No RLS roles and no page-link buttons (the page tabs are used).

- **Connection.** Import mode, via the PostgreSQL connector with the `powerbi` role. It imports the dwh star and the mart tables.
- **Data model.** The relationships come from dim_date and the other dims. Mark dim_date as the date table.
- **DAX measures.** Income, Expense, Net, Savings rate, YoY %, real vs nominal (a field parameter or toggle) and Forecast vs Budget.
- **Page 1 – Áttekintő.**
  - Slicers: user, bank, account (multi-select) and date range.
  - **Person / Household switch:** the household view adds up the members, with transfers between them removed. A "who paid the shared costs" breakdown shows each member's share of rent, utilities and groceries.
  - **Consolidated view:** the default shows all banks together with internal transfers removed; the bank slicer splits them.
  - Total balance across banks over time.
  - KPI cards for income, expense, net and savings rate, each nominal and real.
  - A monthly trend combo chart showing the nominal/real gap.
- **Page 2 – Kiadáselemzés.**
  - A category → merchant matrix, sortable by amount.
  - A drill-down bar chart year → quarter → month → day.
  - A decomposition tree, a weekday × category heatmap and a top-N merchants list.
  - Category slicer, plus a **Költéstípus** slicer: fixed (recurring) / variable.
  - The monthly chart is stacked into fixed vs variable; recurring merchants carry a ↻ marker.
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
  - The recurring charges still due this month (calendar strip: paid vs upcoming), which the run-rate forecast adds, plus upcoming yearly renewals.
- **Page 5 – Rendszeres kiadások (new, summary view).** Past charges are analysed on page 2 (fixed/variable slicer) and future ones on page 4; this page summarises the recurring items themselves.
  - KPI cards: monthly fixed cost (subscriptions + bills), its share of spending, the annual cost of subscriptions, and warnings (price rises, cancelled items).
  - A table of recurring items: type, cadence, bank, monthly amount, price change, next charge, and a status chip (active / price rise / cancelled).
  - Recurring cost by category, and a timeline of changes in the last 12 months (new, price rise, cancelled).
  - Links to pages 2 and 4.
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

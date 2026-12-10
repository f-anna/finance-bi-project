"""Event-driven simulation of one persona's Erste and Revolut transactions.

Events (income, bills, purchases, transfers, trips) are generated with timestamps, then processed in time order
while account balances are tracked. Top-ups (Erste → Revolut) and currency exchanges happen when a balance
actually runs low, the way they do in the real data:
- Erste books a top-up as a card payment to "Revolut**NNNN*" a few seconds after the Revolut "Feltöltés",
  rounded to whole forints, and with a booking delay of a few days;
- the two legs of a Revolut exchange share one timestamp, with a 1% fee at weekends.
"""

from __future__ import annotations

import heapq
import itertools
import math
import random
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from finbi.generator import catalog
from finbi.generator.catalog import MERCHANTS_BY_GROUP, Merchant
from finbi.generator.personas import FixedCost, Household, Income, Persona, Subscription, Trip

ERSTE_COLUMNS = (
    "Felhasználónév", "Számlaszám", "Könyvelés dátuma", "Összeg", "Devizanem", "Partner név",
    "Partner IBAN száma", "Partner számlaszáma", "Partner bankkódja", "Tranzakcióazonosító", "Közlemény",
    "Tranzakció dátuma és ideje", "Kategória", "Cím", "Tranzakció típusa",
)
REVOLUT_COLUMNS = (
    "Típus", "Termék", "Kezdés dátuma", "Teljesítés dátuma", "Leírás", "Összeg", "Díj", "Pénznem", "State",
    "Egyenleg",
)
CURRENT, SAVINGS = "Folyószámla", "Megtakarítások"
DONE, REVERTED = "ELVÉGEZVE", "VISSZATÉRÍTVE"

# Erste booking delay of card payments (days), from the real export
_BOOKING_LAG = [(0, 2), (1, 2), (2, 30), (3, 23), (4, 21), (5, 16), (6, 3), (7, 2), (8, 1)]
_REVOLUT_TOPUP_MERCHANT_IDS = ("1493", "1036", "4737", "0589")


# ---------------------------------------------------------------------------------------------- formatting
def erste_amount(x: float) -> str:
    n = round(x)
    s = f"{abs(n):,}".replace(",", "\xa0")
    return f"-{s}" if n < 0 else s


def revolut_amount(x: float) -> str:
    x = round(x, 2)
    if abs(x - round(x)) < 0.005:
        return str(round(x))
    return f"{x:.2f}".rstrip("0").rstrip(".")


def erste_dt(t: datetime) -> str:
    return t.strftime("%Y.%m.%d %H:%M:%S")


def revolut_dt(t: datetime) -> str:
    return f"{t:%Y-%m-%d} {t.hour}:{t:%M:%S}"


def iban_from_account(account_no: str) -> str:
    """Hungarian IBAN for a 24-digit account number (giro format 8-8-8), with valid check digits."""
    bban = account_no.replace("-", "")
    check = 98 - int(bban + "1730" + "00") % 97  # H=17 U=30, check digits 00
    return f"HU{check:02d}{bban}"


# ---------------------------------------------------------------------------------------------- events
@dataclass(order=True)
class Event:
    t: datetime
    seq: int
    kind: str
    data: dict = field(compare=False)
    sim: Simulation | None = field(default=None, compare=False)


class EventQueue:
    """Time-ordered events, shared by the members of a household so their linked transfers interleave."""

    def __init__(self) -> None:
        self.heap: list[Event] = []
        self.seq = itertools.count()

    def push(self, sim: Simulation, t: datetime, kind: str, data: dict) -> None:
        heapq.heappush(self.heap, Event(t, next(self.seq), kind, data, sim))

    def run(self) -> None:
        while self.heap:
            ev = heapq.heappop(self.heap)
            getattr(ev.sim, f"_on_{ev.kind}")(ev.t, **ev.data)


class Simulation:
    def __init__(self, persona: Persona, start: date, end: date, seed: int, queue: EventQueue | None = None):
        self.p = persona
        self.start, self.end = start, end
        self.end_dt = datetime.combine(end, datetime.max.time()).replace(microsecond=0)
        self.rng = random.Random(seed)
        self.queue = queue or EventQueue()
        self.erste_rows: list[dict] = []
        self.revolut_rows: list[dict] = []
        self.erste_balance = persona.erste_opening_balance
        self.rev = {("HUF", CURRENT): 0.0, ("EUR", CURRENT): 0.0, ("GBP", CURRENT): 0.0, ("HUF", SAVINGS): 0.0}
        self.account_no = "11600006-" + self._digits(8) + "-" + self._digits(8)
        self.revolut_account = "12600016-" + self._digits(8) + "-" + self._digits(8)  # Revolut HU giro number

    # ------------------------------------------------------------------ helpers
    def _digits(self, n: int) -> str:
        return "".join(self.rng.choice("0123456789") for _ in range(n))

    def _iban(self) -> tuple[str, str]:
        """A random external counterparty account: (IBAN, giro account number)."""
        bban = self._digits(24)
        account = f"{bban[:8]}-{bban[8:16]}-{bban[16:]}"
        return iban_from_account(account), account

    def _txid(self) -> str:
        r = self.rng
        letters = "ABCDEFGHJKLMNPRSTUVZ"
        return r.choice(letters) + r.choice("0123456789") + r.choice(letters) + r.choice(letters) + self._digits(15)

    def _time_on(self, d: date, group: str = "") -> datetime:
        weights = catalog.HOUR_WEIGHTS.get(group, [0, 0, 0, 0, 0, 0, 1, 2, 3, 3, 3, 3, 4, 4, 3, 3, 4, 5, 5, 4, 3, 2, 1, 0])
        hour = self.rng.choices(range(24), weights=weights)[0]
        return datetime(d.year, d.month, d.day, hour, self.rng.randrange(60), self.rng.randrange(60))

    def _add(self, t: datetime, kind: str, **data) -> None:
        if datetime.combine(self.start, datetime.min.time()) <= t <= self.end_dt:
            self.queue.push(self, t, kind, data)

    def _has_revolut(self, d: date) -> bool:
        return self.p.revolut_since is not None and d >= self.p.revolut_since

    def _months(self):
        d = date(self.start.year, self.start.month, 1)
        while d <= self.end:
            yield d
            d = date(d.year + (d.month == 12), d.month % 12 + 1, 1)

    @staticmethod
    def _day(month: date, day: int) -> date:
        last = (date(month.year + (month.month == 12), month.month % 12 + 1, 1) - timedelta(days=1)).day
        return month.replace(day=min(day, last))

    def _booking_date(self, t: datetime) -> date:
        lag = self.rng.choices([d for d, _ in _BOOKING_LAG], weights=[w for _, w in _BOOKING_LAG])[0]
        b = t.date() + timedelta(days=lag)
        while b.weekday() >= 5:  # banks book on weekdays
            b += timedelta(days=1)
        return b

    # ------------------------------------------------------------------ planning
    def plan(self) -> None:
        p, r = self.p, self.rng
        for m in self._months():
            ym = f"{m:%Y.%m}"
            for inc in p.incomes:
                if (inc.start and m < inc.start) or (inc.end and m > inc.end):
                    continue
                amount = inc.amount * catalog.price_factor(m) ** 0.6 * (1 + r.uniform(-inc.jitter, inc.jitter))
                if inc.currency == "HUF":
                    amount = round(amount, -2) if inc.jitter else round(amount)
                else:
                    amount = round(amount, 2)
                d = self._day(m, inc.day)
                self._add(self._time_on(d).replace(hour=r.randint(6, 10)), "income", inc=inc, amount=amount, ym=ym)
            for fc in p.fixed_costs:
                if fc.start and m < fc.start:
                    continue
                amount = round(fc.amount * catalog.price_factor(m) ** 0.8)
                self._add(self._time_on(self._day(m, fc.day)), "fixed", fc=fc, amount=amount, ym=ym)
            # everyday spending
            days_in_month = (self._day(m, 31) - m).days + 1
            for group, (per_month, rev_share, mult) in p.spend.items():
                seasonal = 1.35 if m.month == 12 and group in ("online", "clothing", "entertainment", "kids") else 1.0
                n = self._poisson(per_month * seasonal)
                for _ in range(n):
                    d = m + timedelta(days=r.randrange(days_in_month))
                    if group == "kids" and d.month in (7, 8):
                        continue
                    merchant = r.choice(MERCHANTS_BY_GROUP[group])
                    bank = "revolut" if self._has_revolut(d) and r.random() < rev_share else "erste"
                    self._add(self._time_on(d, group), "purchase", merchant=merchant, mult=mult, bank=bank)
            # friends: small transfers in both directions
            for _ in range(self._poisson(p.friends_per_month)):
                d = m + timedelta(days=r.randrange(days_in_month))
                bank = "revolut" if self._has_revolut(d) and r.random() < 0.7 else "erste"
                direction = r.choice(["in", "out", "out"])
                amount = r.choice([1500, 2000, 2500, 3000, 4000, 5000, 6500, 8000, 10000, 15000])
                self._add(self._time_on(d), "friend", name=r.choice(catalog.FRIEND_NAMES), amount=amount,
                          bank=bank, direction=direction)
            # cash
            if r.random() < 0.45:
                self._add(self._time_on(m + timedelta(days=r.randrange(days_in_month))), "atm",
                          amount=r.choice([10000, 20000, 20000, 30000]))
            # Revolut savings pocket, freelancer flows
            if p.pocket_name and self._has_revolut(m):
                self._add(self._time_on(self._day(m, 11)).replace(hour=21), "pocket_in", amount=p.pocket_monthly)
            if p.revolut_to_erste_monthly and self._has_revolut(m):
                self._add(self._time_on(self._day(m, 2)).replace(hour=19), "rev_to_erste",
                          amount=round(p.revolut_to_erste_monthly * catalog.price_factor(m) ** 0.7, -3))
            # bank fees and interest
            if m.month == 2:
                self._add(datetime(m.year, 2, 6, 3, 0, 0), "erste_fee", fee_type="Díj / Kártya éves díj", amount=4990)
            if m.month in (3, 6, 9, 12):
                self._add(datetime(m.year, m.month, self._day(m, 31).day, 23, 0, 0), "interest")
        for trip in p.trips:
            self._plan_trip(trip)
        for sub in p.subscriptions:
            self._plan_subscription(sub)
        if p.revolut_since and p.user_id == "syn_eszter":
            self._add(datetime(2024, 3, 14, 10, 12, 5), "reward", amount=25000)

    def _plan_trip(self, trip: Trip) -> None:
        r = self.rng
        group = "trip_eur" if trip.currency == "EUR" else "trip_gbp"
        if self.p.pocket_name:
            self._add(self._time_on(trip.start - timedelta(days=3)).replace(hour=20), "pocket_out", amount=None)
        # exchange the expected budget a few days before departure
        budget = trip.days * trip.daily_purchases * 25 * trip.budget_multiplier
        self._add(self._time_on(trip.start - timedelta(days=2)).replace(hour=19), "exchange_buy",
                  currency=trip.currency, amount=round(budget, -1))
        booking, median, sigma = catalog.TRIP_BOOKINGS[trip.currency]
        self._add(self._time_on(trip.start - timedelta(days=r.randint(20, 45))), "rev_pay",
                  desc=booking, currency=trip.currency,
                  amount=round(median * trip.days / 3 * math.exp(r.gauss(0, sigma)), 2))
        for i in range(trip.days):
            d = trip.start + timedelta(days=i)
            for _ in range(self._poisson(trip.daily_purchases)):
                merchant = r.choice(MERCHANTS_BY_GROUP[group])
                self._add(self._time_on(d, "restaurant"), "purchase", merchant=merchant,
                          mult=trip.budget_multiplier, bank="revolut")

    def _plan_subscription(self, sub: Subscription) -> None:
        merchant = catalog.MERCHANTS_BY_KEY[sub.merchant]
        first = sub.prices[0][0]
        for m in self._months():
            if m < date(first.year, first.month, 1) or (sub.end and m > sub.end):
                continue
            if sub.cadence == "yearly" and m.month != first.month:
                continue
            d = self._day(m, sub.day) + timedelta(days=self.rng.choice([0, 0, 0, 1, -1]))
            price = next(p for since, p in reversed(sub.prices) if since <= d) if d >= first else sub.prices[0][1]
            bank = "revolut" if sub.bank == "revolut" or (sub.moved_to_revolut and d >= sub.moved_to_revolut) else "erste"
            if bank == "revolut" and not self._has_revolut(d):
                bank = "erste"
            self._add(self._time_on(d, "subscription"), "subscription", merchant=merchant, price=price, bank=bank)

    def _poisson(self, lam: float) -> int:
        # Knuth; lam is small here
        L, k, p = math.exp(-lam), 0, 1.0
        while True:
            p *= self.rng.random()
            if p <= L:
                return k
            k += 1

    # ------------------------------------------------------------------ processing
    def run(self) -> tuple[list[dict], list[dict]]:
        self.plan()
        self.queue.run()
        return self.erste_rows, self.revolut_rows

    # Erste rows
    def _erste(self, t: datetime | None, amount: float, typ: str, category: str, partner: str = "", city: str = "",
               memo: str = "", transfer: bool = False, booking: date | None = None, partner_iban: tuple[str, str] | None = None,
               duplicate: bool = False) -> None:
        amount = round(amount)
        booking = booking or (t.date() if t else None)
        if booking > self.end:
            return
        iban, acct = partner_iban if partner_iban else (("", "") if not transfer else self._iban())
        row = {
            "Felhasználónév": self.p.erste_account_name, "Számlaszám": self.account_no,
            "Könyvelés dátuma": booking.strftime("%Y.%m.%d"), "Összeg": erste_amount(amount), "Devizanem": "HUF",
            "Partner név": partner, "Partner IBAN száma": iban, "Partner számlaszáma": acct, "Partner bankkódja": "",
            "Tranzakcióazonosító": self._txid() if transfer else "", "Közlemény": memo,
            "Tranzakció dátuma és ideje": erste_dt(t) if t else "", "Kategória": category, "Cím": city,
            "Tranzakció típusa": typ,
        }
        self.erste_balance += amount
        self.erste_rows.append(row)
        if duplicate:
            self.erste_rows.append(dict(row))
            self.erste_balance += amount

    # Revolut rows
    def _revolut(self, t: datetime, typ: str, desc: str, amount: float, currency: str = "HUF", product: str = CURRENT,
                 fee: float = 0.0, state: str = DONE, completion: datetime | None = None) -> None:
        key = (currency, product)
        if state == DONE:
            self.rev[key] = round(self.rev[key] + amount - fee, 2)
            completion = min(completion or t, self.end_dt)
        self.revolut_rows.append({
            "Típus": typ, "Termék": product, "Kezdés dátuma": revolut_dt(t),
            "Teljesítés dátuma": revolut_dt(completion) if state == DONE else "",
            "Leírás": desc, "Összeg": revolut_amount(amount), "Díj": revolut_amount(fee), "Pénznem": currency,
            "State": state, "Egyenleg": revolut_amount(self.rev[key]) if state == DONE else "",
        })

    def _topup(self, t: datetime, amount: float) -> None:
        """Erste card → Revolut HUF top-up. Revolut first, Erste charges seconds later and books days later."""
        self._revolut(t, "Feltöltés", f"*{self.p.card_digits}-os feltöltés", amount)
        te = t + timedelta(seconds=self.rng.randint(5, 45))
        if self.rng.random() < 0.01:   # Erste side lost: shows up as an unmatched transfer
            return
        merchant_id = self.rng.choice(_REVOLUT_TOPUP_MERCHANT_IDS)
        self._erste(te, -amount, "Bankkártya használat", "Finanszírozás", f"Revolut**{merchant_id}*",
                    city=self.rng.choice(["Vilnius", "Dublin"]), booking=self._booking_date(te))

    def _ensure_revolut_huf(self, t: datetime, needed: float) -> None:
        bal = self.rev[("HUF", CURRENT)]
        if bal >= needed:
            return
        if self.rng.random() < 0.7:     # planned, round top-up a little earlier
            gap = needed - bal + self.p.revolut_min_balance
            amount = next((a for a in self.p.topup_amounts if a >= gap), math.ceil(gap / 10000) * 10000)
            self._topup(t - timedelta(minutes=self.rng.randint(2, 90)), amount)
        else:                           # paying at the till: Revolut pulls exactly the shortfall
            self._topup(t - timedelta(seconds=self.rng.randint(8, 30)), round(needed - bal, 2))

    def _exchange(self, t: datetime, buy: str, amount_fx: float, sell_fx: bool = False) -> None:
        """HUF → `buy` (or `buy` → HUF when sell_fx). Two rows with an identical timestamp."""
        mid = catalog.mid_rate(buy, t.date()) * (1 + self.rng.gauss(0, 0.003))
        weekend = t.weekday() >= 5
        spread = self.rng.uniform(0.0005, 0.003) + (0.005 if weekend else 0)
        if not sell_fx:
            rate = mid * (1 + spread)
            huf = round(amount_fx * rate, 2)
            fee = round(huf * 0.01, 2) if weekend else 0.0
            desc = f"Devizaváltás {buy} pénznemre"
            self._ensure_revolut_huf(t, huf + fee)
            self._revolut(t, "Átváltás", desc, amount_fx, currency=buy)
            self._revolut(t, "Átváltás", desc, -huf, fee=fee)
        else:
            rate = mid * (1 - spread)
            huf = round(amount_fx * rate, 2)
            fee = round(amount_fx * 0.01, 2) if weekend else 0.0
            desc = "Devizaváltás HUF pénznemre"
            self._revolut(t, "Átváltás", desc, -amount_fx, currency=buy, fee=fee)
            self._revolut(t, "Átváltás", desc, huf)

    # handlers -----------------------------------------------------------
    def _on_income(self, t: datetime, inc: Income, amount: float, ym: str) -> None:
        memo = inc.memo.format(ym=ym)
        if inc.currency == "HUF":
            self._erste(t, amount, inc.erste_type, inc.category, inc.partner, memo=memo, transfer=True)
        else:
            self._revolut(t, "Átutalás", f"Átutalás tőle: {inc.partner}", amount, currency=inc.currency)
            if self.p.eur_to_huf_monthly:
                when = t + timedelta(days=self.rng.randint(1, 4), hours=self.rng.randint(0, 6))
                self._add(when, "exchange_sell", currency=inc.currency, share=self.rng.uniform(0.75, 0.95))

    def _on_fixed(self, t: datetime, fc: FixedCost, amount: float, ym: str) -> None:
        if fc.erste_type == "Bankkártya használat":
            self._erste(t, -amount, fc.erste_type, fc.category, "BKK AUTOMATA", city="BUDAPEST", booking=self._booking_date(t))
            return
        self._erste(t, -amount, fc.erste_type, fc.category, fc.partner, memo=fc.memo.format(ym=ym), transfer=True)
        if "bankon kívül" in fc.erste_type:
            self._erste(None, -min(1200, max(150, amount * 0.003)), "Díj / Eseti forint átutalás bankon kívül - elektronikus",
                        "Díjak", booking=t.date())

    def _on_purchase(self, t: datetime, merchant: Merchant, mult: float, bank: str) -> None:
        r = self.rng
        amount = merchant.median * mult * math.exp(r.gauss(0, merchant.sigma))
        if merchant.currency == "HUF":
            amount *= catalog.price_factor(t.date())
        if bank == "erste":
            huf = amount if merchant.currency == "HUF" else amount * catalog.mid_rate(merchant.currency, t.date()) * 1.01
            huf = max(100, round(huf))
            category = "Besorolatlan" if r.random() < 0.03 else merchant.erste_category
            refund = r.random() < 0.004
            self._erste(t, -huf, "Bankkártya használat", category, r.choice(merchant.erste_names), city=merchant.city,
                        booking=self._booking_date(t), duplicate=r.random() < 0.002)
            if refund:
                tr = t + timedelta(days=r.randint(3, 10))
                self._erste(tr, huf, "Bankkártya használat", "Visszatérítés", merchant.erste_names[0], city=merchant.city,
                            booking=self._booking_date(tr))
            return
        # Revolut
        if merchant.currency != "HUF" and merchant.group.startswith("trip"):
            cur = merchant.currency
            amt = round(max(1.0, amount), 2)
            if self.rev[(cur, CURRENT)] < amt:
                self._exchange(t - timedelta(seconds=r.randint(10, 40)), cur, round(amt - self.rev[(cur, CURRENT)] + 20, -1))
        else:
            cur = "HUF"
            amt = amount * catalog.mid_rate(merchant.currency, t.date()) * 1.004 if merchant.currency != "HUF" else amount
            amt = round(amt, 2) if merchant.currency != "HUF" else max(100, round(amt))
            self._ensure_revolut_huf(t, amt)
        completion = t + timedelta(days=r.choices([0, 1, 2], weights=[78, 20, 2])[0], hours=r.randint(0, 20))
        if r.random() < 0.006:
            self._revolut(t, "Kártyás fizetés", merchant.revolut_name, -amt, currency=cur, state=REVERTED)
            return
        self._revolut(t, "Kártyás fizetés", merchant.revolut_name, -amt, currency=cur, completion=completion)
        if r.random() < 0.005:
            tr = t + timedelta(days=r.randint(2, 6))
            self._add(tr, "rev_refund", desc=merchant.revolut_name, amount=amt, currency=cur)
        if cur == "HUF" and self.rev[("HUF", CURRENT)] < self.p.revolut_min_balance and r.random() < 0.7:
            amount_top = self.rng.choice(self.p.topup_amounts)
            self._topup(t + timedelta(minutes=r.randint(5, 180)), amount_top)

    def _on_subscription(self, t: datetime, merchant: Merchant, price: float, bank: str) -> None:
        r = self.rng
        code = "".join(r.choice("ABCDEFGHJKLMNPQRSTUVWXYZ0123456789") for _ in range(7))
        if bank == "erste":
            huf = price if merchant.currency == "HUF" else price * catalog.mid_rate(merchant.currency, t.date()) * 1.01
            raw = r.choice(merchant.erste_names).format(code=code)
            self._erste(t, -round(huf), "Bankkártya használat", merchant.erste_category, raw, city=merchant.city,
                        booking=self._booking_date(t))
            return
        if merchant.currency == "HUF":
            amt = price
        else:  # charged in USD/EUR, paid from the HUF pocket: the forint amount changes every month
            amt = round(price * catalog.mid_rate(merchant.currency, t.date()) * 1.004, 2)
        self._ensure_revolut_huf(t, amt)
        self._revolut(t, "Kártyás fizetés", merchant.revolut_name, -amt,
                      completion=t + timedelta(days=r.choices([0, 1], weights=[80, 20])[0], hours=r.randint(0, 12)))

    def _on_rev_refund(self, t: datetime, desc: str, amount: float, currency: str) -> None:
        self._revolut(t, "Kártyás visszatérítés", desc, amount, currency=currency,
                      completion=t + timedelta(days=self.rng.randint(1, 2)))

    def _on_rev_pay(self, t: datetime, desc: str, currency: str, amount: float) -> None:
        if not self._has_revolut(t.date()):
            return
        if self.rev[(currency, CURRENT)] < amount:
            self._exchange(t - timedelta(minutes=2), currency, round(amount - self.rev[(currency, CURRENT)] + 5, 0))
        self._revolut(t, catalog.REV_PAY_TYPE, desc, -amount, currency=currency)

    def _on_friend(self, t: datetime, name: str, amount: float, bank: str, direction: str) -> None:
        if bank == "revolut":
            if direction == "in":
                self._revolut(t, "Átutalás", f"Átutalás tőle: {name}", amount)
            else:
                self._ensure_revolut_huf(t, amount)
                self._revolut(t, "Átutalás", f"Átutalás neki: {name}", -amount)
            return
        if direction == "in":
            self._erste(t, amount, "Azonnali forint átutalás", "Egyéb bevétel", name, memo=self.rng.choice(["", "köszi", "vacsora", "jegy"]), transfer=True)
        else:
            self._erste(t, -amount, "Azonnali forint átutalás bankon kívül - elektronikus", "Besorolatlan", name.title(),
                        memo=self.rng.choice(["", "pizza", "ajándék", "mozi"]), transfer=True)
            self._erste(None, -150, "Díj / Eseti forint átutalás bankon kívül - elektronikus", "Díjak", booking=t.date())

    def _on_atm(self, t: datetime, amount: float) -> None:
        self._erste(t, -amount, "Bankkártya használat - ATM", self.rng.choice(["Készpénzfelvétel", "ATM pénzfelvétel"]),
                    city="BUDAPEST", booking=self._booking_date(t))
        if self.rng.random() < 0.3:
            self._erste(None, -min(1000, round(amount * 0.006 + 150)), "Díj / Készpénzfelvétel ATM-en", "Díjak", booking=self._booking_date(t))

    def _on_erste_fee(self, t: datetime, fee_type: str, amount: float) -> None:
        self._erste(None, -amount, fee_type, "Díjak", booking=t.date())

    def _on_interest(self, t: datetime) -> None:
        interest = round(max(0.0, self.erste_balance) * 0.0005)
        if interest >= 10:
            self._erste(None, interest, "Kamat", "Megtakarításból származó bevétel", booking=t.date())
            self._erste(None, -round(interest * 0.15), "Kamatot terhelő adók", "Egyéb adók és járulékok", booking=t.date())

    def _on_pocket_in(self, t: datetime, amount: float) -> None:
        self._ensure_revolut_huf(t, amount + 2000)
        desc = f"HUF {self.p.pocket_name} összeg átutalása a(z) HUF nevű személytől a Zsebekbe"
        self._revolut(t, "Átutalás", desc, -amount)
        self._revolut(t, "Átutalás", desc, amount, product=SAVINGS)

    def _on_pocket_out(self, t: datetime, amount: float | None) -> None:
        if not self._has_revolut(t.date()):
            return
        amount = amount or round(self.rev[("HUF", SAVINGS)] * self.rng.uniform(0.5, 0.9), -3)
        if amount <= 0:
            return
        self._revolut(t, "Átutalás", "Pénzkivétel a Zsebből", -amount, product=SAVINGS)
        self._revolut(t, "Átutalás", "Pénzkivétel a Zsebből", amount)

    def _on_exchange_buy(self, t: datetime, currency: str, amount: float) -> None:
        if self._has_revolut(t.date()):
            self._exchange(t, currency, amount)

    def _on_exchange_sell(self, t: datetime, currency: str, share: float) -> None:
        amount = round(self.rev[(currency, CURRENT)] * share, 2)
        if amount > 1:
            self._exchange(t, currency, amount, sell_fx=True)

    def _on_rev_to_erste(self, t: datetime, amount: float) -> None:
        self._ensure_revolut_huf(t, amount)
        self._revolut(t, "Átutalás", f"Átutalás neki: {self.p.revolut_name}", -amount)
        te = t + timedelta(seconds=self.rng.randint(20, 120))
        category = self.rng.choice(["Más bankoknál lévő saját számlák közötti átvezetés", "Egyéb bevétel"])
        sender = unicodedata.normalize("NFKD", self.p.revolut_name).encode("ascii", "ignore").decode()
        self._erste(te, amount, "Azonnali forint átutalás", category, sender, memo="", transfer=True,
                    partner_iban=(iban_from_account(self.revolut_account), self.revolut_account))

    def _on_hh_transfer(self, t: datetime, to: Simulation, amount: float, channel: str, memo: str) -> None:
        """Transfer to another member of the household: one row in each member's export."""
        if channel == "revolut":
            self._ensure_revolut_huf(t, amount)
            self._revolut(t, "Átutalás", f"Átutalás neki: {to.p.revolut_name}", -amount)
            to._revolut(t, "Átutalás", f"Átutalás tőle: {self.p.revolut_name}", amount)
            return
        same_bank = "bankon belül"  # both members bank with Erste
        self._erste(t, -amount, f"Azonnali forint átutalás {same_bank} - elektronikus", "Besorolatlan",
                    to.p.owner_name.title(), memo=memo, transfer=True,
                    partner_iban=(iban_from_account(to.account_no), to.account_no))
        to._erste(t + timedelta(seconds=self.rng.randint(1, 20)), amount, "Azonnali forint átutalás", "Egyéb bevétel",
                  self.p.owner_name, memo=memo, transfer=True,
                  partner_iban=(iban_from_account(self.account_no), self.account_no))

    def _on_reward(self, t: datetime, amount: float) -> None:
        if self._has_revolut(t.date()):
            self._revolut(t, "Jutalom", "Ajánlási jutalom", amount)


def simulate(persona: Persona, start: date, end: date, seed: int) -> tuple[list[dict], list[dict]]:
    return Simulation(persona, start, end, seed).run()


def simulate_household(household: Household, personas: dict[str, Persona], start: date, end: date,
                       seeds: dict[str, int]) -> dict[str, tuple[list[dict], list[dict]]]:
    """Simulate the members together on one event queue and add the transfers between them."""
    queue = EventQueue()
    sims = {u: Simulation(personas[u], start, end, seeds[u], queue) for u in household.members}
    for sim in sims.values():
        sim.plan()
    rng = random.Random(seeds[household.members[0]] ^ 0x5EED)
    for flow in household.flows:
        payer, payee = sims[flow.payer], sims[flow.payee]
        for m in payer._months():
            if flow.start and m < flow.start:
                continue
            if flow.kind == "contribution":
                amount = round(flow.amount * catalog.price_factor(m) ** 0.8, -3)
                payer._add(payer._time_on(payer._day(m, flow.day)).replace(hour=rng.randint(7, 21)), "hh_transfer",
                           to=payee, amount=amount, channel=flow.channel, memo=flow.memo.format(ym=f"{m:%Y.%m}"))
            else:  # "split": paying back half of a shared bill, in either direction
                for _ in range(payer._poisson(flow.per_month)):
                    a, b = (payer, payee) if rng.random() < 0.5 else (payee, payer)
                    d = m + timedelta(days=rng.randrange(28))
                    channel = "revolut" if a._has_revolut(d) and b._has_revolut(d) else "erste"
                    amount = rng.choice([1800, 2500, 3200, 4500, 6000, 7500, 9000, 12500])
                    a._add(a._time_on(d, "restaurant"), "hh_transfer", to=b, amount=amount, channel=channel,
                           memo=rng.choice(["vacsora fele", "bevásárlás", "mozi", "rezsi rész", ""]))
    queue.run()
    return {u: (sim.erste_rows, sim.revolut_rows) for u, sim in sims.items()}

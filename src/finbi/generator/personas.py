"""Synthetic users. Each persona describes accounts, income, fixed costs and spending habits.

`spend` maps a spending group to (purchases per month, share paid with Revolut once the user has Revolut,
amount multiplier). The amounts scale with the price level over time (catalog.price_factor).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date


@dataclass(frozen=True)
class Income:
    partner: str
    amount: float               # HUF (or EUR when currency == "EUR")
    day: int                    # day of month
    erste_type: str = "Csoportos átutalás"
    category: str = "Fizetés"
    memo: str = "Munkabér {ym}"
    currency: str = "HUF"       # EUR income arrives on Revolut
    start: date | None = None
    end: date | None = None
    jitter: float = 0.03        # relative month-to-month variation


@dataclass(frozen=True)
class FixedCost:
    partner: str
    amount: float
    day: int
    erste_type: str
    category: str
    memo: str = ""
    start: date | None = None


@dataclass(frozen=True)
class Subscription:
    """A recurring card charge. `prices` lists (valid from, price) in the merchant's currency, oldest first."""
    merchant: str                         # catalog.Merchant key
    prices: tuple[tuple[date, float], ...]
    day: int                              # billing day of month (the charge drifts ±1 day)
    bank: str = "erste"                   # "erste" or "revolut"
    end: date | None = None               # cancelled after this date
    moved_to_revolut: date | None = None  # payment card switched from Erste to Revolut
    cadence: str = "monthly"              # "monthly" or "yearly"


@dataclass(frozen=True)
class Trip:
    start: date
    days: int
    currency: str               # EUR / GBP
    daily_purchases: float = 5
    budget_multiplier: float = 1.0


@dataclass(frozen=True)
class Persona:
    user_id: str
    owner_name: str                     # account holder, as it appears in transfers ("Átutalás neki: …")
    erste_account_name: str
    revolut_since: date | None          # None = no Revolut
    erste_opening_balance: float
    incomes: tuple[Income, ...]
    fixed_costs: tuple[FixedCost, ...]
    spend: dict[str, tuple[float, float, float]]
    topup_amounts: tuple[int, ...] = (5000, 10000, 15000, 20000)
    revolut_min_balance: float = 8000   # top up from Erste below this
    pocket_name: str | None = None      # Revolut savings pocket ("Zseb")
    pocket_monthly: float = 0
    trips: tuple[Trip, ...] = ()
    subscriptions: tuple[Subscription, ...] = ()
    friends_per_month: float = 1.5      # small transfers to/from friends
    eur_to_huf_monthly: bool = False    # freelancer: exchanges EUR income to HUF
    revolut_to_erste_monthly: float = 0  # HUF moved back to Erste each month (rent, taxes)
    card_digits: str = "0000"           # last 4 digits of the Erste card, shown in Revolut top-ups
    extra: dict = field(default_factory=dict)

    @property
    def revolut_name(self) -> str:
        """Revolut shows names in Western order ("ESZTER NAGY"); Erste in Hungarian order ("NAGY ESZTER")."""
        family, *given = self.owner_name.split()
        return " ".join([*given, family])


@dataclass(frozen=True)
class HouseholdFlow:
    kind: str                   # "contribution" (fixed monthly share) or "split" (paying back shared bills)
    payer: str
    payee: str
    amount: float = 0           # contribution, HUF at 2023-01 prices
    day: int = 1
    channel: str = "erste"      # "erste" (Erste → Erste) or "revolut" (Revolut → Revolut)
    memo: str = ""
    per_month: float = 0        # split: transfers per month
    start: date | None = None


@dataclass(frozen=True)
class Household:
    household_id: str
    members: tuple[str, ...]
    flows: tuple[HouseholdFlow, ...] = ()


PERSONAS: dict[str, Persona] = {
    # University student: Erste only, low amounts, parents send money
    "syn_diak": Persona(
        user_id="syn_diak",
        owner_name="KISS BENCE",
        erste_account_name="Erste Start Számlacsomag",
        revolut_since=None,
        erste_opening_balance=380_000,
        incomes=(
            Income("ALMA EGYETEM GAZDASAGI IG.", 42_000, 12, category="Egyéb bevétel", memo="Ösztöndíj {ym}"),
            Income("KISS GÁBOR", 70_000, 1, erste_type="Azonnali forint átutalás", category="Egyéb bevétel", memo="zsebpénz", jitter=0.0),
            Income("CSILLAG DIAKSZOVETKEZET", 96_000, 8, memo="Diákmunka {ym}", start=date(2023, 9, 1), jitter=0.25),
        ),
        fixed_costs=(
            FixedCost("FENYO KOLLEGIUM", 28_000, 5, "Azonnali forint átutalás bankon kívül - elektronikus", "Besorolatlan", "kollégiumi díj {ym}"),
            FixedCost("BKK ZRT", 3_450, 2, "Bankkártya használat", "Közösségi közlekedés"),
        ),
        spend={
            "grocery": (13, 0, 0.45), "restaurant": (7, 0, 0.7), "transport": (3, 0, 1.0), "entertainment": (2, 0, 0.8),
            "online": (1.2, 0, 0.6), "clothing": (0.6, 0, 0.7), "drugstore": (1.5, 0, 0.7),
            "health": (0.3, 0, 1.0),
        },
        subscriptions=(
            Subscription("Spotify", ((date(2023, 1, 1), 990), (date(2025, 2, 1), 1190)), day=7),
            Subscription("YouTube Premium", ((date(2023, 9, 1), 1690),), day=21, end=date(2024, 6, 30)),
            Subscription("Duolingo", ((date(2024, 9, 1), 24990), (date(2025, 9, 1), 27990)), day=3, cadence="yearly"),
            Subscription("ChatGPT", ((date(2025, 3, 1), 20),), day=16, end=date(2025, 11, 30)),
        ),
        friends_per_month=2.5,
        card_digits="2816",
    ),
    # Couple sharing a household. Eszter pays rent and utilities from Erste; Ákos buys most groceries and fuel
    # and pays his share of the fixed costs to Eszter every month. They split smaller bills via Revolut.
    "syn_eszter": Persona(
        user_id="syn_eszter",
        owner_name="NAGY ESZTER",
        erste_account_name="Erste Prémium Számlacsomag",
        revolut_since=date(2023, 6, 1),
        erste_opening_balance=520_000,
        incomes=(
            Income("NAPFENY SZOFTVER KFT", 640_000, 10, memo="Munkabér {ym}", jitter=0.02),
            Income("MAGYAR ALLAMKINCSTAR", 26_600, 15, category="Egyéb bevétel", memo="Családi pótlék", jitter=0.0),
        ),
        fixed_costs=(
            FixedCost("FOBERLO KFT", 245_000, 3, "Azonnali forint átutalás bankon kívül - elektronikus", "Besorolatlan", "lakbér {ym}"),
            FixedCost("MVM NEXT ENERGIAKERESKEDO", 18_500, 20, "Csoportos beszedés", "Egyéb lakhatás"),
            FixedCost("FOVAROSI VIZMUVEK", 7_900, 22, "Csoportos beszedés", "Egyéb lakhatás"),
            FixedCost("MAGYAR TELEKOM NYRT", 14_990, 18, "Csoportos beszedés", "Elektronikus média és internet"),
            FixedCost("ALLIANZ HUNGARIA", 9_800, 12, "Csoportos beszedés", "Egyéb lakhatás", "lakásbiztosítás"),
        ),
        spend={
            "grocery": (6, 0.3, 1.1), "restaurant": (5, 0.7, 1.1), "transport": (3, 0.4, 1.0),
            "entertainment": (1.5, 0.6, 1.3), "online": (2, 0.8, 1.0), "clothing": (1.3, 0.3, 1.2),
            "drugstore": (2.5, 0.2, 1.1), "health": (0.8, 0.0, 1.2), "home": (0.8, 0.2, 1.0), "kids": (2, 0.0, 1.0),
        },
        topup_amounts=(10000, 20000, 30000, 50000),
        revolut_min_balance=15_000,
        pocket_name="Nyaralás",
        pocket_monthly=30_000,
        trips=(
            Trip(date(2023, 7, 22), 8, "EUR", 4, 1.6), Trip(date(2024, 7, 13), 9, "EUR", 4, 1.6),
            Trip(date(2024, 12, 27), 3, "EUR", 3, 1.2), Trip(date(2025, 7, 19), 8, "EUR", 4, 1.7),
            Trip(date(2026, 7, 11), 9, "EUR", 4, 1.7),
        ),
        subscriptions=(
            Subscription("Netflix", ((date(2023, 1, 1), 3490), (date(2024, 3, 1), 3990), (date(2026, 2, 1), 4490)), day=18,
                         moved_to_revolut=date(2023, 9, 1)),
            Subscription("Disney+", ((date(2024, 1, 1), 2990),), day=9, bank="revolut", end=date(2025, 1, 31)),
            Subscription("Google One", ((date(2023, 6, 1), 699), (date(2025, 5, 1), 799)), day=26, bank="revolut"),
            Subscription("Life1 Fitness", ((date(2025, 1, 1), 21900), (date(2026, 1, 1), 23900)), day=1),
        ),
        friends_per_month=0.8,
        card_digits="7351",
    ),
    "syn_akos": Persona(
        user_id="syn_akos",
        owner_name="KOVÁCS ÁKOS",
        erste_account_name="Erste EgySzámla Díjcsomag",
        revolut_since=date(2024, 2, 1),
        erste_opening_balance=280_000,
        incomes=(Income("DUNAMENTI LOGISZTIKA ZRT", 455_000, 5, memo="Munkabér {ym}", jitter=0.02),),
        fixed_costs=(
            FixedCost("YETTEL MAGYARORSZAG ZRT", 8_990, 14, "Csoportos beszedés", "Elektronikus média és internet"),
            FixedCost("GENERALI BIZTOSITO ZRT", 11_400, 8, "Csoportos beszedés", "Egyéb lakhatás", "kgfb"),
        ),
        spend={
            "grocery": (11, 0.2, 1.45), "restaurant": (3, 0.5, 1.2), "transport": (1.5, 0.4, 1.0), "fuel": (3, 0.0, 1.0),
            "entertainment": (1, 0.5, 1.2), "online": (1.5, 0.6, 1.2), "clothing": (0.6, 0.2, 1.2),
            "home": (0.5, 0.0, 1.2),
        },
        topup_amounts=(10000, 20000),
        revolut_min_balance=10_000,
        trips=(
            Trip(date(2024, 7, 13), 9, "EUR", 2, 1.4), Trip(date(2025, 7, 19), 8, "EUR", 2, 1.4),
            Trip(date(2026, 7, 11), 9, "EUR", 2, 1.4),
        ),
        subscriptions=(
            Subscription("Spotify", ((date(2023, 1, 1), 1690), (date(2025, 6, 1), 1990)), day=12),
            Subscription("HBO Max", ((date(2023, 3, 1), 2990),), day=23, end=date(2024, 8, 31)),
            Subscription("Microsoft 365", ((date(2023, 5, 1), 29990), (date(2025, 5, 1), 34990)), day=11, cadence="yearly"),
        ),
        friends_per_month=0.8,
        card_digits="4418",
    ),
    # Freelancer: EUR invoices paid to Revolut, exchanged to HUF; rent and taxes from Erste
    "syn_szabaduszo": Persona(
        user_id="syn_szabaduszo",
        owner_name="TÓTH DÁNIEL",
        erste_account_name="Erste EgySzámla Díjcsomag",
        revolut_since=date(2023, 1, 1),
        erste_opening_balance=650_000,
        incomes=(
            Income("NORDLICHT DIGITAL GMBH", 2_300, 5, currency="EUR", memo="Invoice {ym}", jitter=0.15),
            Income("PIXELHAZ KFT", 150_000, 25, erste_type="Azonnali forint átutalás", category="Egyéb bevétel",
                   memo="számla {ym}", start=date(2024, 3, 1), jitter=0.3),
        ),
        fixed_costs=(
            FixedCost("FOBERLO BT", 210_000, 4, "Azonnali forint átutalás bankon kívül - elektronikus", "Besorolatlan", "bérleti díj {ym}"),
            FixedCost("NAV SZJA BEVETELI SZAMLA", 95_000, 12, "Azonnali forint átutalás bankon kívül - elektronikus", "Egyéb adók és járulékok", "szja előleg {ym}"),
            FixedCost("MVM NEXT ENERGIAKERESKEDO", 14_000, 20, "Csoportos beszedés", "Egyéb lakhatás"),
            FixedCost("DIGI KFT", 6_990, 18, "Csoportos beszedés", "Elektronikus média és internet"),
        ),
        spend={
            "grocery": (13, 0.7, 1.15), "restaurant": (14, 0.9, 1.35), "transport": (4, 0.8, 1.0), "entertainment": (2, 0.8, 1.0),
            "online": (2, 0.9, 1.2), "clothing": (0.8, 0.6, 1.0), "drugstore": (1.5, 0.5, 1.0),
            "health": (0.4, 0.3, 1.0), "home": (0.5, 0.6, 1.0),
        },
        topup_amounts=(10000, 20000),
        revolut_min_balance=20_000,
        pocket_name="Vésztartalék",
        pocket_monthly=50_000,
        trips=(
            Trip(date(2023, 10, 13), 3, "EUR", 5, 1.2), Trip(date(2024, 5, 9), 5, "GBP", 6, 1.3),
            Trip(date(2025, 3, 21), 3, "EUR", 5, 1.2), Trip(date(2026, 4, 17), 4, "EUR", 5, 1.3),
        ),
        subscriptions=(
            Subscription("ChatGPT", ((date(2023, 2, 1), 20),), day=9, bank="revolut"),
            Subscription("GitHub Copilot", ((date(2024, 2, 1), 10),), day=14, bank="revolut"),
            Subscription("Adobe Creative Cloud", ((date(2023, 1, 1), 24.59), (date(2024, 5, 1), 26.43)), day=19,
                         bank="revolut", end=date(2025, 6, 30)),
            Subscription("Spotify", ((date(2023, 1, 1), 1690), (date(2025, 6, 1), 1990)), day=2, bank="revolut"),
            Subscription("Netflix", ((date(2023, 1, 1), 3490), (date(2024, 3, 1), 3990), (date(2026, 2, 1), 4490)), day=27,
                         bank="revolut"),
            Subscription("Google One", ((date(2023, 1, 1), 2490),), day=5, bank="revolut"),
        ),
        friends_per_month=1.5,
        eur_to_huf_monthly=True,
        revolut_to_erste_monthly=420_000,
        card_digits="5094",
    ),
}


# Members of one household are simulated together; everyone else is a household of one.
HOUSEHOLDS: dict[str, Household] = {
    "hh_nagy_kovacs": Household(
        household_id="hh_nagy_kovacs",
        members=("syn_eszter", "syn_akos"),
        flows=(
            HouseholdFlow("contribution", payer="syn_akos", payee="syn_eszter", amount=145_000, day=6,
                          channel="erste", memo="közös költség {ym}"),
            HouseholdFlow("split", payer="syn_akos", payee="syn_eszter", per_month=2.5),
        ),
    ),
}


def household_of(user_id: str) -> Household:
    for hh in HOUSEHOLDS.values():
        if user_id in hh.members:
            return hh
    return Household(household_id=f"hh_{user_id}", members=(user_id,))

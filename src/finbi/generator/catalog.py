"""Static reference data for the synthetic generator.

Merchant spellings, Erste categories and transaction types are modelled on the real Erste and Revolut exports.
The same merchant appears under several raw names (terminal ids, legal names, ASCII-fied accents), so the
cleaning layer has real normalisation work to do.
All people and employers are fictional.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from itertools import pairwise


@dataclass(frozen=True)
class Merchant:
    key: str                      # canonical name (what the cleaning layer should arrive at)
    group: str                    # spending group used by the personas
    erste_category: str           # category Erste would assign
    erste_names: tuple[str, ...]  # raw "Partner név" variants on Erste card payments
    revolut_name: str             # "Leírás" on Revolut
    city: str = "BUDAPEST"        # Erste "Cím"
    median: float = 3000          # typical amount in HUF at 2023-01 prices
    sigma: float = 0.5            # log-normal spread
    currency: str = "HUF"         # merchants abroad charge EUR / GBP


M = Merchant
MERCHANTS: tuple[Merchant, ...] = (
    # --- groceries ---
    M("Tesco", "grocery", "Élelmiszer", ("TESCO 4123 BUDAPEST", "TESCO ARUHAZ 41023", "Tesco Global Zrt"), "Tesco", median=7800, sigma=0.7),
    M("Lidl", "grocery", "Élelmiszer", ("LIDL 0123", "LIDL MAGYARORSZAG BT"), "Lidl", median=6900, sigma=0.6),
    M("SPAR", "grocery", "Élelmiszer", ("SPAR MAGYARORSZAG KFT", "SPAR 5440", "SPAR PARTNER BARTO'K C"), "SPAR Food & Fuel", median=4200, sigma=0.7),
    M("Aldi", "grocery", "Élelmiszer", ("ALDI 058.", "ALDI MAGYARORSZAG"), "ALDI", median=6500, sigma=0.6),
    M("CBA", "grocery", "Élelmiszer", ("CBA PRIMA KOSSUTH", "CBA 0412"), "CBA", median=2600, sigma=0.6),
    M("Penny", "grocery", "Élelmiszer", ("PENNY MARKET 1121", "PENNY MARKET KFT"), "Penny", median=4100, sigma=0.6),
    M("Family Shop", "grocery", "Élelmiszer", ("HELOPAY*FAMILY SHOP", "SMPLPAY*FAMILY SHOP"), "Family Shop", median=1500, sigma=0.6),
    # --- restaurants / cafés / delivery ---
    M("Burger King", "restaurant", "Éttermek és kávézók", ("BURGER KING ALLEE", "BURGER KING KFT"), "Burger King", median=3400, sigma=0.35),
    M("McDonald's", "restaurant", "Éttermek és kávézók", ("MCDONALDS 0123", "MCDONALD'S ETTEREM"), "McDonald's", median=3100, sigma=0.35),
    M("Costa Coffee", "restaurant", "Éttermek és kávézók", ("COSTA COFFEE WESTEND", "COSTA COFFEE"), "Costa Coffee", median=1650, sigma=0.3),
    M("Osmani Döner Kebab", "restaurant", "Éttermek és kávézók", ("OSMANI DO:NER KEBAB", "OSMANI DONER"), "Osmani Döner Kebab", median=2600, sigma=0.25),
    M("Pizza Me", "restaurant", "Éttermek és kávézók", ("PIZZA ME BLAHA", "PIZZAME KFT"), "Pizza Me", median=3900, sigma=0.3),
    M("Wolt", "restaurant", "Éttermek és kávézók", ("Wolt", "WOLT HUNGARY"), "Wolt", median=5200, sigma=0.4),
    M("Hai Nam Pho Bistro", "restaurant", "Éttermek és kávézók", ("HAI NAM PHO BISTRO", "HAINAM KFT"), "Hai Nam Pho Bistro", median=3900, sigma=0.25),
    # --- transport ---
    M("BKK", "transport", "Közösségi közlekedés", ("BKK AUTOMATA", "BKK ZRT"), "BKK", median=450, sigma=0.3),
    M("MÁV", "transport", "Közösségi közlekedés", ("OTPMOBL*VIMPAY.MAV-STA", "MAV-START ZRT"), "MÁV", median=1900, sigma=0.7),
    M("Bolt", "transport", "Közösségi közlekedés", ("BOLT.EU/R/2301", "BOLT.EU/O/2304"), "Bolt", median=3200, sigma=0.4, city="Tallinn"),
    M("MOL", "fuel", "Üzemanyag", ("MOL TOLTOALLOMAS 1234", "MOL NYRT."), "MOL", median=19500, sigma=0.35),
    M("OMV", "fuel", "Üzemanyag", ("OMV 0234", "OMV HUNGARIA KFT"), "OMV", median=18500, sigma=0.35),
    # --- leisure ---
    M("Cinema City", "entertainment", "Szórakozás", ("CINEMA CITY ALLEE", "CINEMA CITY HUNGARY"), "Cinema City", median=3200, sigma=0.3),
    M("Jegy.hu", "entertainment", "Szórakozás", ("JEGY.HU", "INTERTICKET KFT"), "Jegy.hu", median=8900, sigma=0.5),
    M("Libri", "entertainment", "Könyvek és tanszerek", ("LIBRI ALLEE", "LIBRI-BOOKLINE ZRT"), "Libri", median=4800, sigma=0.4),
    # --- online / subscriptions ---
    # subscriptions: charged on a schedule (personas.Subscription), never by random purchases.
    # "{code}" in a raw name is replaced by a new terminal/reference code on every charge, as in real exports.
    M("Spotify", "subscription", "Elektronikus média és internet", ("Spotify P{code}",), "Spotify", city="Stockholm"),
    M("Netflix", "subscription", "Elektronikus média és internet", ("NETFLIX.COM", "Netflix.com"), "Netflix", city="Amsterdam"),
    M("HBO Max", "subscription", "Elektronikus média és internet", ("HBOMAX.COM", "HBO MAX"), "HBO Max", city="Amsterdam"),
    M("Disney+", "subscription", "Elektronikus média és internet", ("DISNEYPLUS", "Disney Plus"), "Disney+", city="London"),
    M("YouTube Premium", "subscription", "Elektronikus média és internet", ("GOOGLE *YouTubePremium", "Google YouTube"), "YouTube", city="Dublin"),
    M("ChatGPT", "subscription", "Internetes szolgáltatások", ("OPENAI *CHATGPT SUBSCR",), "OpenAI", city="San Francisco", currency="USD"),
    M("GitHub Copilot", "subscription", "Internetes szolgáltatások", ("GITHUB, INC.",), "GitHub", city="San Francisco", currency="USD"),
    M("Adobe Creative Cloud", "subscription", "Internetes szolgáltatások", ("ADOBE *CREATIVE CLD {code}",), "Adobe", city="Dublin", currency="EUR"),
    M("Google One", "subscription", "Internetes szolgáltatások", ("GOOGLE *Google One", "GOOGLE*GOOGLE ONE"), "Google One", city="Dublin"),
    M("Microsoft 365", "subscription", "Internetes szolgáltatások", ("MICROSOFT*365 {code}",), "Microsoft", city="Dublin"),
    M("Duolingo", "subscription", "Egyéb oktatás", ("DUOLINGO {code}",), "Duolingo", city="Pittsburgh"),
    M("Life1 Fitness", "subscription", "Hobbi és sport", ("LIFE1 FITNESS ALLEE", "LIFE1 KFT"), "Life1 Fitness"),
    M("Amazon", "online", "Online vásárlás", ("AMAZON EU SARL", "AMZN Mktp DE"), "Amazon", median=24, sigma=0.6, city="Luxembourg", currency="EUR"),
    M("Vinted", "online", "Online vásárlás", ("Vinted", "Vinted  UAB"), "Vinted", median=4500, sigma=0.6, city="Vilnius"),
    M("eMAG", "online", "Online vásárlás", ("EMAG.HU", "DANTE INTERNATIONAL"), "eMAG", median=11900, sigma=0.8),
    M("Alza", "online", "Online vásárlás", ("ALZA.HU", "ALZA.CZ A.S."), "Alza", median=14900, sigma=0.8, city="Praha"),
    # --- clothes, drugstore, health, home ---
    M("H&M", "clothing", "Ruha", ("H&M 0123", "H & M HENNES"), "H&M", median=9900, sigma=0.5),
    M("C&A", "clothing", "Ruha", ("C&A MODE 0456", "C&A"), "C&A", median=8900, sigma=0.5),
    M("Deichmann", "clothing", "Cipő", ("DEICHMANN 0789", "DEICHMANN-CIPOKERESKEDELMI"), "Deichmann", median=14900, sigma=0.4),
    M("dm", "drugstore", "Kozmetika és szépségápolás", ("DM 233.SZ.", "DM-DROGERIE MARKT KFT"), "dm drogerie", median=4300, sigma=0.5),
    M("Rossmann", "drugstore", "Drogéria", ("ROSSMANN 104", "ROSSMANN MAGYARORSZAG"), "Rossmann", median=3800, sigma=0.5),
    M("BENU Gyógyszertár", "health", "Gyógyszertár és egészségügy", ("BENU GYOGYSZERTAR 33", "BENU MAGYARORSZAG"), "BENU", median=4900, sigma=0.6),
    M("IKEA", "home", "Lakberendezés", ("IKEA BUDAORS", "IKEA LAKBERENDEZESI KFT"), "IKEA", median=17900, sigma=0.8, city="Budaörs"),
    M("Pepco", "home", "Lakberendezés", ("PEPCO 1088", "PEPCO HUNGARY KFT"), "Pepco", median=3900, sigma=0.5),
    M("Iskolai menza", "kids", "Óvoda/iskola/egyetem", ("ISKOLAI MENZA 12.KER", "HUNGAST MENZA"), "Iskolai menza", median=14500, sigma=0.15),
    M("Játék Webshop", "kids", "Játékok", ("JATEKSZIGET.HU", "JATEKSZIGET KFT"), "Játéksziget", median=8900, sigma=0.6),
    # --- abroad (Revolut EUR / GBP pockets) ---
    M("Konzum", "trip_eur", "Élelmiszer", ("KONZUM 0512",), "Konzum", median=28, sigma=0.5, city="Split", currency="EUR"),
    M("Konoba Bura", "trip_eur", "Éttermek és kávézók", ("KONOBA BURA",), "Konoba Bura", median=46, sigma=0.4, city="Split", currency="EUR"),
    M("Billa", "trip_eur", "Élelmiszer", ("BILLA 1234 WIEN",), "BILLA", median=22, sigma=0.5, city="Wien", currency="EUR"),
    M("Figlmüller", "trip_eur", "Éttermek és kávézók", ("FIGLMULLER WIEN",), "Figlmüller", median=52, sigma=0.3, city="Wien", currency="EUR"),
    M("Wiener Linien", "trip_eur", "Közösségi közlekedés", ("WIENER LINIEN",), "Wiener Linien", median=8, sigma=0.4, city="Wien", currency="EUR"),
    M("Tesco UK", "trip_gbp", "Élelmiszer", ("TESCO STORES 2041",), "Tesco Stores", median=14, sigma=0.5, city="London", currency="GBP"),
    M("Pret A Manger", "trip_gbp", "Éttermek és kávézók", ("PRET A MANGER",), "Pret A Manger", median=9, sigma=0.3, city="London", currency="GBP"),
    M("TfL", "trip_gbp", "Közösségi közlekedés", ("TFL TRAVEL CH",), "TfL Travel Charge", median=8, sigma=0.3, city="London", currency="GBP"),
)

MERCHANTS_BY_KEY: dict[str, Merchant] = {m.key: m for m in MERCHANTS}
MERCHANTS_BY_GROUP: dict[str, list[Merchant]] = {}
for _m in MERCHANTS:
    MERCHANTS_BY_GROUP.setdefault(_m.group, []).append(_m)

# Bookings that are paid by Revolut Pay instead of the card ("Rev‑fizetés" uses U+2011, as in the real export)
REV_PAY_TYPE = "Rev‑fizetés"
TRIP_BOOKINGS = {
    "EUR": ("Booking.com*AMSTERDAM", 180, 0.4),
    "GBP": ("Booking.com*AMSTERDAM", 210, 0.4),
}

# Typical hour of day per spending group (weights for hours 0..23)
_DAY = [0, 0, 0, 0, 0, 0, 1, 2, 3, 3, 3, 3, 4, 4, 3, 3, 4, 5, 5, 4, 3, 2, 1, 0]
_MEALS = [0, 0, 0, 0, 0, 0, 0, 1, 2, 2, 2, 4, 6, 5, 2, 2, 2, 3, 5, 6, 5, 3, 1, 0]
_EVENING = [1, 0, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 1, 1, 2, 2, 3, 4, 5, 5, 4, 3, 2]
HOUR_WEIGHTS = {"restaurant": _MEALS, "entertainment": _EVENING, "online": _EVENING, "subscription": [1, 2, 3, 3, 2, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1]}

# Fictional Hungarian names for counterparties
FRIEND_NAMES = (
    "KOVÁCS PÉTER", "SZABÓ ESZTER", "HORVÁTH MÁTÉ", "VARGA LILLA", "MOLNÁR ÁDÁM", "NÉMETH DÓRA",
    "FARKAS BENCE", "BALOGH RÉKA", "PAPP GERGŐ", "TAKÁCS NÓRA", "JUHÁSZ LEVENTE", "LAKATOS FANNI",
)

# Price level: month-over-month inflation assumed by the generator. This only shapes the synthetic amounts;
# the real CPI comes from KSH in the pipeline.
_MOM_INFLATION = {2023: 0.0110, 2024: 0.0031, 2025: 0.0036, 2026: 0.0030}


def price_factor(d: date) -> float:
    f = 1.0
    for y in range(2023, d.year + 1):
        months = 12 if y < d.year else d.month - 1
        f *= (1 + _MOM_INFLATION.get(y, 0.003)) ** months
    return f


# Approximate EUR/HUF mid rate anchors used by the generator. The real MNB rates are loaded in step 3;
# the FX cost analysis compares synthetic exchanges with those real rates.
_EURHUF_ANCHORS = [
    (date(2023, 1, 1), 400.0), (date(2023, 4, 1), 377.0), (date(2023, 7, 1), 380.0), (date(2023, 10, 1), 386.0),
    (date(2024, 1, 1), 382.0), (date(2024, 4, 1), 393.0), (date(2024, 7, 1), 395.0), (date(2024, 10, 1), 404.0),
    (date(2025, 1, 1), 412.0), (date(2025, 4, 1), 405.0), (date(2025, 7, 1), 400.0), (date(2025, 10, 1), 392.0),
    (date(2026, 1, 1), 388.0), (date(2026, 4, 1), 392.0), (date(2026, 7, 1), 380.0), (date(2026, 9, 1), 368.0),
    (date(2027, 1, 1), 368.0),
]
_CROSS = {"EUR": 1.0, "GBP": 1.165, "USD": 0.925}


def mid_rate(currency: str, d: date) -> float:
    """Approximate HUF price of one unit of `currency` on day `d` (linear between anchors)."""
    if currency == "HUF":
        return 1.0
    for (d0, r0), (d1, r1) in pairwise(_EURHUF_ANCHORS):
        if d0 <= d < d1:
            t = (d - d0).days / (d1 - d0).days
            return (r0 + (r1 - r0) * t) * _CROSS[currency]
    return _EURHUF_ANCHORS[-1][1] * _CROSS[currency]

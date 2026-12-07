"""Download functions for official data sources.

Sources
-------
* MoSPI eSankhyiki API  (https://api.mospi.gov.in) - Consumer Price Index.
* World Bank Indicators API (https://api.worldbank.org/v2) - long-run
  macro series for India and other countries.

Design rules (kept deliberately simple, because students will read this file):
1. One function per data set.
2. Every download is saved to ``data/raw/<name>.csv`` with the date it was
   fetched; later calls read the saved file unless ``refresh=True``.
3. Columns come back in lower case with sensible types (dates as datetime,
   numbers as float).
"""

from __future__ import annotations

import datetime as _dt
from io import StringIO
from pathlib import Path

import pandas as pd
import requests

# Downloads are cached in data/raw/ under the folder you run Python from
# (the book folder, or /content on Colab).
RAW_DIR = Path.cwd() / "data" / "raw"
_HEADERS = {"User-Agent": "python-for-indian-economics (teaching use)"}

_MONTHS = {m: i for i, m in enumerate(
    ["January", "February", "March", "April", "May", "June", "July",
     "August", "September", "October", "November", "December"], start=1)}

# Codes used by the MoSPI CPI API (base 2012 series).
CPI_SECTORS = {"rural": 1, "urban": 2, "combined": 3}
ALL_INDIA = 99


def _cache_path(name: str) -> Path:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    return RAW_DIR / f"{name}.csv"


def _save(df: pd.DataFrame, path: Path) -> None:
    out = df.copy()
    out["fetched_on"] = _dt.date.today().isoformat()
    out.to_csv(path, index=False)


# ---------------------------------------------------------------------------
# MoSPI: Consumer Price Index (CPI), base 2012 = 100
# ---------------------------------------------------------------------------
def mospi_cpi(sector: str = "combined", state_code: int = ALL_INDIA,
              group_code: int = 0, refresh: bool = False) -> pd.DataFrame:
    """Monthly CPI (base 2012=100) from MoSPI's eSankhyiki API.

    Parameters
    ----------
    sector : "rural", "urban" or "combined" (the RBI targets *combined*).
    state_code : 99 means All India.
    group_code : 0 means the General (headline) index.
    refresh : download again even if a saved copy exists.

    Returns
    -------
    DataFrame with columns: date, index, inflation (year-on-year %, as
    published by MoSPI), sector, state, group, subgroup, status
    (P = provisional, F = final).
    """
    name = f"mospi_cpi_{sector}_{state_code}_{group_code}"
    path = _cache_path(name)
    if path.exists() and not refresh:
        return pd.read_csv(path, parse_dates=["date"])

    url = "https://api.mospi.gov.in/api/cpi/getCPIIndex"
    params = {"base_year": 2012, "series": "Current", "state_code": state_code,
              "sector_code": CPI_SECTORS[sector], "group_code": group_code,
              "Format": "JSON", "limit": 200}
    rows, page = [], 1
    while True:                      # the API sends at most 200 rows per page
        reply = requests.get(url, params={**params, "page": page},
                             headers=_HEADERS, timeout=60)
        reply.raise_for_status()
        body = reply.json()
        rows.extend(body.get("data") or [])
        if page >= body.get("meta_data", {}).get("totalPages", 1):
            break
        page += 1

    if not rows:
        raise ValueError("MoSPI returned no data for these settings.")

    df = pd.DataFrame(rows)
    df["date"] = pd.to_datetime(dict(year=df["year"],
                                     month=df["month"].map(_MONTHS), day=1))
    df["index"] = pd.to_numeric(df["index"], errors="coerce")
    df["inflation"] = pd.to_numeric(df["inflation"], errors="coerce")
    df = (df[["date", "index", "inflation", "sector", "state", "group",
              "subgroup", "status"]]
          .sort_values("date").reset_index(drop=True))
    _save(df, path)
    return df


# ---------------------------------------------------------------------------
# World Bank Indicators API
# ---------------------------------------------------------------------------
def worldbank(indicator: str, country: str = "IND",
              refresh: bool = False) -> pd.DataFrame:
    """Annual series from the World Bank Indicators API.

    Useful codes
    ------------
    NY.GDP.MKTP.KD.ZG   GDP growth (annual %)
    NY.GDP.PCAP.KD      GDP per capita (constant 2015 US$)
    FP.CPI.TOTL.ZG      Inflation, consumer prices (annual %)
    NE.TRD.GNFS.ZS      Trade (% of GDP)
    SP.POP.TOTL         Population

    ``country`` takes ISO-3 codes; join several with ';' e.g. "IND;CHN;BGD".

    Returns a DataFrame with columns: country, iso3, year, value.
    """
    safe = country.replace(";", "-")
    path = _cache_path(f"wb_{indicator}_{safe}")
    if path.exists() and not refresh:
        return pd.read_csv(path)

    url = (f"https://api.worldbank.org/v2/country/{country}/indicator/"
           f"{indicator}")
    records, page = [], 1
    while True:                      # small pages are faster and more reliable
        reply = requests.get(url, params={"format": "json", "per_page": 100,
                                          "page": page},
                             headers=_HEADERS, timeout=60)
        reply.raise_for_status()
        body = reply.json()
        if len(body) < 2 or not body[1]:
            break
        records.extend(body[1])
        if page >= body[0].get("pages", 1):
            break
        page += 1

    if not records:
        raise ValueError(f"World Bank returned no data for {indicator}.")

    df = pd.DataFrame({
        "country": [r["country"]["value"] for r in records],
        "iso3": [r["countryiso3code"] for r in records],
        "year": [int(r["date"]) for r in records],
        "value": [r["value"] for r in records],
    })
    df = (df.dropna(subset=["value"])
          .sort_values(["iso3", "year"]).reset_index(drop=True))
    _save(df, path)
    return df


# ---------------------------------------------------------------------------
# MoSPI eSankhyiki API: a general fetcher and one wrapper per data set
# ---------------------------------------------------------------------------
_MOSPI = "https://api.mospi.gov.in/api/"


def mospi(endpoint: str, refresh: bool = False, **params) -> pd.DataFrame:
    """Download every page of any MoSPI eSankhyiki API endpoint.

    ``endpoint`` is the part after /api/, e.g. "iip/getIIPMonthly";
    ``params`` are the API's own filters (base_year=..., year=...).
    The raw table comes back with the API's column names, all as text,
    and is cached in data/raw/.
    """
    tag = "_".join(f"{k}-{v}" for k, v in sorted(params.items()))
    name = ("mospi_" + endpoint.replace("/", "_") + ("_" + tag if tag else "")
            ).replace(" ", "")
    path = _cache_path(name)
    if path.exists() and not refresh:
        return pd.read_csv(path, dtype=str).drop(columns="fetched_on")

    def one_pass() -> tuple[list, int]:
        rows, page, total = [], 1, 0
        while True:
            reply = requests.get(_MOSPI + endpoint,
                                 params={**params, "limit": 200, "page": page,
                                         "Format": "JSON"},
                                 headers=_HEADERS, timeout=90)
            reply.raise_for_status()
            body = reply.json()
            rows.extend(body.get("data") or [])
            meta = body.get("meta_data") or {}
            total = meta.get("totalRecords", len(rows))
            if page >= meta.get("totalPages", 1):
                break
            page += 1
        return rows, total

    # Keep only distinct rows. If a pass returns fewer distinct rows than the
    # API reports, try again in case pages shifted while we read them; stop
    # as soon as a new pass adds nothing (then the API itself repeats rows).
    seen: dict[tuple, dict] = {}
    total = 0
    for _ in range(3):
        before = len(seen)
        rows, total = one_pass()
        for r in rows:
            seen.setdefault(tuple(sorted((k, str(v)) for k, v in r.items())), r)
        if len(seen) >= total or (before and len(seen) == before):
            break
    if not seen:
        raise ValueError(f"MoSPI returned no data for {endpoint} {params}.")
    if len(seen) < total:
        import warnings
        warnings.warn(f"MoSPI {endpoint}: the API reports {total} rows but only "
                      f"{len(seen)} are distinct; it repeats "
                      f"{total - len(seen)} row(s). Duplicates were dropped.")
    df = pd.DataFrame(list(seen.values())).astype("string")
    df = df.replace({"None": pd.NA, "nan": pd.NA, "": pd.NA})
    _save(df, path)
    return df


def _add_month(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df["date"] = pd.to_datetime(dict(year=df["year"].astype(int),
                                     month=df["month"].map(_MONTHS), day=1))
    return df


# Order in which a year's national-accounts estimate is revised.
NAS_REVISIONS = ["First Advance Estimates", "Second Advance Estimates",
                 "Provisional Estimates", "First Revised Estimates",
                 "Second Revised Estimates", "Third Revised Estimates",
                 "Final Estimates", "Additional Revision"]

NAS_INDICATORS = {
    "GVA": 1, "net taxes": 2, "GDP": 5, "CFC": 6, "NDP": 7,
    "GCF by industry": 8, "GFCF": 9, "PFCE": 10, "GFCE": 11,
    "change in stocks": 12, "valuables": 13, "exports": 14, "imports": 15,
    "GNI": 17, "GNDI": 19, "gross saving": 20, "GVA growth": 21,
    "GDP growth": 22, "GSDP": 23, "NSDP": 24,
    "per capita NSDP": 25, "per capita NSDP growth": 28,
    "GSVA by industry": 29, "NSVA by industry": 30,
    "per capita GSDP": 31,
    # Code 32 (per capita NSDP, wider state coverage) exists but its Karnataka
    # constant-price values duplicate code 31's current-price values (an error
    # at source, Nov 2026); use 25 unless you need the extra states.
}


def mospi_nas(indicator="GDP", frequency: str = "annual",
              base_year: str = "2011-12", latest: bool = True,
              refresh: bool = False) -> pd.DataFrame:
    """National Accounts Statistics from MoSPI.

    Units are in the ``unit`` column: Rs crore for most indicators, but
    rupees for the per-capita codes (25, 31, 32) and Rs lakh for state GSVA
    by industry (29). Always check ``unit`` before adding or comparing.

    ``indicator`` is a key of ``NAS_INDICATORS`` (e.g. "GDP", "PFCE", "GSDP")
    or a numeric indicator code. ``frequency`` is "annual" or "quarterly".
    With ``latest=True`` only the most recent estimate of each period is
    kept; with ``latest=False`` every vintage (advance, provisional,
    revised ...) is returned, which is how you study data revisions.

    Columns: year (fiscal year, e.g. "2023-24"), fy (its first calendar
    year, as a number), quarter, revision, current_price, constant_price,
    plus state / industry / institutional_sector where the indicator has them.
    """
    code = NAS_INDICATORS.get(indicator, indicator)
    freq = {"annual": 1, "quarterly": 2}[frequency]
    df = mospi("nas/getNASData", refresh=refresh, indicator_code=code,
               base_year=base_year, series="Current", frequency_code=freq)
    for col in ("current_price", "constant_price"):
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df["fy"] = df["year"].str[:4].astype(int)
    if "revision" in df.columns and latest:
        rank = {r: i for i, r in enumerate(NAS_REVISIONS)}
        df["_rank"] = df["revision"].map(rank).fillna(-1)
        keys = [c for c in ("year", "quarter", "state", "industry",
                            "subindustry", "institutional_sector")
                if c in df.columns]
        df = (df.sort_values("_rank", kind="stable")
                .groupby(keys, dropna=False, sort=False).tail(1)
                .drop(columns="_rank"))
    drop = [c for c in ("base_year", "series") if c in df.columns]
    sort = [c for c in ("state", "industry", "fy", "quarter") if c in df.columns]
    return df.drop(columns=drop).sort_values(sort).reset_index(drop=True)


def mospi_iip(frequency: str = "monthly", base_year: str = "2011-12",
              refresh: bool = False) -> pd.DataFrame:
    """Index of Industrial Production (general, sectoral and use-based).

    Columns: date (monthly) or year (annual), type, category, sub_category,
    index, growth_rate (% year-on-year, as published).
    """
    ep = {"monthly": "iip/getIIPMonthly", "annual": "iip/getIIPAnnual"}[frequency]
    df = mospi(ep, refresh=refresh, base_year=base_year)
    for col in ("index", "growth_rate"):
        df[col] = pd.to_numeric(df[col], errors="coerce")
    if frequency == "monthly":
        df = _add_month(df).sort_values("date")
    return df.reset_index(drop=True)


def mospi_cpi_groups(sector: str = "combined", refresh: bool = False
                     ) -> pd.DataFrame:
    """CPI (base 2012) for all groups and sub-groups, All India, monthly.

    Columns: date, group, subgroup, index, inflation, status.
    """
    df = mospi("cpi/getCPIIndex", refresh=refresh, base_year=2012,
               series="Current", state_code=ALL_INDIA,
               sector_code=CPI_SECTORS[sector])
    df = _add_month(df)
    for col in ("index", "inflation"):
        df[col] = pd.to_numeric(df[col], errors="coerce")
    return (df[["date", "group", "subgroup", "index", "inflation", "status"]]
            .sort_values(["group", "subgroup", "date"]).reset_index(drop=True))


def mospi_cpi_items(years=range(2013, 2026), base_year: str = "2012",
                    refresh: bool = False) -> pd.DataFrame:
    """CPI item-level indices, All India combined, monthly.

    The API mixes bases: 2013 comes only on the old base 2010, and 2014 on
    both 2010 and 2012. Rows are kept only for ``base_year`` (default 2012),
    so each item has at most one value per month.
    """
    parts = [mospi("cpi/getItemIndex", refresh=refresh, year=y) for y in years]
    df = pd.concat(parts, ignore_index=True)
    df = df[df["baseyear"] == str(base_year)]
    df = _add_month(df)
    for col in ("index", "inflation"):
        df[col] = pd.to_numeric(df[col], errors="coerce")
    return (df[["date", "item", "index", "inflation", "status"]]
            .sort_values(["item", "date"]).reset_index(drop=True))


def mospi_wpi(years=range(2013, 2027), base_year: str = "2011-12",
              refresh: bool = False) -> pd.DataFrame:
    """Wholesale Price Index, every level down to items.

    ``base_year`` is "2011-12" (the long series) or "2022-23" (the new base
    introduced in 2026; the API calls its level columns major_group,
    sub_group, sub_sub_group, which are renamed here to match 2011-12).
    """
    parts = []
    for y in years:
        try:
            parts.append(mospi("wpi/getWpiRecords", refresh=refresh, year=y,
                               base_year=base_year))
        except ValueError:             # no data for this year on this base
            pass
    if not parts:
        raise ValueError(f"No WPI data on base {base_year} for {list(years)}.")
    df = _add_month(pd.concat(parts, ignore_index=True))
    df = df.rename(columns={"major_group": "majorgroup", "sub_group": "subgroup",
                            "sub_sub_group": "sub_subgroup"})
    df["index_value"] = pd.to_numeric(df["index_value"], errors="coerce")
    return df.rename(columns={"index_value": "index"}).reset_index(drop=True)


# ---------------------------------------------------------------------------
# Bank for International Settlements (BIS) and OECD statistics (SDMX APIs)
# ---------------------------------------------------------------------------
def bis(dataset: str, key: str, refresh: bool = False) -> pd.DataFrame:
    """A series from the BIS data portal (https://data.bis.org).

    Useful India series
    -------------------
    bis("WS_CBPOL", "M.IN")             RBI policy (repo) rate, monthly, %
    bis("WS_EER", "M.R.B.IN")           real effective exchange rate, broad
    bis("WS_EER", "M.N.B.IN")           nominal effective exchange rate
    bis("WS_XRU", "M.IN.INR.A")         rupees per US dollar, monthly average
    bis("WS_CREDIT_GAP", "Q.IN.P.A.C")  credit-to-GDP gap

    Returns columns: date, value.
    """
    path = _cache_path(f"bis_{dataset}_{key}")
    if path.exists() and not refresh:
        return pd.read_csv(path, parse_dates=["date"]).drop(columns="fetched_on")
    url = f"https://stats.bis.org/api/v1/data/{dataset}/{key}"
    reply = requests.get(url, params={"format": "csv"}, headers=_HEADERS,
                         timeout=90)
    reply.raise_for_status()
    raw = pd.read_csv(StringIO(reply.text))
    periods = raw["TIME_PERIOD"].astype(str).str.replace("-Q", "Q")
    df = pd.DataFrame({
        "date": pd.PeriodIndex(periods, freq=key[0]).to_timestamp(),
        "value": pd.to_numeric(raw["OBS_VALUE"], errors="coerce")})
    df = df.dropna().sort_values("date").reset_index(drop=True)
    _save(df, path)
    return df


def oecd_rates(refresh: bool = False) -> pd.DataFrame:
    """India's market interest rates from the OECD (monthly, % per year).

    Columns: date, short_rate (3-month interbank rate), long_rate (10-year
    government bond yield).
    """
    path = _cache_path("oecd_rates_IND")
    if path.exists() and not refresh:
        return pd.read_csv(path, parse_dates=["date"]).drop(columns="fetched_on")
    url = ("https://sdmx.oecd.org/public/rest/data/OECD.SDD.STES,"
           "DSD_STES@DF_FINMARK,4.0/IND.M.IR3TIB+IRLT.PA.....")
    reply = requests.get(url, params={"format": "csvfilewithlabels"},
                         headers=_HEADERS, timeout=90)
    reply.raise_for_status()
    raw = pd.read_csv(StringIO(reply.text))
    raw["date"] = pd.to_datetime(raw["TIME_PERIOD"])
    df = (raw.pivot_table(index="date", columns="MEASURE", values="OBS_VALUE")
             .rename(columns={"IR3TIB": "short_rate", "IRLT": "long_rate"})
             .reset_index())
    df.columns.name = None
    _save(df, path)
    return df


# ---------------------------------------------------------------------------
# Penn World Table 10.01 (Feenstra, Inklaar and Timmer 2015)
# ---------------------------------------------------------------------------
def pwt(country: str | None = "IND", refresh: bool = False) -> pd.DataFrame:
    """Penn World Table 10.01: output, capital, labour, human capital, TFP.

    ``country`` is an ISO-3 code; ``None`` returns all 183 countries.
    Key columns: rgdpna (real GDP, mn 2017 US$), rnna (capital stock),
    emp (persons engaged, mn), hc (human capital index), labsh (labour
    share), rtfpna (TFP index, 2017 = 1), pop (mn), avh (annual hours).
    """
    path = RAW_DIR / "pwt1001.dta"
    if not path.exists() or refresh:
        RAW_DIR.mkdir(parents=True, exist_ok=True)
        reply = requests.get("https://dataverse.nl/api/access/datafile/354098",
                             headers=_HEADERS, timeout=180)
        reply.raise_for_status()
        path.write_bytes(reply.content)
    df = pd.read_stata(path)
    if country:
        df = df[df["countrycode"] == country]
    return df.reset_index(drop=True)


# ---------------------------------------------------------------------------
# MoSPI: Consumer Price Index, base 2024 = 100 (from the monthly press releases)
# ---------------------------------------------------------------------------
# The CPI on base 2024 is not (yet) in the eSankhyiki API, so we read MoSPI's
# own monthly press releases (PDF). Key = month the release reports on.
CPI2024_RELEASES = {
    "2026-01": "https://static.pib.gov.in/WriteReadData/specificdocs/documents/2026/feb/doc2026212787501.pdf",
    "2026-02": "https://static.pib.gov.in/WriteReadData/specificdocs/documents/2026/mar/doc2026312822001.pdf",
    "2026-03": "https://static.pib.gov.in/WriteReadData/specificdocs/documents/2026/apr/doc2026413845701.pdf",
    "2026-04": "https://www.mospi.gov.in/uploads/PressRelease/CPI%20Press%20Release%20of%20April%202026.pdf",
    "2026-05": "https://static.pib.gov.in/WriteReadData/specificdocs/documents/2026/jun/doc2026612891101.pdf",
    "2026-06": "https://www.mospi.gov.in/uploads/latestReleases/latest_release_1783937698596_1013f1a1-3400-41aa-b4f4-5bbff10db7b7_Press_Release_of_CPI_for_June_2026.pdf",
    "2026-07": "https://www.mospi.gov.in/uploads/latestReleases/latest_release_1786529680747_3113661d-1a2b-4b9a-af06-b340193ef9a0_Press_Release_CPI_July_2026.pdf",
    "2026-08": "https://www.mospi.gov.in/uploads/latestreleasesfiles/1789382372004-Press%20Release%20of%20CPI%20for%20August%202026.pdf",
    "2026-09": "https://www.mospi.gov.in/uploads/latestreleasesfiles/1791801549227-Press%20Release%20for%20the%20month%20of%20September,%202026.pdf",
    "2026-10": "https://www.mospi.gov.in/uploads/latestreleasesfiles/1794480048335-Press%20Release%20of%20CPI%20for%20October%202026%20.pdf",
}

# Official linking factors, General index (first press release on base 2024,
# 12 Feb 2026, Technical Note, "Linking Factor and Back Series"):
# LF = geometric mean of 2025 on base 2024 / geometric mean of 2025 on base 2012.
CPI2024_LINK_FACTORS = {"rural": 0.5222, "urban": 0.5320, "combined": 0.5267}

_SECTOR_COLS = ["rural", "urban", "combined"]
_FLOAT = r"-?\d+\.\d+"


def _cpi2024_text(month: str) -> str:
    """Text of one monthly CPI press release (the PDF is cached)."""
    import re
    from pypdf import PdfReader
    folder = RAW_DIR / "cpi2024"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"cpi2024_pr_{month}.pdf"
    if not path.exists():                  # a release PDF never changes
        reply = requests.get(CPI2024_RELEASES[month], headers=_HEADERS,
                             timeout=120)
        reply.raise_for_status()
        path.write_bytes(reply.content)
    text = "\n".join(p.extract_text() or "" for p in PdfReader(path).pages)
    return re.sub(r"[ \t]+", " ", text)


def _cpi2024_parse(month: str, text: str) -> tuple[dict, list, list]:
    """Headline, Annexure I (divisions) and Annexure IV rows of one release."""
    import re
    name = pd.Timestamp(month + "-01").strftime("%B")
    # 1. The headline sentence on page 1 ...
    m = re.search(rf"month of {name}, 2026 over {name}, 2025 is ({_FLOAT})\s*%"
                  rf".*?rural\s+and\s+urban\s+are\s+({_FLOAT})\s*%\s+and\s+"
                  rf"({_FLOAT})\s*%", text, flags=re.S)
    said = {"combined": float(m[1]), "rural": float(m[2]), "urban": float(m[3])}
    # 2. ... and Annexure I, the division table (ends with the All India row).
    start = text.index("Division",
                       re.search(r"Annexure-\s*I\s*\n", text).end())
    total = re.compile(r"All India\s+-?\d").search(text, start)
    block = text[start:total.start()]
    head = text[total.start():].split("\n")[0]
    allind = [float(x) for x in re.findall(_FLOAT, head)][-6:]
    rows = [dict(date=month, division_code="00", division="General",
                 sector=s, index=allind[i], inflation=allind[i + 3])
            for i, s in enumerate(_SECTOR_COLS)]
    tokens = block.split()
    code, words, nums = None, [], []

    def flush():
        if code is not None:
            vals = nums[-6:]                 # drop the weight column if present
            for i, s in enumerate(_SECTOR_COLS):
                rows.append(dict(date=month, division_code=code,
                                 division=" ".join(words), sector=s,
                                 index=vals[i], inflation=vals[i + 3]))
    for k, tok in enumerate(tokens):
        nxt = tokens[k + 1] if k + 1 < len(tokens) else ""
        if re.fullmatch(r"0[1-9]|1[0-3]", tok) and nxt[:1].isalpha():
            flush()
            code, words, nums = tok, [], []
        elif code is not None and re.fullmatch(_FLOAT, tok):
            nums.append(float(tok))
        elif code is not None and not nums and not tok.startswith("("):
            words.append(tok)
    flush()
    # Check: the sentence and the table must agree (else the parse is wrong).
    for i, s in enumerate(_SECTOR_COLS):
        if abs(said[s] - allind[i + 3]) > 1e-9:
            raise ValueError(f"CPI release {month}: headline {s} {said[s]} "
                             f"differs from Annexure I {allind[i + 3]}.")
    # 3. Annexure IV: the General index from Jan 2025 (absent in Jan 2026).
    annex = []
    heads = list(re.finditer(r"Annexure-\s*IV\s*\n", text))
    if heads:
        for line in re.findall(r"(?m)^\s*([A-Z][a-z]{2}-\d{2}\*?)\s+(.*)$",
                               text[heads[-1].end():]):
            vals = [float(x) for x in re.findall(_FLOAT, line[1])]
            if len(vals) in (3, 6):
                annex.append((line[0], vals))
    return said, rows, annex


def mospi_cpi_2024(sector: str = "combined", level: str = "general",
                   refresh: bool = False) -> pd.DataFrame:
    """All-India CPI on base 2024 = 100, read from MoSPI's monthly press releases.

    MoSPI's new CPI (base 2024 = 100, weights from HCES 2023-24, 12 COICOP
    2018 divisions) starts with the release of 12 Feb 2026 for January 2026.
    It is not in the eSankhyiki API, so this function downloads the press
    releases listed in ``CPI2024_RELEASES`` (MoSPI www.mospi.gov.in and its
    PIB copies at static.pib.gov.in), caches them in ``data/raw/cpi2024/``
    and parses them with pypdf. To add a month, add its release to that
    dictionary.

    Parameters
    ----------
    sector : "rural", "urban" or "combined".
    level : "general" - the General index, Jan 2025 onwards. Values are the
        latest published: Annexure IV ("All India Combined (General) level
        index and inflation") of the newest release, so every month is final
        (status "F") except the newest (status "P"). The 2025 indices are
        MoSPI's base-2024 values for 2025; inflation starts in Jan 2026.
        Each release's own headline (the first-published, provisional
        figure) is kept in ``inflation_first``.
        "division" - the 12 divisions (Annexure I of each release), as first
        published (provisional), Jan 2026 onwards, with columns
        division_code and division.

    Returns
    -------
    DataFrame with columns date, index, inflation (year-on-year %, as
    published), sector, status (and the extra columns described above).

    Checks: the parser raises an error unless the headline sentence on page 1
    ("... is 6.09% (Provisional). Corresponding inflation rates for rural and
    urban are ...") equals the All India row of Annexure I. To join this
    series to the old base-2012 CPI, use ``link_to_2012``.
    """
    import re
    tag = "general" if level == "general" else "divisions"
    path = _cache_path(f"mospi_cpi2024_{tag}")
    months = sorted(CPI2024_RELEASES)
    if path.exists() and not refresh:
        df = pd.read_csv(path, parse_dates=["date"], dtype={"division_code": str})
        if df["date"].max() >= pd.Timestamp(months[-1] + "-01"):
            df = df.drop(columns="fetched_on")
            return (df[df["sector"] == sector].reset_index(drop=True))

    first, divs, annex = {}, [], []
    for mth in months:
        said, rows, ann = _cpi2024_parse(mth, _cpi2024_text(mth))
        first[mth] = said
        divs.extend(rows)
        if ann:
            annex = ann                       # the newest release wins
    if level == "general":
        out = []
        for label, vals in annex:
            date = pd.to_datetime(label.rstrip("*"), format="%b-%y")
            for i, s in enumerate(_SECTOR_COLS):
                out.append(dict(date=date, index=vals[i],
                                inflation=vals[i + 3] if len(vals) == 6 else None,
                                sector=s, status="P" if "*" in label else "F"))
        df = pd.DataFrame(out)
        df["inflation_first"] = [first.get(d.strftime("%Y-%m"), {}).get(s)
                                 for d, s in zip(df["date"], df["sector"])]
    else:
        df = pd.DataFrame(divs)
        df["date"] = pd.to_datetime(df["date"] + "-01")
        df["status"] = "P"
    df = df.sort_values(["sector", "date"]).reset_index(drop=True)
    _save(df, path)
    return df[df["sector"] == sector].reset_index(drop=True)


def link_to_2012(sector: str = "combined", refresh: bool = False
                 ) -> pd.DataFrame:
    """One continuous monthly CPI, Jan 2013 to the latest month, base 2024 = 100.

    MoSPI's method (first press release on base 2024, 12 Feb 2026, Technical
    Note): for every month before 2025, linked index = base-2012 index x the
    official linking factor (``CPI2024_LINK_FACTORS``: rural 0.5222, urban
    0.5320, combined 0.5267). From Jan 2025 the base-2024 index is used
    as published. Only the General index can be linked this way (the two
    series classify items differently).

    Columns
    -------
    date, index (linked, base 2024 = 100), inflation (year-on-year %, as
    published by MoSPI: on base 2012 up to Dec 2025, on base 2024 from
    Jan 2026 - the official headline figure in each month),
    inflation_linked (year-on-year % computed from the linked index),
    series ("2012" or "2024": which base the index comes from), status.
    """
    old = mospi_cpi(sector, refresh=refresh)[["date", "index", "inflation",
                                              "status"]]
    new = mospi_cpi_2024(sector, refresh=refresh)
    lf = CPI2024_LINK_FACTORS[sector]
    first_new = new["date"].min()                      # January 2025
    old = old[old["date"] < first_new].assign(
        index=lambda d: d["index"] * lf, series="2012")
    new = new[["date", "index", "inflation", "status"]].assign(series="2024")
    df = pd.concat([old, new], ignore_index=True).sort_values("date")
    # Published inflation for 2025 is on base 2012 (the base-2024 series has
    # no 2024 to compare with in the releases).
    pub2025 = mospi_cpi(sector)[lambda d: d["date"].dt.year == 2025]
    df = df.set_index("date")
    df.loc[pub2025["date"], "inflation"] = pub2025["inflation"].to_numpy()
    df["inflation_linked"] = (df["index"].pct_change(12) * 100).round(2)
    return df.reset_index()[["date", "index", "inflation", "inflation_linked",
                             "series", "status"]]

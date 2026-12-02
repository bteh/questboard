"""Company type classification and location filtering utilities."""

from __future__ import annotations

import re
from typing import Any

from job_finder.place_areas import COMMUTE_METROS, location_in_area, named_area_for
from job_finder.remote_scope import title_remote_qualifier, title_states_remote

# =========================================================================
# Known-company lists (lowercase, normalized)
# =========================================================================

FAANG_PLUS = {
    "apple", "google", "alphabet", "amazon", "meta", "facebook",
    "microsoft", "nvidia", "netflix", "tesla",
}

BIG_TECH = {
    # Public tech giants
    "salesforce", "adobe", "uber", "lyft", "doordash", "instacart",
    "coinbase", "robinhood", "block", "square", "paypal",
    "shopify", "spotify", "snap", "pinterest", "reddit",
    "airbnb", "figma",
    "palantir", "datadog", "cloudflare", "crowdstrike", "mongodb",
    "twilio", "okta", "zscaler", "servicenow", "workday", "splunk",
    "atlassian", "vmware", "broadcom", "dell", "ibm", "cisco",
    "intel", "amd", "qualcomm", "oracle", "sap",
    "samsung", "sony", "tiktok", "bytedance",
    # Large public data/cloud companies
    "snowflake", "databricks", "confluent", "elastic", "hashicorp",
    "palo alto networks", "fortinet", "arista networks",
}

ELITE_STARTUPS = {
    # AI / ML
    "openai", "anthropic", "cohere", "mistral", "mistral ai",
    "hugging face", "scale ai", "runway", "stability ai",
    "perplexity", "character ai", "inflection",
    # Fintech / Infrastructure
    "stripe", "ramp", "brex", "plaid", "mercury", "rippling",
    "gusto", "carta", "anduril", "flexport",
    # Dev tools / Data
    "vercel", "supabase", "neon", "planetscale", "retool",
    "linear", "notion", "canva", "livekit",
    "dbt labs", "fivetran", "starburst", "clickhouse", "motherduck",
    "tabular", "dagster", "prefect", "airbyte", "meltano",
    # Consumer / Other unicorns
    "discord", "faire", "vanta", "loom",
}

# YC top companies for tagging
YC_COMPANIES = {
    "airbnb", "doordash", "coinbase", "instacart", "stripe", "dropbox",
    "twitch", "reddit", "gusto", "zapier", "gitlab", "brex", "faire",
    "cruise", "rappi", "matterport", "pagerduty", "fivetran", "vanta",
    "retool", "monzo", "razorpay", "ginkgo bioworks",
}

ENTERPRISE_COMPANIES = {
    # Finance
    "jpmorgan", "jp morgan", "goldman sachs", "bank of america",
    "wells fargo", "citigroup", "citi", "morgan stanley", "barclays",
    "capital one", "american express", "visa", "mastercard",
    "citadel", "jane street", "hudson river trading", "two sigma",
    "de shaw", "jump trading", "tower research", "virtu financial",
    # Consulting
    "deloitte", "mckinsey", "bcg", "bain", "accenture", "kpmg", "ey",
    "pwc", "pricewaterhousecoopers",
    # Healthcare / Pharma
    "johnson & johnson", "pfizer", "unitedhealth", "cvs health",
    "anthem", "humana", "kaiser", "cigna",
    # Retail / CPG
    "walmart", "target", "costco", "home depot", "procter & gamble",
    "coca-cola", "pepsico", "unilever",
    # Industrial / Defense
    "general electric", "boeing", "lockheed martin", "raytheon",
    "northrop grumman", "general dynamics",
    # Telecom / Media
    "at&t", "verizon", "comcast", "disney", "warner bros",
}

# =========================================================================
# Company name normalization
# =========================================================================

_STRIP_SUFFIXES = re.compile(
    r",?\s*\b(inc\.?|llc\.?|ltd\.?|corp\.?|co\.?|corporation|company|"
    r"incorporated|limited|group|holdings|technologies|technology|"
    r"software|labs|the)\b\.?",
    re.IGNORECASE,
)


def _normalize_company_name(name: str) -> str:
    """Normalize a company name for matching."""
    name = name.strip().lower()
    name = _STRIP_SUFFIXES.sub("", name).strip()
    name = re.sub(r"\s+", " ", name)
    return name


# =========================================================================
# Parsing helpers
# =========================================================================

def _parse_employee_count(raw: str | None) -> int | None:
    """Parse employee count strings like '200-500', '~300', '10001+'."""
    if not raw:
        return None
    raw = raw.strip().replace(",", "").replace("~", "").replace(" ", "")

    # "10001+" or "10000+"
    if "+" in raw:
        try:
            return int(raw.replace("+", ""))
        except ValueError:
            return None

    # "200-500" -> midpoint
    if "-" in raw:
        parts = raw.split("-")
        try:
            lo, hi = int(parts[0]), int(parts[1])
            return (lo + hi) // 2
        except (ValueError, IndexError):
            return None

    # Plain number
    try:
        return int(raw)
    except ValueError:
        return None


def _parse_funding_amount(raw: str | None) -> float | None:
    """Parse funding strings like '$50M', '$1.2B', '50000000'."""
    if not raw:
        return None
    raw = raw.strip().replace(",", "").replace("$", "")

    multiplier = 1
    raw_upper = raw.upper()
    if raw_upper.endswith("B"):
        multiplier = 1_000_000_000
        raw = raw[:-1]
    elif raw_upper.endswith("M"):
        multiplier = 1_000_000
        raw = raw[:-1]
    elif raw_upper.endswith("K"):
        multiplier = 1_000
        raw = raw[:-1]

    try:
        return float(raw) * multiplier
    except ValueError:
        return None


# =========================================================================
# Classification
# =========================================================================

COMPANY_TYPES = [
    "FAANG+", "Big Tech", "Elite Startup", "Growth Stage",
    "Early Startup", "Midsize", "Enterprise", "Unknown",
]

# Last-resort tier inferred from the SOURCE a job was scraped from. Boards in
# these categories are dominated by startups/scaleups, so a company we can't
# otherwise identify (no curated entry, no funding/employee data) is far more
# likely a startup than a true "Unknown". Only consulted after every stronger
# signal has been exhausted. Remote/general/jobspy boards are intentionally
# absent — they're not startup-specific.
_SOURCE_CATEGORY_TIER: dict[str, str] = {
    "startup": "Early Startup",    # YC / WorkAtAStartup
    "crypto": "Early Startup",     # CryptoJobsList
    "community": "Early Startup",  # Hacker News "Who is hiring"
    "ats": "Growth Stage",         # Greenhouse, Lever, Ashby, Workday
}


def known_list_tier(company_name: str) -> str | None:
    """Tier from the curated lists alone, or None for an unlisted company."""
    normalized = _normalize_company_name(company_name)
    if normalized in FAANG_PLUS:
        return "FAANG+"
    if normalized in BIG_TECH:
        return "Big Tech"
    if normalized in ELITE_STARTUPS:
        return "Elite Startup"
    if normalized in ENTERPRISE_COMPANIES:
        return "Enterprise"
    return None


def _tier_from_funding_stage(
    funding_stage: str,
    total_funding: str | None,
    employee_count: str | None,
) -> str | None:
    stage = funding_stage.lower().replace("-", " ").strip()

    if stage in ("ipo", "public"):
        emp = _parse_employee_count(employee_count)
        if emp and emp >= 1000:
            return "Big Tech"
        return "Midsize"

    if any(s in stage for s in ("series d", "series e", "series f", "series g")):
        return "Elite Startup"

    funding_amt = _parse_funding_amount(total_funding)
    if funding_amt and funding_amt >= 500_000_000:
        return "Elite Startup"

    if any(s in stage for s in ("series b", "series c")):
        if funding_amt and funding_amt >= 100_000_000:
            return "Elite Startup"
        return "Growth Stage"

    if "series a" in stage:
        emp = _parse_employee_count(employee_count)
        if emp and emp > 100:
            return "Growth Stage"
        return "Early Startup"

    # Board-derived YC stages (startup_boards): "yc w19 (early)".
    if stage == "yc" or stage.startswith("yc "):
        return "Growth Stage" if "growth" in stage else "Early Startup"

    # Text-derived stages (company_signals): a Series letter above still wins.
    if "unicorn" in stage:
        return "Elite Startup"

    if "venture" in stage or "vc backed" in stage:
        return "Growth Stage"

    if any(s in stage for s in ("seed", "pre-seed", "pre seed", "angel", "bootstrap")):
        return "Early Startup"

    return None


def classify_company(
    company_name: str,
    funding_stage: str | None = None,
    total_funding: str | None = None,
    employee_count: str | None = None,
    source_category: str | None = None,
) -> str:
    """Classify a company into a type tier.

    Priority: known-list > funding heuristic > employee count > source
    category > Unknown. ``source_category`` is the scraper category of the
    board the job came from (see :data:`_SOURCE_CATEGORY_TIER`); it only
    influences the result when no stronger signal identified the company.
    """
    # 1. Known-list matching
    known = known_list_tier(company_name)
    if known:
        return known

    # 2. Funding stage heuristics
    if funding_stage:
        tier = _tier_from_funding_stage(funding_stage, total_funding, employee_count)
        if tier:
            return tier

    # 3. Employee count fallback
    emp = _parse_employee_count(employee_count)
    if emp is not None:
        if emp >= 10_000:
            return "Enterprise"
        if emp >= 1_000:
            return "Midsize"
        if emp >= 200:
            return "Growth Stage"  # could be midsize or growth
        if emp >= 50:
            return "Growth Stage"
        return "Early Startup"

    # 4. Funding amount alone
    funding_amt = _parse_funding_amount(total_funding)
    if funding_amt is not None:
        if funding_amt >= 100_000_000:
            return "Elite Startup"
        if funding_amt >= 10_000_000:
            return "Growth Stage"
        return "Early Startup"

    # 5. Source-category fallback — a startup-leaning board is a strong hint
    #    that an otherwise-unidentifiable company is a startup.
    if source_category and source_category in _SOURCE_CATEGORY_TIER:
        return _SOURCE_CATEGORY_TIER[source_category]

    return "Unknown"


# =========================================================================
# Metro area mapping (cities that belong to the same metro / commute zone)
# =========================================================================

METRO_AREAS: dict[str, set[str]] = COMMUTE_METROS


def _find_metro(city: str) -> str | None:
    """Given a city name, return the metro area it belongs to (or None)."""
    city_lower = city.lower().strip()
    for metro, cities in METRO_AREAS.items():
        if city_lower in cities:
            return metro
    return None


# =========================================================================
# Location parsing and filtering
# =========================================================================

_US_STATES = {
    "AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "FL", "GA",
    "HI", "ID", "IL", "IN", "IA", "KS", "KY", "LA", "ME", "MD",
    "MA", "MI", "MN", "MS", "MO", "MT", "NE", "NV", "NH", "NJ",
    "NM", "NY", "NC", "ND", "OH", "OK", "OR", "PA", "RI", "SC",
    "SD", "TN", "TX", "UT", "VT", "VA", "WA", "WV", "WI", "WY", "DC",
}

_STATE_NAME_TO_ABBR: dict[str, str] = {
    "alabama": "AL", "alaska": "AK", "arizona": "AZ", "arkansas": "AR",
    "california": "CA", "colorado": "CO", "connecticut": "CT", "delaware": "DE",
    "florida": "FL", "georgia": "GA", "hawaii": "HI", "idaho": "ID",
    "illinois": "IL", "indiana": "IN", "iowa": "IA", "kansas": "KS",
    "kentucky": "KY", "louisiana": "LA", "maine": "ME", "maryland": "MD",
    "massachusetts": "MA", "michigan": "MI", "minnesota": "MN",
    "mississippi": "MS", "missouri": "MO", "montana": "MT", "nebraska": "NE",
    "nevada": "NV", "new hampshire": "NH", "new jersey": "NJ",
    "new mexico": "NM", "new york": "NY", "north carolina": "NC",
    "north dakota": "ND", "ohio": "OH", "oklahoma": "OK", "oregon": "OR",
    "pennsylvania": "PA", "rhode island": "RI", "south carolina": "SC",
    "south dakota": "SD", "tennessee": "TN", "texas": "TX", "utah": "UT",
    "vermont": "VT", "virginia": "VA", "washington": "WA",
    "west virginia": "WV", "wisconsin": "WI", "wyoming": "WY",
    "district of columbia": "DC",
}

# Common non-US countries/regions that appear in job locations
_NON_US_COUNTRIES = {
    "india", "canada", "uk", "united kingdom", "germany", "france", "brazil",
    "australia", "japan", "china", "singapore", "ireland", "netherlands",
    "mexico", "israel", "sweden", "spain", "italy", "poland", "argentina",
    "colombia", "chile", "portugal", "switzerland", "austria", "belgium",
    "denmark", "finland", "norway", "south korea", "taiwan", "philippines",
    "vietnam", "thailand", "indonesia", "malaysia", "new zealand", "czech republic",
    "romania", "hungary", "ukraine", "turkey", "egypt", "south africa", "nigeria",
    "kenya", "pakistan", "bangladesh", "sri lanka", "nepal", "costa rica",
    "united arab emirates", "uae", "saudi arabia", "qatar", "dubai",
}

_COUNTRY_ALIASES = {
    "uk": "united kingdom",
    "uae": "united arab emirates",
}

# US-inclusive indicators in a remote-scope string (keep for a US user).
_US_REGION_TOKENS = (
    "usa only", "us only", "u.s. only", "united states", "us-based", "us based",
    "us remote", "remote us", "north america", "americas",
)
# Clearly-foreign multi-country regions (no specific country, but not US).
_FOREIGN_REGION_TOKENS = (
    "emea", "apac", "latam", "europe", "european", "asia pacific", "asia",
    "africa", "middle east", "latin america",
)

_REMOTE_KEYWORDS = {"remote", "work from home", "wfh", "anywhere", "distributed"}
_HYBRID_KEYWORDS = {"hybrid", "in-office", "in office", "on-site", "onsite", "days in office", "office days"}
_ONSITE_KEYWORDS = {"on-site only", "onsite only", "in-person", "in person", "no remote"}

# Regex patterns that strongly indicate hybrid/in-office requirements in descriptions
_HYBRID_PATTERNS = [
    r"\d+\s*(?:days?|x)\s*(?:per|a|each|\/)\s*week\s*(?:in|at|from)?\s*(?:the\s+)?(?:office|on.?site)",
    r"(?:in|at|from)\s*(?:the\s+)?office\s*\d+\s*(?:days?|x)\s*(?:per|a|each|\/)\s*week",
    r"(?:office|on.?site)\s*(?:presence|attendance)\s*(?:required|expected|mandatory)",
    r"return\s+to\s+(?:the\s+)?office",
    r"(?:must|required to|expected to|need to)\s+(?:be\s+)?(?:in|at|come\s+to)\s+(?:the\s+)?office",
    r"(?:work|report)\s+(?:from|at|in)\s+(?:the|our)\s+(?:office|location|site|campus)",
    r"days?\s+(?:in|at)\s+(?:the\s+)?office",
    r"(?:in|at)\s+(?:the\s+)?office\s+(?:at\s+least|minimum)",
    r"flexible\s+(?:hybrid|work\s+arrangement)",
    r"combination\s+of\s+(?:remote|in.office|office)",
]


def parse_location(raw_location: str, is_remote: bool = False) -> dict:
    """Parse a raw location string into {city, state, is_remote}.

    Handles formats: "City, ST", "City, StateName", "City, State, Country",
    "Country, ST, City" (reversed), and non-US locations.  Returns
    ``country="non-us"`` when a known foreign country is detected.
    """
    result: dict = {
        "city": "",
        "state": "",
        "is_remote": is_remote,
        "country": "",
        "country_name": "",
    }

    if not raw_location:
        return result

    loc = raw_location.strip()
    loc_lower = loc.lower()

    if re.fullmatch(r"(united states of america|united states|usa|us|u\.s\.)", loc_lower):
        result["country"] = "US"
        result["country_name"] = "united states"
        return result

    # Detect remote
    for kw in _REMOTE_KEYWORDS:
        if kw in loc_lower:
            result["is_remote"] = True
            break

    matched_non_us_token = ""
    for country in sorted(_NON_US_COUNTRIES, key=len, reverse=True):
        # Match as whole word at end or as a comma-separated part
        if re.search(r"(?:^|,\s*)" + re.escape(country) + r"(?:\s*$|,)", loc_lower):
            result["country"] = "non-us"
            result["country_name"] = _COUNTRY_ALIASES.get(country, country)
            matched_non_us_token = country
            break

    # Strip remote/hybrid noise to find underlying city
    cleaned = re.sub(
        r"\b(remote|hybrid|work from home|wfh|anywhere|distributed)\b",
        "",
        loc,
        flags=re.IGNORECASE,
    )
    # Strip country suffixes
    cleaned = re.sub(
        r",?\s*\b(United States of America|United States|US|USA|U\.S\.)\b",
        "",
        cleaned,
        flags=re.IGNORECASE,
    )
    if matched_non_us_token:
        cleaned = re.sub(
            r"(?:,\s*|\b)" + re.escape(matched_non_us_token) + r"\s*$",
            "",
            cleaned,
            flags=re.IGNORECASE,
        )
    cleaned = cleaned.strip(" ,-()/")

    # Try "City, ST" or "City, ST ZIP"
    match = re.match(r"^([A-Za-z\s.'-]+),\s*([A-Z]{2})\b", cleaned.strip())
    if match and match.group(2) in _US_STATES:
        result["city"] = match.group(1).strip()
        result["state"] = match.group(2).strip()
        result["country"] = "US"
        result["country_name"] = "united states"
        return result

    # Try "City, Full State Name" (e.g. "O'Fallon, Missouri")
    match = re.match(r"^([A-Za-z\s.'-]+),\s*([A-Za-z\s]+)$", cleaned.strip())
    if match:
        state_name = match.group(2).strip().lower()
        abbr = _STATE_NAME_TO_ABBR.get(state_name)
        if abbr:
            result["city"] = match.group(1).strip()
            result["state"] = abbr
            result["country"] = "US"
            result["country_name"] = "united states"
            return result

    # Try reversed "ST, City" or "Country, ST, City" format
    parts = [p.strip() for p in cleaned.split(",")]
    if len(parts) >= 2:
        # Check if any part is a 2-letter US state code
        for i, part in enumerate(parts):
            if part.upper() in _US_STATES and len(part.strip()) == 2:
                result["state"] = part.upper()
                result["country"] = "US"
                result["country_name"] = "united states"
                # City is the part after the state code, or before if reversed
                remaining = [p for j, p in enumerate(parts) if j != i and p.upper() not in _US_STATES and len(p) > 2]
                if remaining:
                    result["city"] = remaining[-1].strip()
                return result

    # Try just a 2-letter state code
    match = re.match(r"^([A-Z]{2})$", cleaned.strip())
    if match and match.group(1) in _US_STATES:
        result["state"] = match.group(1)
        result["country"] = "US"
        result["country_name"] = "united states"
        return result

    # Try a full state name only, with optional "State" suffix
    state_name_only = cleaned.strip().lower().removesuffix(" state").strip()
    abbr = _STATE_NAME_TO_ABBR.get(state_name_only)
    if abbr:
        result["state"] = abbr
        result["country"] = "US"
        result["country_name"] = "united states"
        return result

    # Fallback: keep city-like text so city-only preferences such as
    # "Seattle" or "New York" still participate in matching.
    if re.match(r"^[A-Za-z\s.'-]+$", cleaned.strip()):
        result["city"] = cleaned.strip()
        if result["country"] == "non-us":
            return result
        return result

    return result


def _normalize_location_text(value: str) -> str:
    """Return a normalized lowercase string for broad location matching."""
    return re.sub(r"[^a-z0-9\s,]", "", value.lower()).strip(" ,")


def _matches_preferred_location_strings(
    job_location: str,
    parsed_job_location: dict,
    preferred_locations: list[str] | None,
) -> bool:
    """Match canonical raw preferred locations against a job location."""
    if not preferred_locations:
        return False

    job_norm = _normalize_location_text(job_location)

    for preferred in preferred_locations:
        if not preferred:
            continue

        pref_norm = _normalize_location_text(preferred)
        if pref_norm and (pref_norm in job_norm or job_norm in pref_norm):
            return True

        parsed_pref = parse_location(preferred)

        pref_country = parsed_pref.get("country_name", "")
        job_country = parsed_job_location.get("country_name", "")
        if pref_country and job_country and pref_country == job_country:
            pref_city = _normalize_location_text(parsed_pref.get("city", ""))
            job_city = _normalize_location_text(parsed_job_location.get("city", ""))
            if not pref_city or pref_city == job_city:
                return True

        pref_state = parsed_pref.get("state", "")
        job_state = parsed_job_location.get("state", "")
        if pref_state and job_state and pref_state.upper() == job_state.upper():
            pref_city = _normalize_location_text(parsed_pref.get("city", ""))
            job_city = _normalize_location_text(parsed_job_location.get("city", ""))
            if not pref_city or pref_city == job_city:
                return True

        pref_city = _normalize_location_text(parsed_pref.get("city", ""))
        job_city = _normalize_location_text(parsed_job_location.get("city", ""))
        if pref_city and job_city and pref_city == job_city:
            return True

    return False


def _has_explicit_statewide_preference(
    job_state: str,
    preferred_locations: list[str] | None,
) -> bool:
    """Return True when the user explicitly selected a state-wide preference.

    Examples:
    - "California" -> explicit state-wide preference for CA
    - "Los Angeles, CA" -> not state-wide; city-specific preference
    """
    if not job_state or not preferred_locations:
        return False

    for preferred in preferred_locations:
        if not preferred:
            continue
        parsed_pref = parse_location(preferred)
        if (
            parsed_pref.get("state", "").upper() == job_state.upper()
            and not parsed_pref.get("city", "")
            and parsed_pref.get("country", "") == "US"
        ):
            return True
    return False


def _split_location_candidates(job_location: str) -> list[str]:
    """Split a raw location field into candidate segments.

    Many boards emit multi-location strings like
    "Denver, CO; Los Angeles, CA; Remote". We should accept a job if any
    listed location matches the user's preference.
    """
    if not job_location:
        return [""]
    parts = [
        part.strip(" ,")
        for part in re.split(r"\s*;\s*|\s*\|\s*", job_location)
        if part.strip(" ,")
    ]
    if not parts:
        return [job_location]
    return parts


def _coerce_place_scope(place: dict[str, Any]) -> str:
    scope = str(place.get("match_scope", "") or "").strip().lower()
    if scope in {"city", "metro", "region", "country"}:
        return scope
    kind = str(place.get("kind", "") or "").strip().lower()
    if kind in {"region", "country"}:
        return kind
    return "city"


def _normalize_state_code(value: str) -> str:
    normalized = str(value or "").strip()
    if not normalized:
        return ""
    if normalized.upper() in _US_STATES:
        return normalized.upper()
    state_key = normalized.lower().replace(".", "").removesuffix(" state").strip()
    return _STATE_NAME_TO_ABBR.get(state_key, normalized)


def _normalize_preferred_place(place: Any) -> dict[str, str]:
    if isinstance(place, str):
        place = {"label": place}
    if not isinstance(place, dict):
        return {"label": "", "scope": "city", "city": "", "state": "", "country": ""}

    label = str(place.get("label", "") or "").strip()
    parsed = parse_location(label)
    state = str(parsed.get("state", "") or "").strip() or _normalize_state_code(
        str(place.get("region", "") or "").strip()
    )
    country = str(place.get("country", "") or "").strip().lower()
    if not country:
        if parsed.get("country") == "US":
            country = "united states"
        else:
            country = str(parsed.get("country_name", "") or "").strip().lower()
    return {
        "label": label,
        "scope": _coerce_place_scope(place),
        "city": str(place.get("city", "") or parsed.get("city", "") or "").strip(),
        "state": state,
        "country": country,
    }


def _country_matches_place(parsed_job_location: dict, place: dict[str, str]) -> bool:
    job_country = str(parsed_job_location.get("country_name", "") or "").strip().lower()
    place_country = place.get("country", "").strip().lower()
    if place_country and job_country:
        return place_country == job_country
    if place_country == "united states":
        return parsed_job_location.get("country") == "US"
    return False


def _region_matches_place(job_location: str, parsed_job_location: dict, place: dict[str, str]) -> bool:
    place_state = place.get("state", "").strip()
    if place_state and parsed_job_location.get("state"):
        if place_state.upper() == str(parsed_job_location.get("state", "")).upper():
            return True

    region_norm = _normalize_location_text(place.get("state", ""))
    job_norm = _normalize_location_text(job_location)
    if region_norm and region_norm in job_norm:
        if not place.get("country") or _country_matches_place(parsed_job_location, place):
            return True
    return False


def _city_matches_place(job_location: str, parsed_job_location: dict, place: dict[str, str]) -> bool:
    place_city = _normalize_location_text(place.get("city", ""))
    if not place_city:
        return False

    job_city = _normalize_location_text(str(parsed_job_location.get("city", "") or ""))
    if not job_city:
        return place_city in _normalize_location_text(job_location)

    if place_city != job_city:
        return False

    place_state = place.get("state", "").strip()
    job_state = str(parsed_job_location.get("state", "") or "").strip()
    if place_state and job_state and place_state.upper() != job_state.upper():
        return False

    if place.get("country") and parsed_job_location.get("country_name"):
        if not _country_matches_place(parsed_job_location, place):
            return False

    return True


def _metro_matches_place(job_location: str, parsed_job_location: dict, place: dict[str, str]) -> bool:
    if _city_matches_place(job_location, parsed_job_location, place):
        return True

    place_city = place.get("city", "").strip()
    job_city = str(parsed_job_location.get("city", "") or "").strip()
    if not place_city or not job_city:
        return False

    place_metro = _find_metro(place_city)
    job_metro = _find_metro(job_city)
    return bool(place_metro and job_metro and place_metro == job_metro)


def _matches_preferred_places(
    job_location: str,
    preferred_places: list[dict[str, Any]] | None,
) -> bool:
    if not preferred_places:
        return False

    for candidate in _split_location_candidates(job_location):
        parsed_candidate = parse_location(candidate)
        for raw_place in preferred_places:
            place = _normalize_preferred_place(raw_place)
            scope = place.get("scope", "city")
            if scope == "country" and _country_matches_place(parsed_candidate, place):
                return True
            if scope == "region" and _region_matches_place(candidate, parsed_candidate, place):
                return True
            if scope == "metro" and _metro_matches_place(candidate, parsed_candidate, place):
                return True
            # A city preference accepts its metro / commute zone too — a user who
            # picks "Los Angeles" expects Santa Monica, Pasadena, Marina del Rey,
            # etc. Metro expansion is bounded to the commute zone (METRO_AREAS),
            # so a different metro in the same state (San Diego) is still rejected.
            if scope == "city" and (
                _city_matches_place(candidate, parsed_candidate, place)
                or _metro_matches_place(candidate, parsed_candidate, place)
            ):
                return True
    return False


# Region/country/scope qualifiers that make a REMOTE listing look like it has a
# physical location ("USA Only", "Worldwide", "Europe Only") when it doesn't.
# Stripping these before the city check keeps board-metadata-remote region
# strings classified as remote instead of being downgraded to hybrid.
_REMOTE_SCOPE_NOISE = (
    {"only", "worldwide", "global", "north america", "americas"}
    | set(_FOREIGN_REGION_TOKENS)
    | set(_NON_US_COUNTRIES)
)


def _has_physical_location(location: str) -> bool:
    """Check if the location string contains a real city/state (not just 'Remote').

    A bare country/region scope ("USA Only", "Worldwide", "Europe Only") is NOT
    a physical location — only a concrete city/state (e.g. "Durham, NC") is.
    """
    if not location:
        return False
    cleaned = re.sub(
        r"\b(remote|hybrid|work from home|wfh|anywhere|distributed)\b",
        "", location, flags=re.IGNORECASE,
    )
    cleaned = re.sub(r",?\s*\b(United States|US|USA|U\.S\.)\b", "", cleaned, flags=re.IGNORECASE)
    # Strip region/country scope qualifiers so a country/region-only remote
    # string doesn't read as a physical city.
    for token in sorted(_REMOTE_SCOPE_NOISE, key=len, reverse=True):
        cleaned = re.sub(r"\b" + re.escape(token) + r"\b", "", cleaned, flags=re.IGNORECASE)
    cleaned = cleaned.strip(" ,-()/")
    # Has a city/state if there's meaningful text left (e.g. "Durham, NC")
    return bool(re.search(r"[A-Za-z]{2,}", cleaned))


def _desc_has_hybrid_pattern(desc_lower: str) -> bool:
    """Check description for hybrid/in-office requirement patterns."""
    # Check simple keywords first
    for kw in _HYBRID_KEYWORDS:
        if kw in desc_lower:
            return True
    # Check regex patterns for more nuanced phrases
    for pattern in _HYBRID_PATTERNS:
        if re.search(pattern, desc_lower):
            return True
    return False


def _location_lists_remote_option(loc_lower: str) -> bool:
    """True when the location lists remote as one option beside other places.

    Pinterest posts "San Francisco, CA, US; Remote, US": the remote segment is
    an explicit option, so office boilerplate in the description ("In-Office
    Requirement Statement") must not turn the role hybrid. A bare "Remote" is
    board metadata, not a listed option, so its description still decides.
    """
    segments = [s.strip() for s in re.split(r"[;|\n]", loc_lower) if s.strip()]
    return len(segments) > 1 and any(re.match(r"remote\b", s) for s in segments)


# Explicit remote confirmations in description text. Any of these overrides
# the "city in location -> probably hybrid" skepticism below.
_EXPLICIT_REMOTE_DESC_RE = re.compile(
    r"\b(?:"
    r"fully\s+remote"
    r"|100%?\s*remote"
    r"|remote.first"
    r"|permanently\s+remote"
    r"|all.remote"
    r"|work\s+from\s+anywhere"
    r"|fully\s+distributed"
    r"|(?:this\s+)?(?:role|position|job)\s+is\s+(?:fully\s+|100%?\s*)?remote"
    r")\b"
)


# Motivating case: Berkshire Hathaway Homestate's Built In posting (Dec 2
# 2026) carries jobLocationType TELECOMMUTE, but its description offers a
# "Work From Home Program (up to 2 days per week upon eligibility)" at Bay
# Area offices. A remote flag is too coarse to beat a stated cap on home days.
# Counts stop at four: "up to 5 days" caps nothing.
_WFH_DAY_COUNT = r"(?:[1-4]|one|two|three|four)"
_WFH_DAYS_PER_WEEK = _WFH_DAY_COUNT + r"\s+days?\s*(?:(?:per|a|each|every)\s+|/\s*)week"
_CAPPED_WFH_DAYS_RE = re.compile(
    r"(?:"
    r"\b(?:work(?:ing)?[\s-]+from[\s-]+home|wfh|telework(?:ing)?|work(?:ing)?\s+remotely)\b"
    r"[^.\n]{0,40}?\bup\s+to\s+" + _WFH_DAYS_PER_WEEK +
    r"|\bup\s+to\s+" + _WFH_DAYS_PER_WEEK +
    r"\s+(?:of\s+)?(?:remote(?:ly)?|from\s+home|wfh|telework(?:ing)?)\b"
    r")",
    re.IGNORECASE,
)
# "#LI-Hybrid / #LI-Remote" means the employer allows either, so only a lone
# hybrid tag counts as policy.
_LI_HYBRID_TAG_RE = re.compile(r"#li-hybrid\b", re.IGNORECASE)
_LI_REMOTE_TAG_RE = re.compile(r"#li-remote\b", re.IGNORECASE)


def states_hybrid_policy(description: str) -> bool:
    """True when the posting states a hybrid policy that outranks any remote flag.

    Deliberately narrow. Treating a board's remote flag as a soft hint was
    checked against stored Built In rows and flipped many that are truly
    remote, so only capped work-from-home days or a lone #LI-Hybrid tag count.
    Scans the whole text because both usually sit in the closing benefits
    and tag lines.
    """
    if not description:
        return False
    if _CAPPED_WFH_DAYS_RE.search(description):
        return True
    return bool(_LI_HYBRID_TAG_RE.search(description)) and not _LI_REMOTE_TAG_RE.search(description)


def classify_work_type(
    location: str,
    description: str = "",
    is_remote_hint: bool = False,
    *,
    remote_flag_reported: bool = False,
) -> str:
    """Classify a job as 'remote', 'hybrid', or 'onsite'.

    Checks both the location string and description for signals.
    Hybrid signals override remote signals (stricter classification).

    When the only remote signal comes from the job board's metadata
    (is_remote_hint) but the job has a physical location and no
    explicit 'fully remote' confirmation in the description, we
    scan the description more aggressively for hybrid/office patterns
    since job boards frequently mislabel hybrid jobs as remote.

    ``remote_flag_reported`` (keyword-only) marks is_remote_hint as a
    definitive ATS-reported flag (e.g. Ashby's ``isRemote``, Lever's
    ``workplaceType``) rather than board-metadata guesswork — the
    text-heuristic downgrade is skipped for those jobs. Explicit hybrid/
    onsite keywords in the location string still win, and so does a hybrid
    policy stated in the description (:func:`states_hybrid_policy`).

    Returns
    -------
    'remote' | 'hybrid' | 'onsite'
    """
    loc_lower = location.lower() if location else ""
    desc_lower = description.lower()[:4000] if description else ""

    trusted_remote = is_remote_hint and remote_flag_reported

    remote_in_location = any(kw in loc_lower for kw in _REMOTE_KEYWORDS)
    has_remote = is_remote_hint or remote_in_location
    has_hybrid = any(kw in loc_lower for kw in _HYBRID_KEYWORDS)
    has_onsite = any(kw in loc_lower for kw in _ONSITE_KEYWORDS)

    # Always scan description for hybrid/office signals — unless the ATS
    # reported a definitive remote flag, which outranks office chatter in
    # the description ("optional office", relocation blurbs, etc.).
    if (
        not has_hybrid
        and not has_onsite
        and not trusted_remote
        and not _location_lists_remote_option(loc_lower)
    ):
        has_hybrid = _desc_has_hybrid_pattern(desc_lower)

    # Look for explicit remote confirmation in description
    confirmed_remote_in_desc = bool(_EXPLICIT_REMOTE_DESC_RE.search(desc_lower))
    if confirmed_remote_in_desc:
        has_remote = True

    # KEY FIX: When the only remote signal is from the job board's metadata
    # (is_remote_hint) and there's a physical location like "Durham, NC",
    # be skeptical. Job boards frequently mislabel hybrid jobs as remote.
    # Require confirmation from the description or location text itself —
    # unless the flag is ATS-reported (remote_flag_reported), which we trust.
    hint_only_remote = (
        is_remote_hint
        and not remote_flag_reported
        and not remote_in_location
        and not confirmed_remote_in_desc
    )
    if hint_only_remote and _has_physical_location(location):
        # The board says remote but the posting has a specific city —
        # downgrade to hybrid unless description explicitly says remote.
        if has_hybrid:
            return "hybrid"
        # Even without hybrid keywords, a physical location + no remote
        # confirmation in the text is suspicious — call it hybrid.
        return "hybrid"

    # Hybrid overrides remote (if location says both "remote" and "hybrid",
    # it's hybrid — e.g. "Remote / Hybrid in San Francisco")
    if has_hybrid:
        return "hybrid"
    if has_onsite:
        return "onsite"
    if has_remote:
        return "hybrid" if states_hybrid_policy(description) else "remote"

    return "onsite"


def classify_job_work_type(job: dict) -> tuple[str, str]:
    """Classify a job dict's work type. Returns (work_type, confidence).

    Confidence follows the shared contract: 'reported' when the scraper
    carried a definitive remote flag (``remote_flag_reported``, stamped by
    ATS scrapers from e.g. Ashby's ``isRemote``), else 'inferred'. Reported
    jobs skip the text-heuristic hybrid downgrade in
    :func:`classify_work_type`.
    """
    reported = bool(job.get("remote_flag_reported"))
    work_type = classify_work_type(
        job.get("location", "") or "",
        job.get("description", "") or "",
        bool(job.get("is_remote", False)),
        remote_flag_reported=reported,
    )
    return work_type, ("reported" if reported else "inferred")


def _remote_region_scope(raw_location: str) -> str:
    """Best-effort country scope of a REMOTE job from its location string.

    Returns 'united states' when US-inclusive, a specific foreign country name
    when one is named, 'non-us' for a clearly-foreign multi-country region, or
    '' when ambiguous/unspecified (bare 'Remote', 'Worldwide', 'Anywhere').
    Only EXPLICIT signals produce a non-empty scope so ambiguous remote is kept.
    """
    if not raw_location:
        return ""
    low = raw_location.lower()
    # Check US first so a multi-region string that INCLUDES the US is kept
    # (keep-if-any-match, e.g. "Remote (US/EU)").
    if any(tok in low for tok in _US_REGION_TOKENS):
        return "united states"
    if re.search(r"(?:^|[\s,\-/(])(usa?|u\.s\.?)(?:[\s,\-/).]|$)", low):
        return "united states"
    for country in sorted(_NON_US_COUNTRIES, key=len, reverse=True):
        if re.search(r"(?:^|[\s,\-/(])" + re.escape(country) + r"(?:[\s,\-/).]|$)", low):
            return _COUNTRY_ALIASES.get(country, country)
    if any(tok in low for tok in _FOREIGN_REGION_TOKENS):
        return "non-us"
    return ""


_US_COUNTRY_TERMS = (
    "united states of america",
    "united states",
    "u.s.a.",
    "u.s.",
    "usa",
    "us",
)


def _is_nationwide_us(job_location: str) -> bool:
    """True when the location is a bare US country term as a whole string or a
    ';'-separated segment ("United States", "Draper, UT; United States"), but
    not a specific US city ("New York, United States")."""
    if not job_location:
        return False
    collapsed = job_location.strip().lower().replace("; ", ";").replace(" ;", ";")
    segments = [seg.strip() for seg in collapsed.split(";")]
    return any(seg in _US_COUNTRY_TERMS for seg in segments)


def _seeker_is_us(
    preferred_countries: list[str] | None,
    preferred_states: list[str] | None,
    preferred_cities: list[str] | None,
    preferred_places: list[dict[str, Any]] | None,
) -> bool:
    """True when the seeker's own preferences are US-based, so US-nationwide
    postings are reachable for them and a non-US seeker never inherits that."""
    if preferred_countries:
        wants = {c.strip().lower() for c in preferred_countries}
        if wants & {t.rstrip(".") for t in _US_COUNTRY_TERMS} or wants & set(_US_COUNTRY_TERMS):
            return True
        # A non-US country preference means not a US seeker.
        return False
    if preferred_states:
        return True
    for place in preferred_places or []:
        if str(place.get("country_code", "")).upper() == "US":
            return True
    return False


def _matches_named_area(
    job_location: str,
    preferred_locations: list[str] | None,
    preferred_places: list[dict[str, Any]] | None,
) -> bool:
    """A saved area ("San Gabriel Valley (626)") accepts any of its cities.
    Its label parses as no city or state, so the rules below can't see it."""
    labels = list(preferred_locations or [])
    labels += [
        str(place.get("label", "") if isinstance(place, dict) else place or "")
        for place in (preferred_places or [])
    ]
    for label in labels:
        area = named_area_for(label)
        if area and location_in_area(job_location, area):
            return True
    return False


def location_matches_preferences(
    job_location: str,
    is_remote: bool,
    preferred_states: list[str] | None = None,
    preferred_cities: list[str] | None = None,
    preferred_locations: list[str] | None = None,
    remote_only: bool = False,
    include_remote: bool = True,
    work_type: str = "",
    preferred_places: list[dict[str, Any]] | None = None,
    preferred_countries: list[str] | None = None,
    nationwide_ok: bool = True,
    title: str = "",
) -> bool:
    """Check if a job location matches user preferences.

    Rules:
    1. If remote_only=True, only truly remote jobs pass (hybrid/onsite rejected).
    2. Fully remote jobs pass (unless they're actually hybrid).
    3. Hybrid and onsite jobs can match canonical preferred_locations
       directly (city/country/region), or fall back to state/city rules.
    4. If no preferences configured -> pass (no filtering).
    """
    # No preferences = no filtering
    if (
        not preferred_states and not preferred_cities and not preferred_locations
        and not preferred_places and not preferred_countries
        and not remote_only and include_remote
    ):
        return True

    # Use work_type if provided, otherwise fall back to basic detection
    wt = work_type or classify_work_type(job_location, "", is_remote)
    # Without a caller verdict, a board remote flag next to a town reads as
    # hybrid; a title saying "Remote (US)" is the posting's own confirmation.
    if not work_type and is_remote and wt != "remote" and title_states_remote(title):
        wt = "remote"

    # Rule 1: remote_only mode — only truly remote passes
    if remote_only:
        return wt == "remote"

    # Rule 2: Respect explicit remote exclusion
    if wt == "remote" and not include_remote:
        return False

    # Rule 3: Fully remote passes (but NOT hybrid) — optionally scoped to the
    # user's country. When preferred_countries is set (e.g. derived from US
    # locations), drop remote jobs EXPLICITLY scoped to a different country/
    # region (e.g. "Remote - India", "Europe Only") while keeping US-scoped,
    # worldwide, and bare "Remote" listings.
    if wt == "remote":
        if preferred_countries:
            scope = _remote_region_scope(job_location)
            if not scope and title:
                scope = _remote_region_scope(title_remote_qualifier(title))
            if scope:
                wants = {c.strip().lower() for c in preferred_countries}
                if scope.lower() not in wants:
                    return False
        return True

    # A bare-country "United States" role is nationwide: reachable from any US
    # place. Without this it reads as an onsite job elsewhere and gets purged,
    # which hid every US-wide posting from a seeker who saved a US city. The
    # rescue is for UNCERTAIN bare-country rows; a caller that just got a
    # confident hybrid/onsite verdict from AI passes nationwide_ok=False so a
    # remote-washed role can't be kept as nationwide after it's unmasked.
    if nationwide_ok and _is_nationwide_us(job_location) and _seeker_is_us(
        preferred_countries, preferred_states, preferred_cities, preferred_places
    ):
        return True

    if _matches_named_area(job_location, preferred_locations, preferred_places):
        return True

    if preferred_places:
        return _matches_preferred_places(job_location, preferred_places)

    # Rule 4: Hybrid and onsite must match state/city
    parsed = parse_location(job_location, is_remote)

    if _matches_preferred_location_strings(job_location, parsed, preferred_locations):
        return True

    # Non-US locations: reject when user has US state/city preferences
    if parsed.get("country") == "non-us":
        return False

    # If location is empty or unparseable AND the raw string looks non-empty,
    # check if any preferred location words appear before rejecting.
    if not parsed["city"] and not parsed["state"]:
        if not job_location or not job_location.strip():
            return True  # empty → benefit of the doubt
        # Check if unparseable text contains a preferred city/location name
        loc_lower = job_location.lower()
        for city in (preferred_cities or []):
            if city.lower() in loc_lower:
                return True
        for loc in (preferred_locations or []):
            if loc.lower().split(",")[0].strip() in loc_lower:
                return True
        return False

    # City-level matching with metro area awareness
    if preferred_cities and parsed["city"]:
        job_city = parsed["city"].lower()
        job_metro = _find_metro(parsed["city"])
        for pref_city in preferred_cities:
            pref_lower = pref_city.lower()
            # Direct city match
            if pref_lower in job_city or job_city in pref_lower:
                return True
            # Metro area match: job's city is in the same metro as the preferred city
            pref_metro = _find_metro(pref_city)
            if pref_metro and pref_metro == job_metro:
                return True

    # State-level fallback only applies when the preference is truly state-wide.
    # A city preference like "Los Angeles, CA" should not expand to all of
    # California just because we also derived "CA" while parsing it.
    if preferred_states and parsed["state"]:
        normalized_states = [s.upper() for s in preferred_states]
        job_state = parsed["state"].upper()
        if job_state in normalized_states and (
            (not preferred_cities and not preferred_locations)
            or _has_explicit_statewide_preference(job_state, preferred_locations)
        ):
            return True

    # No match
    return False

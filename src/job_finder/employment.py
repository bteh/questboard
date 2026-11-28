"""Classify a career posting's stated employment type: contract or not.

Owner request, 2026-11-28: contract and consulting roles are often easier to
land than full-time ones, can convert to full-time, and EDD lets a claimant
work part-time and still collect a reduced benefit. Find Work had no way to
see them: JobSpy's job_type was dropped at save time, and the staffing-agency
rule hid most contract work (agencies are the employer of record for most
W2 contracts).

Types:
- "contract_to_hire"  the posting says it can convert (C2H, temp-to-perm)
- "contract"          a stated contract or contractor engagement
- "temp"              a stated temporary role
- ""                  nothing stated; never guessed

Only stated wording counts. A miss leaves a row untagged; a false hit would
put a salaried procurement job ("Senior Contract Administrator") under the
contract filter, so the title rule refuses contract-as-subject-matter titles.
Every rule is pinned by a real posting in tests/test_employment_type.py.
"""

from __future__ import annotations

import re

CONTRACT_TO_HIRE = "contract_to_hire"
CONTRACT = "contract"
TEMP = "temp"
CONTRACT_TYPES: tuple[str, ...] = (CONTRACT_TO_HIRE, CONTRACT, TEMP)

# Contract as the job's subject, not its terms: Indeed, Nov 28 2026, "Senior
# Contract Administrator (IT Purchasing Specialist)" at Cordoba Corporation
# came back from an IT support search marked full-time.
_SUBJECT_NOUNS = (
    r"administrator|admin|administration|manager|management|specialist|analyst"
    r"|negotiator|attorney|lawyer|counsel|coordinator|compliance|officer|director"
    r"|associate|paralegal|review|reviewer|lifecycle|clerk|estimator|relations"
    r"|closeout|pricing|writer|drafting|support specialist|accountant|auditor"
)
# "Contracts" (plural) never matches: the word boundary needs the noun to end.
_TITLE_CONTRACT_RE = re.compile(
    rf"\bcontract(?:or)?\b(?!\s+(?:{_SUBJECT_NOUNS})\b)", re.IGNORECASE
)

_TO_HIRE_RE = re.compile(
    r"\bcontract[- ]to[- ](?:hire|perm(?:anent)?)\b"
    r"|\bc2h\b"
    r"|\btemp(?:orary)?[- ]to[- ](?:hire|perm(?:anent)?)\b"
    r"|\bright[- ]to[- ]hire\b",
    re.IGNORECASE,
)

_TITLE_TEMP_RE = re.compile(r"\btemp(?:orary)?\b", re.IGNORECASE)

# Engagement wording only. A bare "contract" in a description is usually
# subject matter ("manage vendor contracts"), and a bare "1099" is a
# bookkeeper's form, so neither counts alone.
_DESC_CONTRACT_RE = re.compile(
    r"\b\d{1,2}\s*\+?\s*(?:-\s*\d{1,2}\s*)?[- ]?months?\s+(?:w-?2\s+)?contract\b"
    r"|\b(?:three|six|nine|twelve|eighteen)[- ]months?\s+(?:w-?2\s+)?contract\b"
    r"|\bcontract\s+(?:role|position|assignment|opportunity|engagement|job|gig|basis)\b"
    r"|\b(?:long|short)[- ]term\s+contract\b"
    r"|\bw-?2\s+contract\b|\bcontract\s+(?:on|via)\s+w-?2\b"
    r"|\b1099\s+contract(?:or)?\b|\b(?:on|as)\s+(?:a\s+)?1099\b"
    r"|\bc2c\b|\bcorp[- ]to[- ]corp\b"
    r"|\bcontract\s+(?:duration|length|term)\b|\bduration\s*:\s*\d{1,2}\s*\+?\s*months?\b"
    r"|\bthis\s+is\s+an?\s+(?:\w+\s+){0,2}contract\b",
    re.IGNORECASE,
)

# "This is a full-time role, not a contract position" must not read as one,
# and neither must a full-time post that refuses contractors ("No C2C").
_NEGATED_RE = re.compile(
    r"\b(?:not|no|never|isn't|is not|non)[- ]+(?:an?\s+)?"
    r"(?:temp(?:orary)?|contract(?:or)?s?|c2c|corp[- ]to[- ]corp|1099)\b"
    r"[^.;\n]{0,40}",
    re.IGNORECASE,
)


def _job_type_parts(job_type: str | None) -> set[str]:
    return {part.strip().lower() for part in str(job_type or "").split(",") if part.strip()}


def classify_employment(
    title: str | None,
    description: str | None = None,
    job_type: str | None = None,
) -> str:
    """The posting's stated employment type, or "" when nothing says so.

    ``job_type`` is the board's own label, JobSpy spelling ("fulltime",
    "contract", "temporary", comma-joined when several apply).
    """
    title = str(title or "")
    body = _NEGATED_RE.sub(" ", str(description or ""))
    if _TO_HIRE_RE.search(title) or _TO_HIRE_RE.search(body):
        return CONTRACT_TO_HIRE
    parts = _job_type_parts(job_type)
    if "contract" in parts or _TITLE_CONTRACT_RE.search(title):
        return CONTRACT
    if "temporary" in parts or _TITLE_TEMP_RE.search(title):
        return TEMP
    if _DESC_CONTRACT_RE.search(body):
        return CONTRACT
    return ""


def employment_type_for_job(job: dict) -> str:
    """A pipeline row's employment type: the stated field, else classified."""
    stated = str(job.get("employment_type") or "").strip().lower()
    if stated in CONTRACT_TYPES:
        return stated
    return classify_employment(job.get("title"), job.get("description"), job.get("job_type"))


def is_contract(employment_type: str | None) -> bool:
    return (employment_type or "") in CONTRACT_TYPES

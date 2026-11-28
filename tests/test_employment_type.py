"""Contract classification, one real posting per rule.

Titles and job_type labels below came back from Indeed on Nov 28 2026 for
"IT support" near Covina and "data engineer" remote, the two searches the
owner asked contract roles for.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from job_finder.employment import (
    CONTRACT,
    CONTRACT_TO_HIRE,
    TEMP,
    classify_employment,
    employment_type_for_job,
    is_contract,
)


@pytest.mark.parametrize(
    "title, description, job_type, expected",
    [
        # Din Tai Fung labeled it full-time on Indeed; the title says contract.
        ("Help Desk Analyst (Contract)", "", "fulltime", CONTRACT),
        ("IT Support Coordinator (Contract Role)", "", "contract", CONTRACT),
        ("Senior AI and Data Engineer, (1099 Contractor)", "", "fulltime, contract", CONTRACT),
        # Indeed's own label with a plain title (Delan Associates).
        ("Data Engineer", "", "contract", CONTRACT),
        ("Operations & Technology Consultant", "", "fulltime, contract", CONTRACT),
        ("IT Help Desk Technician (Temporary)", "", "temporary", TEMP),
        # The Evolvers Group put the terms only in the description.
        (
            "Senior Software Engineer(Data Engineering)",
            "Location: Rockville, MD (Remote) Contract: 12+ months contract Client is",
            "",
            CONTRACT,
        ),
        ("Data Engineer", "This is a 6-month W2 contract with benefits.", "", CONTRACT),
        ("Data Analyst", "Contract-to-hire after 6 months.", "", CONTRACT_TO_HIRE),
        ("Data Engineer (C2H)", "", "contract", CONTRACT_TO_HIRE),
        ("Help Desk Technician", "Temp to perm for the right person.", "temporary", CONTRACT_TO_HIRE),
    ],
)
def test_stated_contract_terms(title, description, job_type, expected):
    assert classify_employment(title, description, job_type) == expected


@pytest.mark.parametrize(
    "title, description, job_type",
    [
        # Procurement jobs from the same IT support search, all salaried.
        ("Senior Contract Administrator (IT Purchasing Specialist)", "", "fulltime"),
        ("Contract Administrator IV - IT Purchasing Specialist", "", "fulltime"),
        ("Director of Contracts", "", ""),
        ("Government Contracts Manager", "", "fulltime"),
        # Subject-matter mentions in a description are not terms.
        (
            "IT Purchasing Specialist",
            "Reviews contract compliance through contract execution.",
            "",
        ),
        ("Bookkeeper", "Prepare 1099 forms and W-2s for vendors.", ""),
        ("Data Engineer", "This is a full-time role, not a contract position.", "fulltime"),
        ("Data Analyst", "Full time with benefits. No C2C or third parties.", "fulltime"),
        ("Data Engineer", "", "fulltime"),
        ("Temperature Controls Technician", "", ""),
        ("", "", ""),
    ],
)
def test_no_stated_contract_means_untagged(title, description, job_type):
    assert classify_employment(title, description, job_type) == ""


def test_stated_field_beats_reclassification():
    job = {"title": "Data Engineer", "employment_type": "contract_to_hire"}
    assert employment_type_for_job(job) == CONTRACT_TO_HIRE
    assert employment_type_for_job({"title": "Help Desk (Contract)"}) == CONTRACT
    assert employment_type_for_job({"title": "Data Engineer", "job_type": "fulltime"}) == ""


def test_is_contract_covers_every_type():
    assert all(is_contract(t) for t in (CONTRACT, CONTRACT_TO_HIRE, TEMP))
    assert not is_contract("")
    assert not is_contract(None)


def test_classifier_is_pure():
    """Pipeline, DB, API, and MCP all import this; it imports none of them."""
    src = Path(__file__).resolve().parents[1] / "src" / "job_finder" / "employment.py"
    imported = {
        (node.module or "") if isinstance(node, ast.ImportFrom) else alias.name
        for node in ast.walk(ast.parse(src.read_text()))
        if isinstance(node, (ast.Import, ast.ImportFrom))
        for alias in node.names
    }
    assert imported <= {"__future__", "re"}, imported

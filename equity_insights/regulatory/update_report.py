"""Procedural update reports for regulatory packages (v0.3).

``build_update_report`` compares an old and a new package with
:func:`equity_insights.regulatory.eap.compare_packages` and reports the
currency indicator for each side at a caller-supplied *today*.  It is a
pure function: it reads no files, writes nothing, activates nothing, and
never calls ``activate_package``.  Its ``recommendation`` is procedural
only — it says whether a human reviewer needs to look at a diff, not
whether a package is legally current, valid, or should be activated.

* ``"review_required"`` — the comparison found added, removed or changed
  entries;
* ``"no_change_detected"`` — both packages were comparable and the
  comparison found no differences;
* ``"insufficient_information"`` — the comparison could not be run
  meaningfully (a package is not an object, *today* is unparseable, or
  neither package carries any comparable target/record entry).

``unresolved_questions`` returns the static, documented list of open
regulatory questions (pending litigation, EAP vintage/profile gaps, and
items not retrieved) so a reviewer can see what this code deliberately
does not answer.  Each entry is ``{"question", "why_it_matters",
"what_would_resolve"}``; no statutory value is asserted here.

Pure standard library.
"""

from __future__ import annotations

import copy
from datetime import date, datetime

from .currency import regulatory_currency
from .eap import compare_packages

__all__ = ["build_update_report", "unresolved_questions"]

_PROCEDURAL_NOTE = (
    "Procedural report only: this never activates a package and makes no "
    "finding on legal currency or validity; activation remains a separate, "
    "explicit human/registry act."
)


def _parse_date(value: object) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if not isinstance(value, str) or len(value.strip()) < 10:
        return None
    try:
        return date.fromisoformat(value.strip()[:10])
    except ValueError:
        return None


def _comparable_key_count(package: object) -> int:
    """Count entries ``compare_packages`` would key, mirroring its rules."""
    if not isinstance(package, dict):
        return 0
    records = package.get("records")
    if isinstance(records, list):
        return sum(
            1
            for record in records
            if isinstance(record, dict)
            and all(
                isinstance(record.get(field), str) and record.get(field).strip()
                for field in ("geography", "population_group", "gender")
            )
        )
    targets = package.get("targets")
    if isinstance(targets, list):
        return sum(
            1
            for target in targets
            if isinstance(target, dict)
            and all(
                isinstance(target.get(field), str) and target.get(field).strip()
                for field in ("sector", "occupational_level", "group")
            )
        )
    return 0


def _package_id(package: object) -> str | None:
    if isinstance(package, dict):
        package_id = package.get("package_id")
        if isinstance(package_id, str) and package_id.strip():
            return package_id
    return None


def build_update_report(old_pkg: dict, new_pkg: dict, today: str) -> dict:
    """Build a procedural diff/currency report for *old_pkg* -> *new_pkg*.

    Returns ``{"generated", "package_ids", "changes", "currency_old",
    "currency_new", "recommendation", "notes"}`` where ``changes`` is the
    verbatim :func:`compare_packages` output, ``currency_*`` are the
    verbatim :func:`regulatory_currency` outputs at *today*, and
    ``generated`` is the normalized ISO date of *today* (or ``str(today)``
    when *today* is unparseable).  Never activates either package.
    """
    today_date = _parse_date(today)
    generated = today_date.isoformat() if today_date is not None else str(today)
    changes = compare_packages(old_pkg, new_pkg)
    currency_old = regulatory_currency(old_pkg, today)
    currency_new = regulatory_currency(new_pkg, today)

    notes = [_PROCEDURAL_NOTE]
    reasons: list[str] = []
    if today_date is None:
        reasons.append("today is not a parseable YYYY-MM-DD date")
    if not isinstance(old_pkg, dict):
        reasons.append("old package is not an object")
    if not isinstance(new_pkg, dict):
        reasons.append("new package is not an object")
    if (
        isinstance(old_pkg, dict)
        and isinstance(new_pkg, dict)
        and _comparable_key_count(old_pkg) == 0
        and _comparable_key_count(new_pkg) == 0
    ):
        reasons.append(
            "neither package carries any comparable target/record entry"
        )

    if reasons:
        recommendation = "insufficient_information"
        notes.append(
            "insufficient_information: comparison cannot support a "
            "no-change finding (" + "; ".join(reasons) + ")"
        )
    elif changes["added"] or changes["removed"] or changes["changed"]:
        recommendation = "review_required"
        notes.append(
            "review_required: "
            f"{len(changes['added'])} added, {len(changes['removed'])} "
            f"removed, {len(changes['changed'])} changed entr"
            f"{'y' if len(changes['changed']) == 1 else 'ies'} detected; "
            "a reviewer must inspect the sources behind the new package "
            "before any activation decision"
        )
    else:
        recommendation = "no_change_detected"
        notes.append(
            "no_change_detected: comparable entries are identical; this "
            "says nothing about whether either package will remain current "
            "after today"
        )
    if currency_old.get("status") == "unknown" or currency_new.get("status") == "unknown":
        notes.append(
            "currency is 'unknown' for at least one package (see "
            "currency_old/currency_new reasons); age alone does not "
            "establish legal currency"
        )

    return {
        "generated": generated,
        "package_ids": {"old": _package_id(old_pkg), "new": _package_id(new_pkg)},
        "changes": changes,
        "currency_old": currency_old,
        "currency_new": currency_new,
        "recommendation": recommendation,
        "notes": notes,
    }


_UNRESOLVED_QUESTIONS: tuple[dict, ...] = (
    {
        "question": (
            "NEASA/Sakeliga Part B (Gauteng Division, Pretoria, Case No. "
            "107022/2025): has the substantive constitutional/review challenge "
            "to ss 15A, 20(2A), 42(1)(aA) and 53(6) and to the Gazette 52514 "
            "sectoral targets and Gazette 52515 regulations been decided?"
        ),
        "why_it_matters": (
            "Part B could in principle declare the provisions invalid or set "
            "the targets/regulations aside. As at the gov.za departmental "
            "statement of 2026-05-28 Part B was still pending, and no Part B "
            "judgment was located in the SAFLII ZAGPPHC 2026 index searched "
            "2026-12-14, so the targets must not be encoded as finally "
            "constitution-proof or as invalidated."
        ),
        "what_would_resolve": (
            "The Part B judgment/order text (SAFLII/High Court) or an official "
            "gov.za statement reporting its outcome; until then Part B stays "
            "unresolved."
        ),
    },
    {
        "question": (
            "Are the SAFLII judgment/order texts available for the Part A "
            "leave-to-appeal chain (High Court 2025-10-16, SCA 2026-03-13, "
            "Constitutional Court CCT 86/26 on 2026-05-22)?"
        ),
        "why_it_matters": (
            "The High Court Part A judgment ([2025] ZAGPPHC 865, 2025-08-28) "
            "and leave refusal ([2025] ZAGPPHC 1257, 2025-10-16) were "
            "retrieved from SAFLII in v0.3, but the SCA and Constitutional "
            "Court Part A dismissals are documented only via the gov.za "
            "statement of 2026-05-28 (no entries were found in the SAFLII "
            "2026 ZASCA/ZACC indexes searched), so their reasoning cannot be "
            "cited, only the reported outcome."
        ),
        "what_would_resolve": (
            "The SCA/CC order or judgment texts (SAFLII or court registry) "
            "for the Part A leave applications."
        ),
    },
    {
        "question": (
            "What is the status/outcome of the DA's challenge to the "
            "Employment Equity amendments (s 15A scheme said to be "
            "unconstitutional), noted by the Minister on gov.za on 2025-05-05?"
        ),
        "why_it_matters": (
            "A second s15A challenge could affect the same targets and "
            "regulations independently of NEASA/Sakeliga Part B; only a "
            "ministerial statement was retrieved, with no case number, court "
            "record or outcome."
        ),
        "what_would_resolve": (
            "The filed case record and any judgment/order text (SAFLII or "
            "gov.za), or an official statement reporting disposition."
        ),
    },
    {
        "question": (
            "Which QLFS third-quarter vintage is the applicable EEA8/EAP "
            "reference for a given EE cycle after QLFS Q3 2025 (released "
            "2025-11-11) superseded Q3 2024?"
        ),
        "why_it_matters": (
            "Gazette 52515 EEA8 pins the series and quarter (Stats SA QLFS "
            "Q3, reviewed annually), not a single year. The shipped EAP "
            "packages are the Q3 2024 vintage with currency_review_due "
            "2025-11-11, so later cycles may require the Q3 2025 vintage; "
            "using the wrong vintage silently changes every EAP-relative "
            "assessment. The CEE 26th Annual Report (encoding QLFS Q3 2025) "
            "was retrieved in v0.3 (see REGULATORY_SOURCES.md v0.3 addendum) "
            "but no 2025Q3-vintage package has been built from it."
        ),
        "what_would_resolve": (
            "Departmental/CEE guidance confirming the applicable vintage for "
            "the cycle in question, or a new verified EAP package for that "
            "vintage with its own review-due date."
        ),
    },
    {
        "question": (
            "For EEA8 population-group x gender profiles, which shipped "
            "package/denominator should downstream code use, and will a "
            "2025Q3-vintage profile package be built?"
        ),
        "why_it_matters": (
            "The Q3 2024 cross-tabulations were retrieved in v0.3 from the "
            "CEE 25th Annual Report 2024/25 s6 (see the v0.3 addendum above; "
            "completed package za-eea8-eap-2024q3-complete, all checksums "
            "verified independently) — this supersedes the v0.2 "
            "not_retrieved status for that vintage. But its provincial "
            "records use the within-province denominator, whereas the "
            "same-shaped keys in the incomplete za-eea8-eap-2024q3 package "
            "encode share-of-national-EAP, so mixing the two silently "
            "corrupts results; and the CEE tables publish percentages only "
            "(no counts, derivation not stated). The incomplete package's "
            "116 cross-tab stubs also remain not_retrieved within that "
            "package by design (missing is never 0)."
        ),
        "what_would_resolve": (
            "Integrator guidance naming the authoritative package/denominator "
            "per use, and/or a verified 2025Q3-vintage package built from "
            "the retrieved CEE 26th Annual Report."
        ),
    },
    {
        "question": (
            "Has a correction or amendment notice to Gazette 52514 "
            "(Determination), Gazette 52515 (Regulations) or Gazette 51684 "
            "(Amendment Act commencement proclamation) been published?"
        ),
        "why_it_matters": (
            "Any such correction could change published target values, "
            "regulation duties or commencement dates already encoded from "
            "those gazettes. v0.3 gov.za index searches (2026-12-14) found "
            "none for those numbers, but gov.za search is imperfect and "
            "print gazettes are published by the Government Printing Works."
        ),
        "what_would_resolve": (
            "A Government Printing Works / gov.za gazette-index search for "
            "52514/52515/51684 corrections, or the correction notice PDF "
            "itself if one exists."
        ),
    },
    {
        "question": (
            "What is the final form/status of the Draft Reviewed Code of "
            "Good Practice on EE Plans (Gazette 55046, GoN 7719, 2026-07-24; "
            "60 days for comment) and of the 2026 labour-law reform bills "
            "(LRA/BCEA/EEA/NMWA, promulgation foreshadowed for 2028 at the "
            "2026-07-21 EE workshops)?"
        ),
        "why_it_matters": (
            "A final s54 Code will guide EE-plan preparation/monitoring and "
            "reforming bills could amend the EEA itself; neither is enacted "
            "law as documented on 2026-12-14, so neither is encoded in any "
            "package value."
        ),
        "what_would_resolve": (
            "The final Code gazette (after the comment period) and, for the "
            "bills, enacted Acts with commencement proclamations."
        ),
    },
    {
        "question": (
            "Are there further commencement proclamations: the remaining "
            "sections of the Employment Equity Amendment Act 4 of 2022 beyond "
            "those commenced on 2025-01-01 by Gazette 51684, and the "
            "Employment Equity Act 55 of 1998 commencement?"
        ),
        "why_it_matters": (
            "Gazette 51684 commenced only listed sections on 2025-01-01 "
            "(partial commencement); effective_status can only report dates "
            "a package documents, so undocumented commencements stay "
            "'unknown' rather than assumed."
        ),
        "what_would_resolve": (
            "Further presidential proclamation(s) in the Gazette fixing "
            "commencement dates, retrieved from gov.za/GPW."
        ),
    },
)


def unresolved_questions() -> list[dict]:
    """Return the static documented list of unresolved regulatory questions.

    Each entry is ``{"question": str, "why_it_matters": str,
    "what_would_resolve": str}``.  A fresh copy is returned on every call so
    callers cannot mutate the documented list.  The list is a review aid
    only; it asserts no statutory value and changes no package.
    """
    return copy.deepcopy(list(_UNRESOLVED_QUESTIONS))

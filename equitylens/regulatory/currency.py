"""Currency indicator for regulatory packages.

``regulatory_currency`` never asserts legal currency beyond the dates a
package itself documents.  It compares *today* (caller-supplied, as an ISO
``YYYY-MM-DD`` string) with the latest ``publication_date`` among the
package's sources and with the package's own ``currency_review_due`` field
when present:

* ``"current"`` — a parseable ``currency_review_due`` exists and *today* is
  on or before it;
* ``"stale"`` — a parseable ``currency_review_due`` exists and *today* is
  after it;
* ``"unknown"`` — no parseable review-due date is recorded, or the dates
  needed for the comparison are missing/unparseable.  The age of the latest
  source is still reported when it can be computed; age alone does not
  establish that a package is (or is not) legally current.

Pure standard library.
"""

from __future__ import annotations

from datetime import date, datetime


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


def regulatory_currency(package: dict, today: str) -> dict:
    """Return ``{"status": ..., "age_days": ..., "reason": ...}`` for *package*.

    ``today`` is an ISO ``YYYY-MM-DD`` date string (``date``/``datetime``
    values are also accepted).  ``age_days`` is the number of days from the
    latest source ``publication_date`` to *today*, or ``None`` when that
    cannot be computed.
    """
    today_date = _parse_date(today)
    if today_date is None:
        return {
            "status": "unknown",
            "age_days": None,
            "reason": (
                "today is not a parseable YYYY-MM-DD date; "
                "no currency assessment is possible"
            ),
        }

    if not isinstance(package, dict):
        return {
            "status": "unknown",
            "age_days": None,
            "reason": "package is not an object; no documented source dates",
        }

    latest: date | None = None
    sources = package.get("sources")
    if isinstance(sources, list):
        for source in sources:
            if isinstance(source, dict):
                published = _parse_date(source.get("publication_date"))
                if published is not None and (latest is None or published > latest):
                    latest = published

    age_days = (today_date - latest).days if latest is not None else None

    review_due_raw = package.get("currency_review_due")
    if review_due_raw is None:
        return {
            "status": "unknown",
            "age_days": age_days,
            "reason": (
                "no currency_review_due is recorded on the package; the "
                f"latest documented source publication_date is "
                f"{latest.isoformat() if latest else 'not documented'} "
                f"(age {age_days} day(s) at {today_date.isoformat()}); age "
                "alone does not establish legal currency"
            ),
        }
    review_due = _parse_date(review_due_raw)
    if review_due is None:
        return {
            "status": "unknown",
            "age_days": age_days,
            "reason": (
                f"currency_review_due {review_due_raw!r} is not a parseable "
                "YYYY-MM-DD date; no currency assessment is possible beyond "
                "the documented source dates"
            ),
        }
    if today_date > review_due:
        return {
            "status": "stale",
            "age_days": age_days,
            "reason": (
                f"today {today_date.isoformat()} is after the package's "
                f"currency_review_due {review_due.isoformat()}; the latest "
                f"documented source publication_date is "
                f"{latest.isoformat() if latest else 'not documented'} "
                f"(age {age_days} day(s)); re-verification against primary "
                "sources is due — this indicator makes no claim about "
                "legal currency"
            ),
        }
    return {
        "status": "current",
        "age_days": age_days,
        "reason": (
            f"today {today_date.isoformat()} is on or before the package's "
            f"currency_review_due {review_due.isoformat()}; the latest "
            f"documented source publication_date is "
            f"{latest.isoformat() if latest else 'not documented'} "
            f"(age {age_days} day(s))"
        ),
    }

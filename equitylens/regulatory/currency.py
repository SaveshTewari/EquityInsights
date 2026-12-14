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

``effective_status`` (v0.3) is a separate, narrower indicator derived only
from the ``effective_date`` fields documented on the package's own sources:

* ``"in_force"`` — *today* is on or after every parseable documented
  source ``effective_date``;
* ``"not_yet_effective"`` — *today* is before the latest parseable
  documented source ``effective_date``;
* ``"unknown"`` — *today*, the package, or every documented
  ``effective_date`` is missing/unparseable.  Sources with an empty or
  unparseable ``effective_date`` are excluded and named in the basis; they
  are never treated as effective on any assumed date (missing ≠ 0, and
  missing ≠ in force).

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


def effective_status(package: dict, today: str) -> dict:
    """Return effective-date status derived from *package*'s source dates.

    Returns ``{"status": ..., "effective_dates": [...], "basis": ...}`` where
    ``effective_dates`` is the sorted list of distinct parseable ISO
    ``effective_date`` values documented on the package's sources, and
    ``status`` is one of:

    * ``"not_yet_effective"`` — *today* is before the latest documented
      effective date (the package as documented is not yet fully in force);
    * ``"in_force"`` — *today* is on or after that latest date;
    * ``"unknown"`` — *today* is unparseable, *package* is not an object, or
      no source documents a parseable ``effective_date``.

    ``today`` is an ISO ``YYYY-MM-DD`` date string (``date``/``datetime``
    values are also accepted, as for :func:`regulatory_currency`).
    ``regulatory_currency`` is unchanged; this function answers a different,
    narrower question and asserts nothing beyond the dates the package
    itself documents.  A source ``effective_date_basis`` (e.g. a
    commencement proclamation reference) is quoted in the basis when present.
    """
    today_date = _parse_date(today)
    if today_date is None:
        return {
            "status": "unknown",
            "effective_dates": [],
            "basis": (
                "today is not a parseable YYYY-MM-DD date; no effective-date "
                "assessment is possible"
            ),
        }
    if not isinstance(package, dict):
        return {
            "status": "unknown",
            "effective_dates": [],
            "basis": "package is not an object; no documented source effective_dates",
        }

    dated: list[tuple[date, str, str]] = []  # (effective_date, source_id, basis_note)
    undated_ids: list[str] = []
    sources = package.get("sources")
    if isinstance(sources, list):
        for index, source in enumerate(sources):
            if not isinstance(source, dict):
                undated_ids.append(f"sources[{index}]")
                continue
            source_id = source.get("source_id")
            label = (
                source_id
                if isinstance(source_id, str) and source_id.strip()
                else f"sources[{index}]"
            )
            effective = _parse_date(source.get("effective_date"))
            if effective is None:
                undated_ids.append(label)
                continue
            note = source.get("effective_date_basis")
            dated.append(
                (effective, label, note.strip() if isinstance(note, str) else "")
            )

    if not dated:
        return {
            "status": "unknown",
            "effective_dates": [],
            "basis": (
                "no source documents a parseable effective_date; sources "
                f"without one: {undated_ids or 'none listed'}; an undocumented "
                "effective date is never assumed"
            ),
        }

    effective_dates = sorted({when.isoformat() for when, _label, _note in dated})
    latest_date, latest_label, latest_note = max(dated, key=lambda item: item[0])
    latest_labels = sorted(
        label for when, label, _note in dated if when == latest_date
    )
    basis_parts = [
        f"latest documented effective_date {latest_date.isoformat()} from "
        f"source(s) {latest_labels}"
    ]
    if latest_note:
        basis_parts.append(f"documented basis: {latest_note}")
    if undated_ids:
        basis_parts.append(
            f"sources with no parseable effective_date excluded: {undated_ids}"
        )
    basis = "; ".join(basis_parts)

    if today_date < latest_date:
        return {
            "status": "not_yet_effective",
            "effective_dates": effective_dates,
            "basis": (
                f"today {today_date.isoformat()} is before the {basis}"
            ),
        }
    return {
        "status": "in_force",
        "effective_dates": effective_dates,
        "basis": f"today {today_date.isoformat()} is on or after the {basis}",
    }

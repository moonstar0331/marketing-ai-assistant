"""Metric totals, derived ratios and overlap clusters. All arithmetic uses Decimal and happens here, never in a model."""
import json
from collections.abc import Iterable
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from .parse import METRICS

CENT = Decimal("0.01")
RATIOS = ("ctr", "cpc", "conversion_rate", "roas")
UNAVAILABLE = "계산 불가"


def number(value: Decimal | None):
    if value is None:
        return None
    return int(value) if value == value.to_integral_value() else float(value)


def totals(rows: Iterable[dict]) -> dict:
    """Sum each source metric first. A metric with any missing contributing value stays missing."""
    rows = list(rows)
    sums: dict[str, Decimal | None] = {}
    missing = {}
    for key in METRICS:
        values = [Decimal(row[key]) if row[key] is not None else None for row in rows]
        missing[key] = sum(value is None for value in values)
        sums[key] = None if not rows or missing[key] else sum(values, Decimal(0))
    return {"rows": len(rows), "sums": sums, "missing": missing}


def _ratio(numerator: Decimal | None, denominator: Decimal | None, scale: int) -> tuple[str | None, str | None]:
    if numerator is None or denominator is None:
        return None, "필요한 원천값이 누락되었습니다."
    if denominator == 0:
        return None, "분모가 0입니다."
    return str((numerator * scale / denominator).quantize(CENT, ROUND_HALF_UP)), None


def summarise(rows: Iterable[dict]) -> dict:
    result = totals(rows)
    s = result["sums"]
    ctr, ctr_why = _ratio(s["clicks"], s["impressions"], 100)
    cpc, cpc_why = _ratio(s["cost"], s["clicks"], 1)
    rate, rate_why = _ratio(s["conversions"], s["clicks"], 100)
    roas, roas_why = _ratio(s["revenue"], s["cost"], 100)
    return {
        "rows": result["rows"],
        "totals": {key: number(value) for key, value in s.items()},
        "missing": result["missing"],
        "ratios": {"ctr": ctr, "cpc": cpc, "conversion_rate": rate, "roas": roas},
        "reasons": {key: why for key, why in (("ctr", ctr_why), ("cpc", cpc_why), ("conversion_rate", rate_why), ("roas", roas_why)) if why},
    }


def series_key(row: dict) -> str:
    series = (row["creative"], row["channel"], row["currency"], row["conversion_definition"])
    if row["account"]:
        return json.dumps((*series, row["account"]), ensure_ascii=False)
    return "␟".join(series)


def clusters(rows: list[dict]) -> list[list[dict]]:
    """Group rows of one series whose date ranges intersect.

    Only groups that mix different units or ranges are overlaps. Rows with the same unit and range
    (for example two ad groups on one day, distinguished by a media row ID) are summed normally.
    """
    ordered = sorted(rows, key=lambda row: (row["period_start"], row["period_end"], row["id"]))
    groups: list[list[dict]] = []
    reach = ""
    for row in ordered:
        if groups and row["period_start"] <= reach:
            groups[-1].append(row)
            reach = max(reach, row["period_end"])
        else:
            groups.append([row])
            reach = row["period_end"]
    return [group for group in groups if len({(r["grain"], r["period_start"], r["period_end"]) for r in group}) > 1]


def cluster_key(series: str, group: list[dict]) -> str:
    return f"{series}\u241f{min(r['period_start'] for r in group)}\u241f{max(r['period_end'] for r in group)}"


def week_bounds(day: date) -> tuple[date, date]:
    start = day - timedelta(days=day.weekday())
    return start, start + timedelta(days=6)

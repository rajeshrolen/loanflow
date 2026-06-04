"""Shared list-filtering helpers: date ranges, CSV export, query-string utils."""
import csv
import io
from datetime import datetime, date, timedelta
from flask import request, Response

# Named presets surfaced in the date-range dropdown
DATE_PRESETS = [
    ("", "All time"),
    ("today", "Today"),
    ("7d", "Last 7 days"),
    ("30d", "Last 30 days"),
    ("mtd", "This month"),
    ("qtd", "This quarter"),
    ("ytd", "This year"),
    ("custom", "Custom range"),
]


def parse_date(s):
    if not s:
        return None
    try:
        return datetime.strptime(s, "%Y-%m-%d").date()
    except (ValueError, TypeError):
        return None


def resolve_range(preset, frm=None, to=None, today=None):
    """Return (start_date, end_date) for a preset or custom from/to.

    Both bounds are inclusive dates (or None for open-ended).
    """
    today = today or date.today()
    frm_d, to_d = parse_date(frm), parse_date(to)
    if preset == "today":
        return today, today
    if preset == "7d":
        return today - timedelta(days=6), today
    if preset == "30d":
        return today - timedelta(days=29), today
    if preset == "mtd":
        return today.replace(day=1), today
    if preset == "qtd":
        q_start_month = 3 * ((today.month - 1) // 3) + 1
        return today.replace(month=q_start_month, day=1), today
    if preset == "ytd":
        return today.replace(month=1, day=1), today
    if preset == "custom":
        return frm_d, to_d
    return None, None  # "All time"


def get_date_filter(default_preset=""):
    """Read date-filter params from the request. Returns a dict for templates
    plus resolved (start, end) datetimes covering full days."""
    preset = request.args.get("range", default_preset)
    frm = request.args.get("from", "")
    to = request.args.get("to", "")
    start_d, end_d = resolve_range(preset, frm, to)
    start_dt = datetime.combine(start_d, datetime.min.time()) if start_d else None
    end_dt = datetime.combine(end_d, datetime.max.time()) if end_d else None
    return {
        "preset": preset, "from": frm, "to": to,
        "start_date": start_d, "end_date": end_d,
        "start_dt": start_dt, "end_dt": end_dt,
        "presets": DATE_PRESETS,
    }


def apply_date(stmt, column, df):
    """Apply a resolved date filter dict to a SELECT on a datetime/date column."""
    if df.get("start_dt") is not None:
        stmt = stmt.where(column >= df["start_dt"])
    if df.get("end_dt") is not None:
        stmt = stmt.where(column <= df["end_dt"])
    return stmt


def csv_response(filename, header, rows):
    """Build a downloadable CSV Response from a header list and row iterables."""
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(header)
    for r in rows:
        w.writerow(r)
    return Response(
        buf.getvalue(), mimetype="text/csv",
        headers={"Content-Disposition": f"attachment;filename={filename}"})

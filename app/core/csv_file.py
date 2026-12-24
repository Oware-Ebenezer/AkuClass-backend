"""CSV exports (contract §10.16)."""

import csv
import io
import re
from collections.abc import Iterable, Sequence

from fastapi import Response

_PHONE = re.compile(r"\+\d+")
_FORMULA = ("=", "+", "-", "@", "\t", "\r", "\n")


def _cell(value: object) -> object:
    if isinstance(value, str) and value.startswith(_FORMULA) and not _PHONE.fullmatch(value):
        return f"'{value}"  # a spreadsheet would run it
    return value


def csv_response(headers: Sequence[str], rows: Iterable[Sequence[object]]) -> Response:
    text = io.StringIO()
    writer = csv.writer(text)
    writer.writerow(headers)
    writer.writerows([_cell(v) for v in row] for row in rows)
    # The byte order mark makes Excel read names such as "Nkɛtia" correctly.
    return Response(text.getvalue().encode("utf-8-sig"), media_type="text/csv")

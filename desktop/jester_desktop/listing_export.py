"""Explicit local XLSX export of checked Maps rows. Never call a model or fetch a URL."""
from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO
from pathlib import Path


@dataclass(frozen=True)
class Listings:
    # city, business, address, source host. No browser query, page body or session data.
    rows: tuple[tuple[str, str, str, str], ...]
    requested: int
    incomplete: bool = False

    @property
    def title(self):
        state = " · incomplete" if self.incomplete or len(self.rows) != self.requested else ""
        return f"{len(self.rows)} of {self.requested} listings{state}"

    def preview(self):
        return "\n\n".join(f"{city} · {name}\n{address}\n{host}" for city, name, address, host in self.rows)

    def write(self, path: Path):
        if not self.rows or not 1 <= len(self.rows) <= self.requested <= 100 or path.suffix.lower() != ".xlsx":
            raise ValueError("Check the selected format and results.")
        from openpyxl import Workbook, load_workbook
        from openpyxl.styles import Font
        from openpyxl.utils import get_column_letter

        book = Workbook()
        sheet = book.active
        sheet.title = "Listings"
        columns = ("City", "Business", "Address", "Maps source host")
        for i, width in enumerate((24, 42, 60, 28), 1):
            sheet.column_dimensions[get_column_letter(i)].width = width
        records = (columns, *self.rows)
        for i, row in enumerate(records, 1):
            for j, value in enumerate(row, 1):
                if not value or not value.isprintable():
                    raise ValueError("Unexpected field")
                cell = sheet.cell(i, j, value)
                cell.data_type = "s"  # even a name starting with '=' must be a literal string
                if i == 1:
                    cell.font = Font(bold=True)
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions
        info = book.create_sheet("Coverage")
        info.append([self.title])
        info.append(["Names and addresses matched nearby text on Maps. Check each business before relying on it."])
        info.append(["Source queries and private browser data are omitted. This is not independent verification."])
        data = BytesIO()
        book.save(data)
        book.close()
        data.seek(0)
        check = load_workbook(data, read_only=True, data_only=False)
        try:
            rows = tuple(check["Listings"].rows)
            if (tuple(tuple(c.value for c in row) for row in rows) != records
                    or any(c.data_type != "s" for row in rows for c in row)
                    or check["Coverage"]["A1"].value != self.title):
                raise ValueError("Readback did not match")
        finally:
            check.close()
        # Never replace an existing file or follow a final symlink.
        with path.open("xb") as out:
            out.write(data.getbuffer())

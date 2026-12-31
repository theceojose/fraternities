"""Read the list of a body from an .xlsx or .csv file.

The file comes from outside: its size is limited before it is opened, formulas
are never calculated and nothing in it is evaluated.
"""

import csv
import io
import math
import re
import unicodedata
import zipfile
from datetime import date, datetime

from odoo.exceptions import UserError

MAX_BYTES = 2 * 1024 * 1024
MAX_UNZIPPED = 30 * 1024 * 1024
MAX_ROWS = 1000
MAX_COLUMNS = 60
MAX_TEXT = 200
OLDEST_YEAR = 1850

# "+34 600..." and "-20" are data; "=1+1", "@SUM" or "+cmd|" are formulas.
FORMULA = re.compile(r"^(?:[=@|]|[+-](?![\d\s(]))")
DATE_FORMATS = ("%Y-%m-%d", "%Y-%m-%d %H:%M:%S", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y")


def plain(text):
    """Words of a text, without accents nor capitals."""
    text = unicodedata.normalize("NFKD", str(text or ""))
    return "".join(char for char in text if not unicodedata.combining(char)).casefold().split()


def plain_key(text):
    return " ".join(plain(str(text or "").replace("*", " ")))


def read_table(env, content, filename):
    """Return the rows as ``[(number of the row, [cells])]``, blank ones apart."""
    if not content:
        raise UserError(env._("The file is empty."))
    if len(content) > MAX_BYTES:
        raise UserError(env._("The file is too big: %s MB at the most.", MAX_BYTES // 1024 // 1024))
    name = (filename or "").lower()
    if name.endswith(".csv"):
        rows = _read_csv(env, content)
    elif name.endswith(".xlsx"):
        rows = _read_xlsx(env, content)
    else:
        raise UserError(env._("Use an Excel file (.xlsx) or a .csv file."))
    table = []
    for number, cells in enumerate(rows, start=1):
        cells = list(cells)
        while cells and cells[-1] in (None, ""):
            cells.pop()
        if not cells:
            continue
        if len(cells) > MAX_COLUMNS:
            raise UserError(env._("The file has too many columns: use the template."))
        table.append((number, cells))
        if len(table) > MAX_ROWS + 1:
            raise UserError(env._("The file has too many rows: %s at the most. Split it in two.", MAX_ROWS))
    if len(table) < 2:
        raise UserError(env._("The file has no members: the first row has the titles and the rest, one member each."))
    return table


def _read_csv(env, content):
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = content.decode("cp1252", errors="replace")  # Excel on Windows
    if "\0" in text:
        raise UserError(env._("The file is not a list that can be read: save it again as .xlsx."))
    header = text.split("\n", 1)[0]
    delimiter = max(";,\t", key=header.count)
    try:
        yield from csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
    except csv.Error as error:
        raise UserError(env._("The file is not a list that can be read: save it again as .xlsx.")) from error


def _read_xlsx(env, content):
    from openpyxl import load_workbook  # noqa: PLC0415 - slow to load, and only needed here

    unreadable = env._("The file is not a list that can be read: save it again as .xlsx.")
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            _check_archive(env, archive, unreadable)
        # data_only: the last value that Excel saved, never the formula.
        workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True, keep_links=False)
        sheet = workbook.worksheets[0]
        # The size that the file declares may be false or enormous.
        sheet.reset_dimensions()
        rows = []
        for row in sheet.iter_rows(max_row=MAX_ROWS * 3, max_col=MAX_COLUMNS + 1, values_only=True):
            rows.append(row)
        workbook.close()
    except UserError:
        raise
    except Exception as error:  # noqa: BLE001 - whatever a damaged file provokes
        raise UserError(unreadable) from error
    return rows


def _check_archive(env, archive, unreadable):
    """A small file may unzip into gigabytes, or define entities."""
    if sum(info.file_size for info in archive.infolist()) > MAX_UNZIPPED:
        raise UserError(env._("The file is too big: %s MB at the most.", MAX_BYTES // 1024 // 1024))
    for info in archive.infolist():
        if info.filename.endswith((".xml", ".rels")):
            with archive.open(info) as part:
                if b"<!DOCTYPE" in part.read(MAX_UNZIPPED):
                    raise UserError(unreadable)


# Cells ------------------------------------------------------------------


def to_text(env, value):
    """Text of a cell. A number keeps no decimals: 1001, and not 1001.0."""
    if value is None or isinstance(value, bool):
        return ""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if isinstance(value, datetime | date):
        return value.strftime("%d/%m/%Y")
    text = " ".join("".join(char if char.isprintable() else " " for char in str(value)).split())
    if text in ("-", "--", "—"):
        return ""
    if FORMULA.match(text):
        raise ValueError(env._("“%s” looks like a formula: write the text or the number.", text[:30]))
    if len(text) > MAX_TEXT:
        raise ValueError(env._("“%s…” is too long.", text[:30]))
    return text


def to_date(env, value, future=False):
    if isinstance(value, datetime):
        value = value.date()
    if not isinstance(value, date):
        text = to_text(env, value)
        if not text:
            return False
        for pattern in DATE_FORMATS:
            try:
                value = datetime.strptime(text, pattern).date()
                break
            except ValueError:
                continue
        else:
            raise ValueError(env._("“%s” is not a date: write it as 31/12/2020 or 2020-12-31.", text[:30]))
    if value.year < OLDEST_YEAR:
        raise ValueError(env._("The year %s is not possible.", value.year))
    if not future and value > date.today():
        raise ValueError(env._("%s is in the future.", value.strftime("%d/%m/%Y")))
    return value


def to_amount(env, value):
    """Amount that is owed: 1234.56, 1.234,56 or 25 €."""
    if isinstance(value, int | float) and not isinstance(value, bool):
        amount = float(value)
    else:
        text = to_text(env, value)
        if not text:
            return 0.0
        digits = re.sub(r"[\s€$£]", "", text)
        comma, point = digits.rfind(","), digits.rfind(".")
        if re.fullmatch(r"-?\d{1,3},\d{3}", digits):
            # One thousand or one unit: 1,234 was read as 1.23.
            raise ValueError(env._("“%s” is not an amount: write it as 25,50.", text[:30]))
        if comma > point:
            digits = digits.replace(".", "").replace(",", ".")
        elif comma >= 0 or re.fullmatch(r"-?\d{1,3}(\.\d{3})+", digits):
            digits = digits.replace("," if comma >= 0 else ".", "")
        if not re.fullmatch(r"-?\d+(\.\d+)?", digits):
            raise ValueError(env._("“%s” is not an amount: write it as 25,50.", text[:30]))
        amount = float(digits)
    if not math.isfinite(amount) or amount < 0 or amount > 1e9:
        raise ValueError(env._("The debt must be zero or more."))
    return round(amount, 2)

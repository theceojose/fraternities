from datetime import date, datetime
from hashlib import sha256

from odoo import models


class AccountStatementImportSheetParser(models.TransientModel):
    _inherit = "account.statement.import.sheet.parser"

    def _get_xlsx_row_values(self, mapping, xlsx, rows, label_line):
        """Write each cell in the format of the mapping.

        The original turns the number 25.5 into the text "25.5", which with a
        decimal comma is read as 255; and an empty cell into "None".
        """
        decimal = mapping._get_float_separators()[1]
        if not decimal:
            return super()._get_xlsx_row_values(mapping, xlsx, rows, label_line)

        def to_text(value):
            if value is None:
                return ""
            if isinstance(value, datetime | date):
                return value.strftime(mapping.timestamp_format)
            if isinstance(value, float):
                return f"{value:.6f}".rstrip("0").rstrip(".").replace(".", decimal)
            return str(value)

        columns = range(mapping.offset_column + 1, xlsx.max_column + 1)
        return [[to_text(xlsx.cell(row=row, column=column).value) for column in columns] for row in rows]

    def _convert_line_to_transactions(self, line):
        """A bank without identifiers: the same file twice must not double.

        The balance after the movement tells apart two equal ones of one day.
        """
        transactions = super()._convert_line_to_transactions(line)
        if line.get("balance") is not None:
            for transaction in transactions:
                if not transaction.get("unique_import_id"):
                    text = "|".join(
                        str(part) for part in (line["timestamp"].date(), line["amount"], line["balance"], line.get("description"))
                    )
                    transaction["unique_import_id"] = sha256(text.encode()).hexdigest()[:32]
        return transactions

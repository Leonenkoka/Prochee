"""Read one КПСР per-document workbook, or compare two exports without network access."""

import argparse
import json
from collections import Counter
from pathlib import Path
from zipfile import BadZipFile

from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

FIELDS = (
    "Проверка",
    "Позиция",
    "Описание ошибки",
    "Ожидаемое значение",
    "Полученное значение",
    "Значимость",
    "Обоснование",
)


def cells(row):
    if any(c.data_type in {"f", "e"} for c in row):
        raise ValueError("Формула или ошибка Excel в протоколе")
    values = [str(c.value).strip() if c.value is not None else "" for c in row]
    while values and not values[-1]:
        values.pop()
    return values


def read(path):
    book = load_workbook(path, read_only=True, data_only=False, keep_links=False)
    try:
        if len(book.sheetnames) != 1:
            raise ValueError("Нужен экспорт по одному документу")
        sheet = book.worksheets[0]
        sheet.reset_dimensions()
        rows = sheet.iter_rows()
        title = cells(next(rows, ()))
        header = cells(next(rows, ()))
        if len(title) != 1 or len(header) != len(FIELDS) or set(header) != set(FIELDS):
            raise ValueError("Не распознаны заголовок или столбцы КПСР")
        counts = Counter()
        for number, row in enumerate(rows, 3):
            values = cells(row)
            if not values:
                continue
            if len(values) > len(header):
                raise ValueError(f"Лишние данные в строке {number}")
            record = dict(zip(header, values))
            if not all(record.get(f) for f in ("Проверка", "Описание ошибки", "Значимость")):
                raise ValueError(f"Неполная строка {number}")
            counts[tuple(record.get(f, "") for f in FIELDS)] += 1
        return title[0], counts
    finally:
        book.close()


def describe(counts):
    levels = Counter()
    for row, n in counts.items():
        levels[row[FIELDS.index("Значимость")]] += n
    return {
        "всего": counts.total(),
        "по значимости": dict(levels),
        "записи": [dict(zip(FIELDS, row), повторов=n) for row, n in counts.items()],
    }


def analyze(before, after=None):
    title, first = read(before)
    result = {"документ": title, "первый": describe(first)}
    if after is not None:
        other, last = read(after)
        if title != other:
            raise ValueError("Заголовки документов различаются")
        result.update(
            {
                "повторный": describe(last),
                "исчезли": describe(first - last),
                "совпали": describe(first & last),
                "появились": describe(last - first),
            }
        )
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path, nargs="?")
    args = parser.parse_args()
    try:
        print(json.dumps(analyze(args.before, args.after), ensure_ascii=False, indent=2))
    except (OSError, ValueError, KeyError, InvalidFileException, BadZipFile) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()

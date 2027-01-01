"""Synthetic per-document exports only."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from openpyxl import Workbook
from protocol import FIELDS, analyze

ROW = ("Ссылка", 1, "Ресурс не привязан", "А", "Б", "Уведомление", "Тест")


class ProtocolTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def save(self, name, rows, title="Тест", headers=FIELDS):
        book = Workbook()
        sheet = book.active
        sheet.append([title])
        sheet.append(headers)
        for row in rows:
            sheet.append(row)
        path = self.root / (name + ".xlsx")
        book.save(path)
        book.close()
        return path

    def test_empty_repeat(self):
        report = analyze(self.save("first", [ROW]), self.save("last", []))
        self.assertEqual(report["исчезли"]["всего"], 1)
        self.assertEqual(report["повторный"]["всего"], 0)

    def test_duplicates_and_changes(self):
        changed = (*ROW[:4], "В", "Неизвестный уровень", "Тест")
        report = analyze(self.save("first", [ROW, ROW]), self.save("last", [ROW, changed]))
        self.assertEqual(report["первый"]["записи"][0]["повторов"], 2)
        for key in ("исчезли", "совпали", "появились"):
            self.assertEqual(report[key]["всего"], 1)

    def test_not_a_protocol(self):
        with self.assertRaises(ValueError):
            analyze(self.save("blank", [], headers=()))
        for row in [("Итого",), ("=1+1", *ROW[1:])]:
            with self.assertRaises(ValueError):
                analyze(self.save("partial", [row]))
        with self.assertRaises(ValueError):
            analyze(self.save("first", []), self.save("other", [], title="Другой"))


if __name__ == "__main__":
    unittest.main()

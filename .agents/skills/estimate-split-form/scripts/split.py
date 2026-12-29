"""Resolve public FGIS CS periods and import a complete standard XLSX without editing it."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import re
import subprocess
from zipfile import ZipFile

ROOT = "https://fgiscs.minstroyrf.ru/api/EstimatedPrice/"


def catalog(path):
    data = subprocess.check_output(["curl", "-fsS", "--max-time", "35", ROOT + path])
    return json.loads(data)


def key(s):
    return " ".join(str(s).casefold().replace("ё", "е").split())


def select(items, name):
    matches = [x for x in items if name and key(x["name"]) == key(name)]
    if not name and len(items) == 1:
        matches = items
    if len(matches) != 1:
        raise SystemExit("Уточните выбор из " + ", ".join(x["name"] for x in items))
    return matches[0]


def resolve(region, zone, period):
    subject = select(catalog("CountrySubjects"), region)
    z = select(catalog(f"PriceZones?subjectId={int(subject['id'])}"), zone)
    periods = {}
    for item in catalog(f"Periods?priceZoneId={int(z['id'])}"):
        m = re.fullmatch(r"([1-4]) квартал (\d{4})(?: г\.?)?", key(item["name"]))
        if not m:
            raise SystemExit("Проверьте формат периода на портале")
        periods[m[2] + "-Q" + m[1]] = item
    if not periods or (period and period not in periods):
        raise SystemExit("Доступные периоды: " + ", ".join(sorted(periods)))
    p = period or max(periods)
    print(subject["name"], z["name"], p, "priceZoneId", z["id"], "periodId", periods[p]["id"])
    return subject["name"], z["name"], p


def safe(name):
    value = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .")
    if not value:
        raise SystemExit("Пустое имя")
    return value


def store(data, folder, region, zone, period):
    from openpyxl import load_workbook
    with ZipFile(io.BytesIO(data)) as archive:
        if archive.testzip() or any(x.endswith("vbaProject.bin") for x in archive.namelist()):
            raise SystemExit("Непригодный архив")
    book = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    try:
        sheet = book["Сплит-форма"]
        rows = list(sheet.iter_rows(max_row=5, max_col=7, values_only=True))
        title = key(rows[0][0])
        if (not title.startswith("сплит-форма") or
                not re.search(rf"\bна {period[-1]} квартал {period[:4]}\b", title) or
                key(rows[3][6]) != key(region) or key(rows[4][6]) != key(zone)
                or not rows[1][6] or (sheet.max_row or 0) < 20):
            raise SystemExit("Сверьте A1, G2, G4, G5 и структуру формы. Импорт остановлен.")
        print(rows[1][6])
    finally:
        book.close()
    digest = hashlib.sha256(data).hexdigest()
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{period}_{digest[:16]}.xlsx"
    for old in folder.glob(period + "_*.xlsx"):
        if old == path:
            continue
        with ZipFile(old) as a, ZipFile(io.BytesIO(data)) as b:
            if (sorted(a.namelist()) == sorted(b.namelist()) and
                    all(a.read(k) == b.read(k) for k in a.namelist())):
                print("Содержимое XLSX уже сохранено", old)
                print("SHA256", hashlib.sha256(old.read_bytes()).hexdigest())
                return
    try:
        with path.open("xb") as f:
            f.write(data)
        print("Добавлено", path)
    except FileExistsError:
        if path.read_bytes() != data:
            raise SystemExit("Конфликт файлов, проверьте содержимое")
        print("Уже есть", path)
    print("SHA256", digest)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("region")
    parser.add_argument("--zone")
    parser.add_argument("--period", help="YYYY-Q1 ... YYYY-Q4")
    parser.add_argument("--root", type=Path, default=Path("FSNB"))
    parser.add_argument("--file", type=Path)
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    root = args.root.resolve()
    if not root.is_dir() or root.name.lower() != "fsnb":
        parser.error("Укажите существующий каталог FSNB")
    if args.period and not re.fullmatch(r"\d{4}-Q[1-4]", args.period):
        parser.error("Нужен формат YYYY-QN")
    if args.offline:
        if not args.zone or not args.period:
            parser.error("Офлайн нужны --zone и --period")
        region, zone, period = args.region, args.zone, args.period
        print("Актуальность публикации не проверена")
    else:
        region, zone, period = resolve(args.region, args.zone, args.period)
    folder = (root / "Сплит-формы" / safe(region) / safe(zone) / period[:4]).resolve()
    if root not in folder.parents:
        parser.error("Путь выходит за пределы FSNB")
    for path in folder.glob(period + "_*.xlsx"):
        print("На диске", path)
    if args.file:
        store(args.file.read_bytes(), folder, region, zone, period)


if __name__ == "__main__":
    main()

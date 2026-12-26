"""Read-only check of Grand-Smeta LS to VOR links. Python 3.9+."""
import argparse
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict, Counter
from pathlib import Path
from urllib.parse import urlsplit, parse_qs, unquote
from zipfile import ZipFile, BadZipFile

LS = "{2B0470FD-477C-4359-9F34-EEBE36B7D340}"
VOR = "{2B0470FD-477C-4359-9F34-EEBE36B7D350}"


def documents(path):
    if path.is_dir():
        for file in path.rglob("*"):
            if file.is_file() and file.suffix.lower() == ".xml":
                yield file.name, ET.parse(file).getroot()
    else:
        with ZipFile(path) as archive:
            for info in archive.infolist():
                if info.filename.lower().endswith(".xml"):
                    with archive.open(info) as file:
                        yield Path(info.filename).name, ET.parse(file).getroot()


def audit(docs):
    targets = defaultdict(list)
    links = []
    counts = Counter()
    for name, root in docs:
        kind = root.get("DocumentType", "").upper()
        if root.tag != "Document" or kind not in (LS, VOR):
            counts["other"] += 1
            continue
        if kind == VOR:
            counts["vor"] += 1
            index = defaultdict(list)
            for pos in root.iter("Position"):
                index[pos.get("Identifier")].append(pos.get("Number"))
            targets[Path(name).stem.casefold()].append(index)
        else:
            counts["ls"] += 1
            for pos in root.iter("Position"):
                for item in pos.findall("./Quantity/CalcRows/Item"):
                    if "LinkedPosNumber" in item.attrib or "ExternalLink" in item.attrib:
                        links.append((name, pos.get("Number"), item.attrib))
    issues = []
    for name, number, item in links:
        url = urlsplit(item.get("ExternalLink", ""))
        stem = Path(unquote(url.path).replace(chr(92), "/")).stem.casefold()
        ids = parse_qs(url.query).get("ID", [])
        expected = item.get("LinkedPosNumber")
        matches = targets.get(stem, [])
        if len(ids) != 1 or not expected or not stem:
            reason = "неполная ссылка"
        elif not matches:
            reason = "ВОР отсутствует в комплекте"
        elif len(matches) > 1:
            reason = "неоднозначное имя ВОР"
        else:
            actual = matches[0].get(ids[0], [])
            if actual == [expected]:
                counts["ok"] += 1
                continue
            reason = f"номера по ID {ids[0]} = {actual}, ожидался [{expected}]"
        issues.append(f"{name} №{number} → {stem} №{expected}: {reason}")
    counts["links"] = len(links)
    counts["issues"] = len(issues)
    return dict(counts), issues


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    try:
        stats, problems = audit(documents(parser.parse_args().input))
    except (OSError, ET.ParseError, BadZipFile, ValueError, RuntimeError) as error:
        parser.error(str(error))
    for problem in problems:
        print(problem)
    print(stats)
    sys.exit(2 if not stats["links"] else int(bool(problems)))

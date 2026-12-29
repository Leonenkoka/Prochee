"""Read-only comparison of GrandSmeta Document XML. Python 3.9+."""
import argparse
from collections import Counter, defaultdict
from decimal import Decimal
import json
from pathlib import Path
from urllib.parse import unquote
import xml.etree.ElementTree as ET


def number(value):
    return Decimal(value.replace(',', '.')) if value else None


def load(folder):
    result = {}
    for path in sorted(folder.glob('*.xml')):
        root = ET.parse(path).getroot()
        props = root.find('Properties')
        doc = props.get('LocNum') if props is not None else None
        if not doc or doc in result or root.find('Chapters') is None:
            raise ValueError(f'Нет разделов или нет уникального LocNum: {path.name}')
        rows, chapters = {}, []
        for n, h in enumerate(root.find('Chapters'), 1):
            chapters.append(dict(h.attrib, order=n))
            for x in h.findall('Position'):
                sid = x.get('SysID')
                if not sid or sid in rows:
                    raise ValueError(f'{doc}: нет уникального SysID {sid}')
                q = x.find('Quantity')
                rows[sid] = dict(chapter=n, number=x.get('Number'), code=x.get('Code'),
                                 name=x.get('Caption'), unit=x.get('Units'),
                                 fx=q.get('Fx'), result=q.get('Result'), k=q.get('KUnit', '1'),
                                 inactive='Inactive' in x.get('Options', '').split())
        result[doc] = dict(chapters=chapters, rows=rows)
    if not result:
        raise ValueError(f'Нет XML в {folder}')
    return result


def compare(before, after, contract):
    sc = ET.parse(contract).getroot()
    docs = {str(n): x.get('DocNum') for n, x in enumerate(sc.find('DocList'), 1)}
    if None in docs.values() or len(set(docs.values())) != len(docs):
        raise ValueError('Неоднозначный DocList')
    counts, hits, targets = Counter(), Counter(), defaultdict(list)
    changes, issues, links, direct = [], [], [], []
    for label, data in [('before', before), ('after', after)]:
        counts[label] = len(data)
        counts[label+'_chapters'] = sum(len(d['chapters']) for d in data.values())
        counts[label+'_rows'] = sum(len(d['rows']) for d in data.values())
    for doc in sorted(set(before) | set(after)):
        if doc not in before or doc not in after:
            field = 'new_doc' if doc in after else 'missing_doc'
            counts[field] += 1
            changes.append([doc, field])
            continue
        a, b = before[doc]['rows'], after[doc]['rows']
        for sid in sorted(set(a) | set(b)):
            if sid not in a or sid not in b:
                kind = 'added' if sid in b else 'removed'
                if (b if sid in b else a)[sid]['inactive']:
                    kind += '_inactive'
                fields = [kind]
            else:
                fields = [f for f in a[sid] if f != 'chapter' and a[sid][f] != b[sid][f]]
            if fields:
                counts.update(fields)
                changes.append([doc, sid, fields, a.get(sid), b.get(sid)])
    for doc in sorted(set(docs.values()) ^ set(after)):
        issues.append(['DocList', doc])
    for h in sc.find('Chapters'):
        counts['sc_chapters'] += 1
        for pos in h.findall('Position'):
            n = pos.get('Number')
            items = pos.findall('Items/Item')
            if not items:
                kind = 'unlinked_named' if pos.get('Caption') else 'unlinked_blank'
                counts[kind] += 1
                direct.append([n, h.get('Caption'), pos.get('Caption')])
                continue
            counts['linked'] += 1
            origins, ids, costs = set(), [], set()
            for item in items:
                doc = docs.get(item.get('DocIndex'))
                sid = item.get('SysID')
                row = after.get(doc, {}).get('rows', {}).get(sid)
                if row is None:
                    issues.append(['unknown', n, doc, sid])
                    continue
                hits[doc, sid] += 1
                ids.append(sid)
                origins.add((doc, row['chapter']))
                costs.update(set(item.attrib) & {'C', 'M', 'E'})
                for f, g in [('code','Code'), ('name','Caption'), ('unit','Units'), ('number','PosNum')]:
                    if row[f] != item.get(g):
                        issues.append([g, n, doc, sid, row[f], item.get(g)])
                if row['inactive'] != (item.get('PosState') == 'Inactive'):
                    issues.append(['state', n, doc, sid])
                if number(row['result']) != number(item.get('Quantity')):
                    issues.append(['quantity', n, doc, sid, row['result'], item.get('Quantity')])
            if len(origins) != 1:
                issues.append(['origins', n, sorted(origins)])
                continue
            doc, order = next(iter(origins))
            ch = after[doc]['chapters'][order-1]
            qty = pos.find('Quantity').get('Result')
            targets[doc, order].append(n)
            for key in ('Caption', 'Units'):
                if ch.get(key) != pos.get(key):
                    issues.append(['chapter_'+key, n, doc, ch.get(key), pos.get(key)])
            if not qty or number(ch.get('UnitsQty')) != number(qty):
                issues.append(['UnitsQty', n, doc, ch.get('UnitsQty'), qty])
            links.append(dict(doc=doc, chapter=order, title=h.get('Caption'), number=n,
                              caption=pos.get('Caption'), unit=pos.get('Units'), qty=qty,
                              ids=ids, costs=sorted(costs)))
    for doc, data in after.items():
        for sid in data['rows']:
            counts['hits_'+str(hits[doc, sid])] += 1
            if hits[doc, sid] != 1:
                issues.append(['coverage', doc, sid, hits[doc, sid]])
        for ch in data['chapters']:
            key = doc, ch['order']
            counts['targets_'+str(len(targets[key]))] += 1
            if not targets[key]:
                issues.append(['no_target', *key, ch.get('Caption')])
    return dict(counts=counts, checks=Counter(x[0] for x in issues), issues=issues,
                changes=changes, links=links, unlinked=direct, before=before, after=after)


def physical_links(contract, folder):
    """Verify local GrandSmeta XML targets without opening other paths."""
    folder = folder.resolve(strict=True)
    results = []
    for item in ET.parse(contract).getroot().find('DocList'):
        doc, link = item.get('DocNum'), item.get('Link', '')
        prefix = 'grand://File/'
        if not link.startswith(prefix):
            results.append(['unsupported_link', doc])
            continue
        path = Path(unquote(link[len(prefix):]))
        if (not path.is_absolute() or path.suffix.lower() != '.xml'
                or path.resolve().parent != folder or not path.is_file()):
            results.append(['wrong_file', doc, str(path)])
            continue
        props = ET.parse(path).getroot().find('Properties')
        if props is None or props.get('LocNum') != doc:
            results.append(['wrong_doc', doc, path.name])
    return results


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('before', type=Path)
    parser.add_argument('after', type=Path)
    parser.add_argument('contract', type=Path)
    parser.add_argument('--json', type=Path)
    parser.add_argument('--verify-links', action='store_true')
    parser.add_argument('--direct-doc', action='append', default=[])
    args = parser.parse_args()
    before, after = load(args.before), load(args.after)
    linked = {x.get('DocNum') for x in ET.parse(args.contract).getroot().find('DocList')}
    for doc in args.direct_doc:
        if doc in linked or doc not in after:
            parser.error(f'Нельзя исключить связанную либо отсутствующую ЛС {doc}')
        before.pop(doc, None)
        after.pop(doc)
    report = compare(before, after, args.contract)
    report['direct_docs'] = args.direct_doc
    if args.verify_links:
        issues = physical_links(args.contract, args.after)
        report['issues'].extend(issues)
        report['checks'].update(x[0] for x in issues)
        report['counts']['checked_paths'] = len(linked)
    if args.json:
        with args.json.open('x', encoding='utf-8') as stream:
            json.dump(report, stream, ensure_ascii=False, indent=1)
    print(report['counts'], report['checks'])


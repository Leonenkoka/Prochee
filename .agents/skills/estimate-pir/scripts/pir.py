"""Проверка и выпуск черновиков XML ПИР на основе согласованных локальных шаблонов."""
import argparse
import collections
import datetime
import json
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET
from formula import D, num, fmt, rnd, expand, calculate, variables, NAME

KIND = '{39200715-3435-47E0-8C27-68A028AD6D25}'
STEPS = {'RoundNone': D('0.01'), 'Round1': D(1), 'Round10': D(10)}
PHASES = ('ProjectDoc', 'WorkDoc')


def require(ok, message):
    if not ok:
        raise ValueError(message)


def positions(root):
    return root.findall('Chapters/Chapter/Position')


def parts(root):
    require(root.get('DocumentType') == KIND, 'Ожидался XML сметы ПИР')
    rows = positions(root)
    require(rows and len(rows) == len(list(root.iter('Position'))), 'Пустая/вложенная структура')
    require(len({x.get('SysID') for x in rows}) == len(rows), 'Повтор SysID')
    require(len({x.get('Number') for x in rows}) == len(rows), 'Повтор номера')
    require(not any(x.get('Inactive') == 'Yes' for x in rows), 'Есть неактивные позиции')
    require(not len(root.find('AddZatrats')) and not root.find('AddZatrats').attrib,
            'Дополнительные начисления в итогах требуют отдельной проверки')
    phase = root.get('ProjectPhase')
    require(phase in PHASES and root.get('RoundMode') in STEPS, 'Неизвестны стадия или округление')
    scale = D(1) if root.get('Thousands') == 'No' else D(1000)
    require(root.get('Thousands') in (None, 'Yes', 'No'), 'Неизвестный масштаб')
    factors, indexes = {}, []
    for k in root.findall('Factors/Factor'):
        flags = k.get('Options', '').split()
        require({'AllChapters', 'AllVidRabs'} <= set(flags) and k.get('Inactive') != 'Yes',
                'Частные начисления требуют проверки')
        if 'UseInPos' in flags:
            require(k.get('Identifier') not in factors, 'Повтор сквозного коэффициента')
            factors[k.get('Identifier')] = k
        elif 'индекс' in k.get('Caption', '').lower():
            indexes.append(k)
        else:
            raise ValueError('Неизвестное начисление ' + k.get('Caption', ''))
    for idx in root.findall('Indexes/Indexes/Index'):
        if idx.attrib:
            require(root.find('Indexes').get('IndexesMode') == 'InItog'
                    and idx.get('Code') and all(x.get('IndexCode') == idx.get('Code') for x in rows),
                    'Проверить привязку индексов')
            indexes.append(idx)
    require(len(indexes) == 1 and num(indexes[0].get(phase)) > 0, 'Нужен один подтверждённый итоговый индекс')
    return phase, scale, STEPS[root.get('RoundMode')], factors, indexes[0]


def selected(x, q, scale):
    """Цена по коду активного интервала, при интерполяции код соответствует нижнему узлу."""
    f = x.get('Formula', '')
    items = x.findall('Items/Item')
    src = x
    values = {'x': q}
    if items:
        found = [i for i, t in enumerate(items) if t.get('Code') == x.get('Code')]
        require(len(found) == 1, 'Нет однозначной строки Items')
        i = found[0]
        src = items[i]
        lo, hi = num(src.get('MinQuantity')), num(src.get('MaxQuantity'))
        if 'A1' in f and 'X2' in f:
            require(i+1 < len(items), 'Нет верхнего узла')
            nxt = items[i+1]
            end = num(nxt.get('MaxQuantity'))
            require(hi <= q <= end and end > hi, 'Нужна новая пара узлов')
            values.update(x1=hi, x2=end, a1=num(src.get('PriceA'))/scale, a2=num(nxt.get('PriceA'))/scale)
        elif '0.4*X1+0.6*X' in f:
            require(i == 0 and 0 < q < lo, 'Проверить разрешение и предел экстраполяции')
            values['x1'] = lo
        else:
            require(lo <= q <= hi and (i == 0 or q != lo), 'Подобрать другой интервал или проверить границу')
    for key in ('A', 'B'):
        if src.get('Price'+key) is not None:
            values[key.lower()] = num(src.get('Price'+key))/scale
    return {k: fmt(v) for k,v in values.items()}


def recalc(root, update=False):
    phase, scale, step, common, index = parts(root)
    result, checks = [], []
    sums = collections.defaultdict(lambda: D(0))
    previous = {}
    total = D(0)
    for x in positions(root):
        n = x.get('Number')
        try:
            qty = x.find('Quantity')
            if update and '{' in qty.attrib['Fx']:
                linked = re.sub(r'\{(\d+)\}', lambda m: fmt(previous[m[1]]), qty.attrib['Fx'])
                qty.set('Fx', fmt(calculate(linked)))
            q = calculate(qty.attrib['Fx'].lstrip('='))
            require(q > 0, 'Требуется положительный объём')
            if update:
                qty.set('Result', fmt(q))
            require(q == num(qty.get('Result')), 'Fx и Result расходятся')
            rel = x.find('RelativeFactors')
            f = x.get('Formula')
            if f:
                vals = selected(x, q, scale)
                ks = dict(common)
                for k in x.findall('Factors/Factor'):
                    require(k.get('Identifier') not in ks and k.get('Inactive') != 'Yes',
                            'Конфликт коэффициентов')
                    ks[k.get('Identifier')] = k
                tokens = set(NAME.findall(f))
                for key, k in ks.items():
                    require(key in tokens or calculate(k.attrib[phase]) == 1, f'{key} отсутствует в формуле')
                    vals[key.lower()] = k.attrib[phase]
                if rel is not None:
                    pct = sum((num(w.get(phase,'0')) for w in rel if w.get('Inactive') != 'Yes'), D(0))
                    require(0 < pct <= 100 and pct == num(rel.get(phase)), 'Проверить доли разделов')
                    require(pct == 100 or 'Котн' in tokens, 'Пропущен Котн')
                    vals['котн'] = fmt(pct/100)
                expr = expand(f, vals)
                if x.get('ManualFx'):
                    checks.append(f'{n}. Есть ManualFx наряду с Formula. Проверен вариант Formula')
            else:
                require(x.get('ManualFx') and not common and not x.findall('Factors/Factor'),
                        'Нет поддерживаемой формулы')
                expr = expand(x.get('ManualFx'), variables(root))
            cost = rnd(calculate(expr, root)*scale, step)
            if update:
                x.set('Total', fmt(cost))
                x.set('ExpandedFormula', expr)
            require(cost == num(x.get('Total')), f'Расчёт {cost} ≠ Total {x.get("Total")}')
            require(rnd(calculate(x.attrib['ExpandedFormula'],root)*scale,step) == cost,
                    'Раскрытая формула не согласована')
            if rel is not None:
                for w in rel:
                    v = rnd(cost*num(w.get(phase,'0'))/pct, D('.0001'))
                    if update:
                        w.attrib.pop('RelativePrice', None)
                        if v:
                            w.set('RelativePrice', fmt(v))
                    if w.get('Inactive') != 'Yes':
                        sums[w.get('Caption')] += v
                        require(abs(num(w.get('RelativePrice','0'))-v) <= D('.0001'),
                                'Проверить RelativePrice')
            result.append(dict(number=n, code=x.get('Code'), name=x.get('Caption'),
                               quantity=fmt(q), fx=qty.get('Fx'), unit=x.get('Units'),
                               formula=f or x.get('ManualFx'), rub=fmt(cost)))
            total += cost
            previous[n] = cost
        except Exception as exc:
            raise ValueError(f'Поз. {n} {x.get("Code")}. {exc}') from exc
    if sums:
        summary = root.find('RelativeFactorsSummary')
        require(summary is not None, 'Отсутствует распределение')
        if update:
            del summary[:]
            for key, val in sums.items():
                item = ET.SubElement(summary, 'Item', Caption=key)
                if val:
                    item.set('Value', fmt(val))
        require({w.get('Caption') for w in summary} == set(sums), 'Состав итогового распределения')
        for w in summary:
            require(abs(num(w.get('Value','0')) - sums[w.get('Caption')]) <= D('.0001')*len(result),
                    'Проверить сумму по разделу '+w.get('Caption'))
    loc = root.find('Properties').get('LocNum','')
    date = root.find('DocDates').get('CurrPriceDate','')
    sign = root.find("GsDocSignatures/Item[@ID='102']")
    period = sign.get('Value','') if sign is not None else ''
    if re.fullmatch(r'\d\d\.\d\d\.\d{4}',date):
        qr = (int(date[3:5])-1)//3+1
        if period and not (period.startswith(str(qr)) and date[-4:] in period):
            checks.append('Проверить CurrPriceDate и период в подписи')
    return dict(number=loc, phase=phase, date=date, period=period, scale=fmt(scale),
                round_rub=fmt(step), base_rub=fmt(total), index=index.get(phase),
                current_rub=fmt(rnd(total*num(index.get(phase)),step)), warnings=checks, rows=result)


def save_new(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('xb') as f:
        f.write(data)


def build(template, spec, destination):
    """Сборка по одной проверенной структуре. Не меняет исходник."""
    root = ET.parse(template).getroot()
    recalc(root)
    _, scale, step, common, idx = parts(root)
    require(spec.get('checked') is True and all(str(spec.get(k) or '').strip() for k in
            ('source','object','number','title','date','phase','index','index_ref','chapters','rows')),
            'Заполнить паспорт и подтвердить проверку шаблона')
    require(Path(destination).suffix.lower() == '.xml', 'Выход только XML')
    phase = spec['phase']
    require(phase in PHASES and (common or phase == root.get('ProjectPhase')), 'Неизвестная стадия')
    date = datetime.datetime.strptime(spec['date'], '%d.%m.%Y')
    period = f'{(date.month-1)//3+1} квартал {date.year} г.'
    root.set('ProjectPhase', phase)
    props = root.find('Properties')
    props.attrib.clear()
    props.attrib.update(Object=spec['object'], LocNum=spec['number'], Description=spec['title'])
    for node in list(root):
        if node.tag in ('Attachments', 'Signatures', 'DigitalSignatures'):
            root.remove(node)
    dates = root.find('DocDates')
    for key in list(dates.attrib):
        if key not in ('BasePriceDate','Options'):
            del dates.attrib[key]
    dates.set('CurrPriceDate', spec['date'])
    for item in root.findall('GsDocSignatures/Item'):
        item.attrib.pop('Value', None)
        if item.get('ID') == '102':
            item.set('Value', period)
    s = spec['index']
    require(num(s) > 0, 'Недопустимый индекс')
    for p in PHASES:
        idx.set(p, fmt(s))
    idx.set('Caption', 'Индекс изменения сметной стоимости ПИР, '+period)
    if idx.tag == 'Factor':
        idx.set('Code', spec['index_ref'])
    else:
        idx.set('Caption', idx.get('Caption')+' ('+spec['index_ref']+')')
    if common:
        shares = spec['shares']
        require(len(common) == 1 and len(shares) == 2 and
                sum(map(num,shares)) == 1 and min(map(num,shares)) > 0,
                'Нужны согласованные доли П и РД')
        stage = next(iter(common.values()))
        require('стадийн' in stage.get('Caption','').lower(), 'Неизвестный сквозной коэффициент')
        for p, share in zip(PHASES, shares):
            stage.set(p, fmt(share))

    data = spec['rows']
    original = {x.get('Number'): x for x in positions(root)}
    require(set(data) == set(original), 'Для каждого номера нужна строка или явный null для исключения')
    headings = root.findall('Chapters/Chapter')
    require(len(headings) == len(spec['chapters']), 'Укажите названия всех разделов по порядку')
    for chapter, name in zip(headings, spec['chapters']):
        chapter.set('Caption', name)
        for x in list(chapter):
            if x.tag == 'Header':
                continue
            require(x.tag == 'Position', 'Неизвестная структура раздела')
            if data[x.get('Number')] is None:
                chapter.remove(x)
        if chapter.find('Position') is None:
            root.find('Chapters').remove(chapter)
    vars_ = {v.get('Identifier'): v for v in root.findall('Variables/Variable') if v.get('Identifier')}
    manual = [x for x in positions(root) if not x.get('Formula')]
    if manual:
        require('СПпз' in vars_ and spec.get('field_rows') and 'РдМПР' in spec.get('variables', {}),
                'Задайте поля для СПпз, дальность и условия выезда')
        for k in ('АТ','СЗ','Расчет_ПДЗвнеш'):
            if k in vars_:
                require(k in spec['variables'], 'Подтвердите переключатель '+k)
    for k, v in spec.get('variables', {}).items():
        require(k in vars_ and k != 'СПпз' and
                re.fullmatch(r'да|нет|\d+(?:[,.]\d+)?', str(v).lower()), 'Проверить переменную '+k)
        vars_[k].set('Value',str(v).lower().replace('.',','))
    for x in positions(root):
        n = x.get('Number')
        row = data[n]
        require(row.get('source') and row.get('code') == x.get('Code'), 'Проверить основание и код №'+n)
        if x.get('Formula'):
            x.attrib.pop('ManualFx', None)
            if ('A1' in x.get('Formula') or '%' in x.get('Caption','') and
                    any(z in x.get('Caption','').lower() for z in ('камер','лаборат'))):
                require('{' in str(row['fx']) or row.get('basis_ref'),
                        'Нужна зависимая база или отдельное обоснование суммы №'+n)
        if '0.4*X1' in x.get('Formula',''):
            require(row.get('extrapolation_ref'), 'Требуется основание экстраполяции №'+n)
        x.attrib.pop('ColorIndex',None)
        x.attrib.pop('UserComment2',None)
        if row.get('detail'):
            x.set('UserComment2', row['detail'])
        factors = {k.get('Identifier'): k for k in x.findall('Factors/Factor')}
        require(set(row.get('factors',{})) == set(factors), 'Указать все местные коэффициенты №'+n)
        for key, factor in factors.items():
            value = str(row['factors'][key])
            require(calculate(value) > 0 and calculate(value) == calculate(factor.attrib[phase]),
                    'Подберите соответствующий коэффициент с обоснованием в шаблоне №'+n)
        x.find('Quantity').set('Fx', str(row['fx']))
    if manual:
        costs = []
        require(len(set(spec['field_rows'])) == len(spec['field_rows']), 'Повтор в базе полевых работ')
        for n in spec['field_rows']:
            x = original[n]
            require(data[n] and x.get('Formula') and x.find('RelativeFactors') is None and not common,
                    'Проверить состав полевых работ')
            q = calculate(x.find('Quantity').get('Fx'))
            vals = selected(x, q, scale)
            vals.update({k.get('Identifier').lower(): k.get(phase) for k in x.findall('Factors/Factor')})
            costs.append(rnd(calculate(expand(x.get('Formula'), vals),root)*scale,step))
        vars_['СПпз'].set('Value',fmt(sum(costs)))
    recalc(root, True)
    for i,x in enumerate(positions(root),1):
        x.set('Number', str(i))
    ET.indent(root, space='  ')
    body = ET.tostring(root, encoding='windows-1251', xml_declaration=True)
    check = recalc(ET.fromstring(body))
    save_new(destination, body)
    return check


def audit(folder):
    folder = Path(folder)
    files = [folder] if folder.is_file() else sorted(folder.glob('*.xml'))
    result = []
    locs = collections.defaultdict(list)
    for file in files:
        try:
            root = ET.parse(file).getroot()
            if root.get('DocumentType') != KIND and not folder.is_file():
                continue
            data = recalc(root)
            loc = re.sub('^ЛС[- ]*','',data['number'].strip(),flags=re.I)
            name = re.search(r'\d{2}-\d{2}-\d{2}', file.stem)
            if name and loc != name[0]:
                data['warnings'].append('Номер в имени не совпадает с LocNum')
            locs[loc].append(data)
            data['file'] = file.name
            result.append(data)
        except Exception as e:
            result.append(dict(file=file.name, error=str(e)))
    for loc, docs in locs.items():
        if not loc or len(docs) > 1:
            for d in docs:
                d['warnings'].append('Пустой или повторный LocNum '+loc)
    require(result,'Нет смет ПИР, проверьте каталог')
    return result


def rollup(s):
    """Сверка трёх групп в рублях. База и вычеты определяются входными документами."""
    keys = ('ИИ','П','РД')
    groups = {k: num(s['rub'][k]) for k in keys}
    require(min(groups.values()) >= 0 and s.get('source'), 'Нужны основание и суммы в рублях')
    target = s.get('target_rub')
    uses = s.get('apply_to', [])
    require(set(uses) <= set(keys) and len(uses) == len(set(uses)), 'Проверить группы')
    require(bool(uses) == (target is not None), 'Цель и группы задаются вместе')
    require(uses or not s.get('excluded_rub'), 'Уточнить состав лимита')
    k = D(1)
    if uses:
        fixed = [num(v) for v in s['excluded_rub'].values()]
        require(all(v >= 0 for v in fixed), 'Отрицательный вычет')
        k = (num(target)-sum(fixed))/sum(groups[g] for g in uses)
        require(0 < k <= 1, 'Нельзя применять понижение. Проверьте контракт')
    step = num(s['step_rub'])
    require(step > 0, 'Неверный шаг')
    raw = {g: groups[g]*(k if g in uses else 1) for g in keys}
    rows = {g: rnd(v,step) for g,v in raw.items()}
    return dict(factor=fmt(k), before_rounding={g:fmt(v) for g,v in raw.items()},
                ssr_rub={g:fmt(v) for g,v in rows.items()}, total_rub=fmt(sum(rows.values())),
                rounding_delta=fmt(sum(rows.values())-sum(raw.values())))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command',required=True)
    a = sub.add_parser('audit')
    a.add_argument('path')
    a.add_argument('--json',help='Новый подробный отчёт')
    b = sub.add_parser('build')
    b.add_argument('template')
    b.add_argument('config')
    b.add_argument('destination')
    sub.add_parser('rollup').add_argument('config')
    args = parser.parse_args()
    if args.command == 'audit':
        reports = audit(args.path)
        if args.json:
            require(Path(args.json).suffix.lower()=='.json', 'Нужен путь .json')
            save_new(args.json,json.dumps(reports,ensure_ascii=False,indent=2).encode('utf-8'))
    else:
        data = json.loads(Path(args.config).read_text(encoding='utf-8-sig'), parse_float=D)
        if args.command == 'rollup':
            print(json.dumps(rollup(data),ensure_ascii=False,indent=2))
            return
        reports = [build(args.template, data, args.destination)]
    for d in reports:
        if 'error' in d:
            print(d['file'], d['error'], file=sys.stderr)
        else:
            print(d['number'],d['phase'],len(d['rows']),'поз.',d['base_rub'],'×',d['index'],
                  '→',d['current_rub'],'руб.',*d['warnings'])
    if any('error' in d for d in reports):
        sys.exit(1)


if __name__ == '__main__':
    main()

"""Пересборка согласованных XML Document R10 с сохранением реквизитов проекта."""
import argparse
from collections import Counter, defaultdict
from datetime import datetime
import json
from pathlib import Path
from urllib.parse import unquote, quote
from xml.etree import ElementTree as ET

from control import D, dec, fmt, r10, report, require, solve

MAIN = ('Sroy','Mont','Obor','Other')
ALL = MAIN + tuple('Pz Oz Em Zm Mt Tr Nr Sp Fot SroyFot MontFot OtherFot Tz Tzm'.split())
KINDS = {'D340}':'ЛСР', 'D345}':'ОСР', 'D346}':'ССРСС', 'D356}':'ПЗ'}


def route(rows, inventory):
    groups = defaultdict(list)
    for code, chapter, work, reason in rows:
        require(work.strip() and reason.strip() and type(chapter) is int and 1 <= chapter <= 12, 'Уточните группу '+code)
        groups[chapter,work.strip()].append(code)
    codes = [x[0] for x in rows]
    require(len(set(codes))==len(codes) and set(codes)==set(inventory), 'Пропуск, повтор или чужая ЛС')
    return [(ch,work,sorted(codes),'ОСР' if len(codes)>1 else 'ЛСР') for (ch,work),codes in groups.items()]


def key(root):
    return KINDS.get(root.get('DocumentType','')[-5:]),root.find('Properties').get('LocNum')


def total(v):
    return sum(v[k] for k in MAIN)


def write_cells(node, v, raw=False):
    for k in ALL:
        node.attrib.pop(k,None)
        if v[k]:
            node.set(k,fmt(v[k]))
    if not raw:
        node.set('Total',fmt(total(v)))


def store(node, name, vector):
    child = node.find(name)
    if child is None:
        child = ET.SubElement(node,name)
    child.attrib.clear()
    write_cells(child,vector)


def add(a,b):
    return Counter({k:a[k]+b[k] for k in ALL})


def stem(link):
    return Path(unquote(link).replace('\\','/').split('/')[-1]).stem


def recalc(root, links, bases, cfg):
    summary = key(root)[0]=='ССРСС'
    opts = root.find('Options')
    require(opts.get('RoundMode')=='R10' and opts.get('Thousands')=='Yes', 'Поддерживается Thousands R10')
    numbers = [int(ch.get('Number',0)) for ch in root.find('Chapters') if ch.findall('Position')]
    require(numbers==sorted(numbers) and numbers.count(8)<=1 and all(numbers),'Проверьте порядок глав и ВЗиС')
    acc = Counter()
    subtotals = {}
    base = Counter()
    for ch in root.find('Chapters'):
        n = int(ch.get('Number',0))
        part = Counter()
        for row in ch.findall('Position'):
            v = Counter()
            if row.find('DocLink') is not None:
                kind,code = links[row]
                if kind=='ОСР':
                    v = bases[code]
                    write_cells(row,v,True)
                else:
                    if 'costs' in cfg:
                        data = cfg['costs'][code]
                        require(set(data)<=set(ALL) and set(MAIN)&set(data), 'Неверные графы '+code)
                        write_cells(row,Counter({k:dec(x) for k,x in data.items()}),True)
                    for k in ALL:
                        x = dec(row.get(k,'0'))
                        v[k] = x if k in ('Tz','Tzm') else r10(x)
            elif n==8:
                for k,letter in zip(MAIN[:2],'СМ'):
                    formula = '('+cfg['temporary']+')%Г1:Г7.'+letter
                    require(row.get(k)==formula,'ВЗиС. Проверьте согласованную формулу')
                    v[k] = r10(base[k]*dec(cfg['temporary'].split('*')[0])*dec(cfg['temporary'].split('*')[1])/100)
            elif summary and n==10:
                value = cfg['control']
                v['Other'] = value['amount']
                require(not value['land'], 'Уточните формулу вычета земельных участков в XML')
                row.set('Other',fmt(value['pct'])+'%Г1:Г9')
                row.set('Caption','Строительный контроль-'+fmt(value['pct'])+'%')
            elif summary and n==12:
                a,_,b = row.get('Other','').partition('/')
                v['Other'] = r10(dec(a)/dec(b or 1))
            elif summary and n in (13,15):
                pct = cfg['reserve' if n==13 else 'vat']
                for k,letter in zip(MAIN,'СМОП'):
                    expr = f'Г1.{letter}:Г{n-1}.{letter}'
                    formula = fmt(dec(pct))+'%'+expr
                    require(row.get(k) in (formula,fmt(dec(pct))+'%('+expr+')'), 'Проверьте формулу '+k)
                    v[k] = r10(acc[k]*dec(pct)/100)
            else:
                raise ValueError('Неизвестная строка '+str(row.get('Number')))
            store(row,'Total',v)
            part = add(part,v)
        if ch.findall('Position'):
            store(ch,'Total',part)
        acc = add(acc,part)
        if ch.find('Summary') is not None or ch.findall('Position'):
            store(ch,'Summary',acc)
        if n and n<8:
            base = acc
        if n:
            subtotals[n] = acc
    return base,acc,subtotals


def assemble(folder, cfg, out):
    files = sorted(folder.rglob('*.xml'))
    index = {f.stem:f for f in files}
    require(len(index)==len(files), 'Совпали имена XML')
    docs = {name:ET.parse(path).getroot() for name,path in index.items()}
    mapping = {key(t):name for name,t in docs.items() if t.get('DocumentType','')[-5:] in KINDS}
    require(len(mapping)==sum(t.get('DocumentType','')[-5:] in KINDS for t in docs.values()), 'Повтор шифра')
    def single(kind):
        a, = [name for (k,_),name in mapping.items() if k==kind]
        return a
    ss, note = single('ССРСС'),single('ПЗ')
    s,z = docs[ss],docs[note]
    ls = [num for k,num in mapping if k=='ЛСР']
    objects = {num:name for (k,num),name in mapping.items() if k=='ОСР'}
    plan = route(cfg['rows'],ls)
    require('costs' in cfg or cfg.get('replay') is True, 'Нужны рассчитанные графы ЛС')
    if 'costs' in cfg:
        require(set(cfg['costs'])==set(ls),'Покрытие рассчитанных ЛС')
    require(len(cfg['temporary'].split('*'))==2,'Формат ВЗиС a*b')
    require(not out.is_relative_to(folder),'Результат должен быть вне исходного комплекта')
    require(cfg.get('replay') is True or cfg.get('basis_confirmed') is True,'Проверьте применимость шкалы и индексов')
    require(datetime.strptime(s.find('DocDates').get('CurrPriceDate'),'%d.%m.%Y').date().isoformat()==cfg['asof'], 'Дата ССР')
    generated = [*objects.values(),ss,note]
    targets = {a:(out/index[a].name if a in generated else index[a]) for a in index}
    links,edges,actual = {},defaultdict(list),{}
    for name in [*objects.values(),ss]:
        for c in docs[name].find('Chapters'):
            for r in c.findall('Position'):
                link = r.find('DocLink')
                if link is None:
                    continue
                other = stem(link.get('Link'))
                require(other in docs,'Цель не найдена '+other)
                kind,code = key(docs[other])
                require(kind=='ЛСР' or (name==ss and kind=='ОСР'),'Некорректный уровень связи')
                require(code==r.get('Obosn') and docs[other].find('Properties').get('Description')==r.get('Caption'), 'Шифр или наименование '+code)
                require((link.get('DocType'),link.get('LinkType'))==(('LS','RS') if kind=='ЛСР' else ('OS','OS')),'Тип ссылки')
                links[r] = kind,code
                edges[name].append(other)
                link.set('Link',str(targets[other]))
                if name==ss:
                    require(other not in actual,'Повтор ссылки ССР')
                    actual[other] = int(c.get('Number'))
    expected = []
    for name,chapter in actual.items():
        kind,code = key(docs[name])
        members = sorted(key(docs[t])[1] for t in edges[name]) if kind=='ОСР' else [code]
        expected.append((chapter,members,kind))
    require(set(objects.values())<=set(actual) and sorted(expected)==sorted((n,m,k) for n,_,m,k in plan), 'Шаблон не соответствует группировке ЛС')
    bases = {}
    trace = []
    for code,name in objects.items():
        base,full,_ = recalc(docs[name],links,bases,cfg)
        bases[code] = base
        trace.append([code,fmt(total(base)),fmt(total(full))])
    chapters = {int(c.get('Number')):c for c in s.find('Chapters') if c.get('Number')}
    for n in (10,13,15):
        require(len(chapters[n].findall('Position'))==1,'Проверьте главу '+str(n))
    require('строительн' in chapters[10].find('Position').get('Caption','').lower() and 'контрол' in chapters[10].find('Position').get('Caption','').lower(),'Строка контроля')
    order = [int(c.get('Number')) for c in s.find('Chapters') if c.get('Number')]
    require(order==sorted(set(order)) and order[-1]==15,'Порядок глав')
    cfg = dict(cfg)
    cfg['control'] = dict(amount=D(0),pct=D(0),land=D(0))
    _,_,pre = recalc(s,links,bases,cfg)
    v9 = pre[max(n for n in pre if n<=9)]
    v12 = pre[max(n for n in pre if n<=12)]
    value = solve(total(v9),total(v12),v12['Obor'],cfg)
    cfg['control'] = value
    _,gross,totals = recalc(s,links,bases,cfg)
    require(total(totals[max(n for n in totals if n<=12)])==value['total12'],'База контроля изменилась')
    net = totals[13]
    estimate = dict(Total=total(gross),Smr=net['Sroy']+net['Mont'],Eq=net['Obor'],
                    Other=net['Other'],Vat=total(gross)-total(net))
    for k,x in estimate.items():
        z.find('Estimate/'+k).set('Curr',fmt(x/1000))
    require(sum(dec(a.get('Share')) for a in z.findall('Data/FinSources/Item'))==100,'Финансирование')
    mult = {a.get('KMult') for num in ls for a in docs[mapping['ЛСР',num]].findall('.//Position/Quantity[@KMult]')}
    require(mult=={a.get('Value') for a in z.findall('KInfo/KMult/Auto/Item')},'Актуализируйте кратности ПЗ')
    entries = z.findall('DocsList/*/Item')
    guid = {a.get('Guid'):stem(a.get('Link')) for a in entries}
    require(len(guid)==len(entries) and None not in guid,'GUID ПЗ')
    require(Counter(t for t in guid.values() if t in docs)==Counter(t for t in docs if t!=note),'Перечень ПЗ')
    missing = []
    count = 0
    for item in entries:
        name = guid[item.get('Guid')]
        dep = [guid[x.get('Guid')] for x in item.findall('Dependencies/Item')]
        if name in docs and key(docs[name])[0]=='ЛСР':
            code = key(docs[name])[1]
            children = [a for a in entries if guid[a.get('Guid')] in dep and a.get('LinkType')=='ВОР']
            require(children and all(a.get('Code')=='ВОР '+code for a in children), 'Проверьте ВОР '+code)
        if name in generated:
            require(sorted(dep)==sorted(edges[name]),'Состав зависимостей ПЗ')
            for x in item.findall('Dependencies'):
                item.remove(x)
            block = ET.SubElement(item,'Dependencies')
            for child in edges[name]:
                ET.SubElement(block,'Item',Guid=next(g for g,t in guid.items() if t==child))
        count += len(dep)
        if name in targets:
            item.set('Link','grand://File/'+quote(targets[name].as_posix()))
        else:
            filename = unquote(item.get('Link')).replace('\\','/').split('/')[-1]
            if not any(f.is_file() for f in folder.rglob(filename)):
                missing.append(filename)
    tei = z.find('Data/TEI/Main/Item')
    delta = None
    if tei is not None and tei.get('Price') and tei.get('Value'):
        delta = fmt(dec(tei.get('Price'))*dec(tei.get('Value'))-estimate['Total']/1000)
    status = dict(groups=plan,objects=trace,control=value,estimate_rub=estimate,dependencies=count,
                  missing=missing,delta_if_comparable_thousands=delta,mode='проект по шаблону')
    out.mkdir(parents=True,exist_ok=False)
    for name in generated:
        ET.indent(docs[name])
        ET.ElementTree(docs[name]).write(targets[name],encoding='windows-1251',xml_declaration=True)
        ET.parse(targets[name])
    (out/'Контроль.md').write_text(report(value,cfg),encoding='utf-8')
    (out/'result.json').write_text(json.dumps(status,ensure_ascii=False,indent=2,default=fmt),encoding='utf-8')
    print('XML',len(generated),'Всего, руб.',fmt(estimate['Total']),'СК',fmt(value['pct']),'%')


if __name__=='__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('folder',type=Path)
    cli.add_argument('config',type=Path)
    cli.add_argument('out',type=Path)
    args = cli.parse_args()
    assemble(args.folder.resolve(),json.loads(args.config.read_text(encoding='utf-8-sig'),parse_float=D),args.out.resolve())

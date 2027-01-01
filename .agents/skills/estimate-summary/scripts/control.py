"""Строительный контроль по индексам к СМР. Все денежные входы в рублях."""
from datetime import date
from decimal import Decimal as D, ROUND_HALF_UP

BANDS = [(30,'2.14'),(50,'1.93'),(70,'1.81'),(90,'1.72'),(125,'1.61'),
         (150,'1.56'),(200,'1.47'),(300,'1.36'),(400,'1.28'),(500,'1.23'),
         (600,'1.18'),(750,'1.13'),(900,'1.09')]


def require(test, message):
    if not test:
        raise ValueError(message)


def dec(v):
    x = D(str(v).replace(',', '.'))
    require(x.is_finite(), 'Нечисловое значение')
    return x


def r10(x):
    return dec(x).quantize(D('1E1'), rounding=ROUND_HALF_UP)


def fmt(x):
    s = format(x, 'f')
    return (s.rstrip('0').rstrip('.') if '.' in s else s).replace('.', ',')


def rate(millions):
    require(millions > 0, 'Нет базы контроля')
    for upper, pct in BANDS:
        require(millions != upper, 'Точная граница шкалы. Проверьте редакцию и интервал')
        if millions < upper:
            return D(pct)
    return (D('4.193') * millions ** D('-0.1978')).quantize(D('.01'), rounding=ROUND_HALF_UP)


def solve(base9, subtotal, equipment, config):
    """subtotal = главы 1–12 без самой строки контроля, включая оборудование и землю."""
    land = dec(config['land'])
    require(0 <= land < base9 <= subtotal and 0 <= equipment <= subtotal-land, 'Базы СК')
    asof = date.fromisoformat(config['asof'])
    warning = []
    for key in ('smr','eq') if equipment else ('smr',):
        source = config[key]
        require(source['url'].startswith('https://') and source['row'].strip() and dec(source['index'])>0, 'Источник индекса '+key)
        if date.fromisoformat(source['date']) > asof:
            require(config.get('replay') is True, 'На дату расчёта ещё нет письма '+key)
            warning.append('Только воспроизведение. Письмо '+source['date']+' позже '+config['asof'])
    i = dec(config['smr']['index'])
    j = dec(config['eq']['index']) if equipment else D(1)
    amount = D(0)
    seen = set()
    for _ in range(20):
        require(amount not in seen, 'Ставка меняет диапазон. Требуется проверка базы')
        seen.add(amount)
        millions = ((subtotal+amount-land-equipment)/i+equipment/j)/1000000
        pct = rate(millions)
        updated = r10((base9-land)*pct/100)
        if updated == amount:
            return dict(millions=millions, pct=pct, amount=amount, base=base9-land,
                        total12=subtotal+amount, equipment=equipment, land=land, warnings=warning)
        amount = updated
    raise ValueError('Нет устойчивой ставки')


def report(v, config):
    lines = ['# Строительный контроль · расчёт по индексам к СМР', '',
             config['object'], '', 'Дата расчёта '+config['asof'], '',
             *v['warnings'], '', 'Суммы в рублях. Уровень пересчёта 01.01.2000.', '',
             '| Показатель | Значение |','|---|---:|']
    for name,key in [('Главы 1–12','total12'),('Приобретение земли','land'),
                     ('Оборудование','equipment'),('База в млн руб. на 2000 год','millions'),
                     ('Ставка, %','pct'),('Главы 1–9 без покупки земли','base'),('Начисление главы 10','amount')]:
        lines.append('| '+name+' | '+fmt(v[key])+' |')
    lines.extend(['','База в млн руб. = ((главы 1–12 − земля − оборудование) / индекс СМР + оборудование / индекс оборудования) / 1 000 000.',
                  '', 'Начисление = (главы 1–9 − земля) × ставка / 100, округление до 10 руб.', ''])
    for key in ('smr','eq') if v['equipment'] else ('smr',):
        row = config[key]
        lines.append('- ['+row['row']+']('+row['url']+'), '+row['date']+' — '+fmt(dec(row['index'])))
    lines.extend(['',config['basis'],''])
    return '\n'.join(lines)


if __name__ == '__main__':
    import argparse
    import json
    from pathlib import Path
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('config', type=Path)
    cli.add_argument('base9', type=dec)
    cli.add_argument('subtotal', type=dec)
    cli.add_argument('equipment', type=dec)
    args = cli.parse_args()
    config = json.loads(args.config.read_text(encoding='utf-8-sig'), parse_float=D)
    require(config.get('replay') is True or config.get('basis_confirmed') is True, 'Не подтверждены основания')
    print(report(solve(args.base9,args.subtotal,args.equipment,config),config))

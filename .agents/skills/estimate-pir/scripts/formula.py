"""Ограниченный расчёт формул ГРАНД-Сметы. Внешний код не выполняется."""
import ast
import operator as op
import re
from decimal import Decimal as D, ROUND_HALF_UP

OPS = {ast.Add: op.add, ast.Sub: op.sub, ast.Mult: op.mul, ast.Div: op.truediv,
       ast.Lt: op.lt, ast.Gt: op.gt, ast.LtE: op.le, ast.GtE: op.ge, ast.Eq: op.eq}
NAME = re.compile(r'\b[^\W\d]\w*\b')


def num(v):
    x = D(str(v).replace(',', '.'))
    if not x.is_finite():
        raise ValueError(v)
    return x


def fmt(x):
    return format(num(x).normalize(), 'f').replace('.', ',')


def rnd(x, step):
    return (x / step).quantize(D(1), rounding=ROUND_HALF_UP) * step


def variables(root):
    return {v.get("Identifier").lower(): v.get("Value")
            for v in root.findall('Variables/Variable') if v.get("Identifier") and v.get("Value")}


def expand(expr, values, active=()):
    def replace(m):
        key = m[0].lower()
        if key not in values:
            return m[0]
        if key in active or len(active) > 60:
            raise ValueError('Цикл переменных ' + key)
        s = expand(values[key], values, active + (key,))
        return s if re.fullmatch(r'\d+(?:[.,]\d+)?', s) else '(' + s + ')'
    result = NAME.sub(replace, expr)
    if len(result) > 80000:
        raise ValueError("Слишком длинная формула")
    return result


def calculate(expr, root=None):
    """Только числа, четыре действия, сравнения, Если, И, Округл и точный ВПР."""
    src = re.sub(r'(?<![=<>])=(?!=)', '==', expr.strip().lower().replace(',', '.').replace(';', ','))
    if len(src) > 80000 or not re.fullmatch(r'[\w\s.,=<>+*/()-]+', src):
        raise ValueError('Недопустимая формула ' + src[:60])
    # Сохраняем десятичные константы до разбора AST.
    constants = {}
    def capture(m):
        k = 'v_' + str(len(constants))
        constants[k] = D(m[0])
        return k
    if 'v_' in src:
        raise ValueError('Недопустимое имя')
    src = re.sub(r'(?<![\w.])\d+(?:\.\d+)?(?![\w.])', capture, src)

    def visit(t):
        if isinstance(t, ast.Name) and t.id in constants:
            return constants[t.id]
        if isinstance(t, ast.BinOp) and type(t.op) in OPS:
            return OPS[type(t.op)](visit(t.left), visit(t.right))
        if isinstance(t, ast.UnaryOp) and isinstance(t.op, (ast.UAdd, ast.USub)):
            return -visit(t.operand) if isinstance(t.op, ast.USub) else visit(t.operand)
        if isinstance(t, ast.Compare) and len(t.ops) == 1 and type(t.ops[0]) in OPS:
            return OPS[type(t.ops[0])](visit(t.left), visit(t.comparators[0]))
        if isinstance(t, ast.Call) and not t.keywords:
            f, a = t.func, t.args
            if isinstance(f, ast.Name):
                if f.id == 'если' and len(a) == 3:
                    return visit(a[1] if visit(a[0]) else a[2])
                if f.id == 'и' and a:
                    return all(visit(k) for k in a)
                if f.id == 'округл' and len(a) == 2:
                    n = visit(a[1])
                    if n == int(n) and abs(n) <= 12:
                        return rnd(visit(a[0]), D(10) ** -int(n))
            if (isinstance(f, ast.Attribute) and f.attr == 'впр' and isinstance(f.value, ast.Name)
                    and len(a) == 2 and root is not None):
                key, col = map(visit, a)
                matches = []
                for table in root.findall('Tables/Table'):
                    if table.get('Identifier', '').lower() == f.value.id:
                        for row in table.findall('Rows/Item'):
                            vals = row.get('Value', '').rstrip(';').split(';')
                            if num(vals[0]) == key and col == int(col) and 1 <= col <= len(vals):
                                matches.append(num(vals[int(col)-1]))
                if len(matches) == 1:
                    return matches[0]
                raise ValueError(f'Нет единственной строки {f.value.id}, ключ {key}, столбец {col}')
        raise ValueError('Не поддержано ' + ast.dump(t)[:100])

    result = visit(ast.parse(src, mode='eval').body)
    if not isinstance(result, D):
        raise ValueError('Ожидалось число')
    return result

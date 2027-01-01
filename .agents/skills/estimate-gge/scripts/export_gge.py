"""Экспорт поддерживаемых позиций ЛС из Document в Construction РИМ 3.01."""

import argparse
import json
import math
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import datetime
from decimal import ROUND_HALF_UP, InvalidOperation
from decimal import Decimal as D
from pathlib import Path
from urllib.parse import unquote, urlsplit
from zipfile import BadZipFile

SCHEMA = "LocalEstimateResourceIndexMethod-3_01.xsd"
XSI = "http://www.w3.org/2001/XMLSchema-instance"
ET.register_namespace("xsi", XSI)


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def dec(s):
    value = D(str(s).replace(",", "."))
    require(value.is_finite(), "Нужно конечное число")
    return value


def money(x):
    return x.quantize(D("0.01"), rounding=ROUND_HALF_UP)


def fmt(x):
    if isinstance(x, D):
        return format(x.normalize(), "f") if x else "0"
    return str(x)


def put(e, name, value=None):
    sub = ET.SubElement(e, name)
    if value is not None:
        sub.text = fmt(value)
    return sub


def fields(e, **values):
    for k, v in values.items():
        put(e, k, v)


def date(parent, name, text, mode="date"):
    dt = datetime.strptime(text, "%d.%m.%Y")
    e = put(parent, name)
    put(e, "Year", dt.year)
    if mode != "cur":
        put(e, "Month", dt.month)
    if mode == "date":
        put(e, "Day", dt.day)
    else:
        put(e, "Quarter", (dt.month - 1) // 3 + 1)


def header(d, profile):
    require(
        d.tag == "Document" and d.get("DocumentType") == "{2B0470FD-477C-4359-9F34-EEBE36B7D340}",
        "Нужна локальная смета ГРАНД-Сметы",
    )
    require(
        d.find("Parameters").get("Mode2020Order") == "2026"
        and "2022Mode" in d.find("Parameters").get("Options", "").split(),
        "Поддержан режим РИМ 2026",
    )
    required = {
        "region",
        "zone",
        "subregion",
        "territory",
        "construction_number",
        "object_number",
        "method",
        "registration_date",
        "registration_number",
        "order",
    }
    require(
        set(profile) == required
        and all(isinstance(v, str) and v.strip() for v in profile.values()),
        "Проверить поля профиля: " + ", ".join(sorted(required)),
    )
    r = d.find("RegionInfo").attrib
    require(
        r["AdmRegionCode"] == profile["region"] and r["AdmRegionZone"] == profile["zone"],
        "Регион или зона в профиле отличаются от XML",
    )
    require(
        not d.findall("AddZatrats/*/*") and d.find(".//MarketAnalysisDocLink") is None,
        "Дополнительные затраты и КА вне профиля",
    )
    require(
        [k.get("Code") for k in d.findall("Koefficients/K")]
        in ([], ["421/пр_2020_прил.10_т.5_п.9.3_гр.3"]),
        "Проверить общие коэффициенты",
    )
    for k in d.findall("Koefficients/K"):
        require(
            k.get("AllVidRabs") == "No"
            and k.get("VrGroupsLinks", "").replace(" ", "") == "(0,1,4,5,6,7,10003)",
            "Неизвестная область действия общего коэффициента",
        )
    p = d.find("Properties").attrib
    dates = d.find("DocDates").attrib
    root = ET.Element("Construction", {"{" + XSI + "}noNamespaceSchemaLocation": SCHEMA})
    meta = put(root, "Meta")
    fields(put(meta, "Soft"), Name="SmetaAI", Version="1.0")
    fields(put(meta, "File"), Type="ЛС", Version="3.01")
    fields(root, Num=profile["construction_number"], Name=p["Constr"])
    obj = put(root, "Object")
    fields(obj, Num=profile["object_number"], Name=p["Object"])
    es = put(obj, "Estimate")
    legal = put(es, "Legal")
    for key, src in [
        ("Main", ""),
        ("Metodology", None),
        ("Overheads", "/Overhd_Info"),
        ("Profits", "/Profit_Info"),
        ("Indexes", "/Index_Info"),
    ]:
        if key == "Indexes":
            index = d.find("FRSN_Info/Index_Info")
            if index is None or not index.get("RegNumber", "").strip():
                print(
                    "Нет регистрационного номера индексов. Legal/Indexes пропущен, проверьте реквизиты."
                )
                continue
        data = (
            d.find("FRSN_Info" + src).attrib
            if src is not None
            else {
                "BaseName": profile["method"],
                "BaseType": "GSN",
                "RegDate": profile["registration_date"],
                "RegNumber": profile["registration_number"],
                "OrderDetails": profile["order"],
            }
        )
        k = put(legal, key)
        fields(
            k,
            Name=data["BaseName"].replace("\r\n", "\n"),
            Type={"GSN": "ГСН", "INFO": "Справочная информация"}[data["BaseType"]],
        )
        date(k, "Date", data["RegDate"])
        fields(k, Num=data["RegNumber"], Orders=data["OrderDetails"].replace("\r\n", "\n"))
    put(es, "Salary", d.find("FRSN_Info/Wage_Info").attrib["OrderDetails"])
    r = d.find("RegionInfo").attrib
    region = put(es, "Region")
    fields(region, RegionCode=r["AdmRegionCode"], RegionName=r["AdmRegionZone"])
    fields(
        put(region, "SubRegion"),
        SubRegionCode=profile["subregion"],
        SubRegionName=r["AdmRegionZone"],
    )
    fields(es, ТerritoryТype=profile["territory"], Num=p["LocNum"], Name=p["Description"])
    date(es, "Date", dates["СreationDate"])
    date(es, "PriceLevelBase", dates["BasePriceDate"], "base")
    date(es, "PriceLevelCur", dates["CurrPriceDate"], "cur")
    price = put(es, "EstimatePrice")
    names = {q.get("ID"): q.get("Value") for q in d.findall("GsDocSignatures/Item")}
    fields(put(es, "Signatures"), ComposeFIO=names["300"], VerifyFIO=names["310"])
    return root, price, put(es, "Sections")


def apply_coeff(parent, ks, mode):
    details = []
    for k in ks:
        require(
            set(k.attrib)
            <= {
                "Caption",
                "Code",
                "Options",
                "Value_OZ",
                "Value_EM",
                "Value_MT",
                "Level",
                "AllVidRabs",
                "VrGroupsLinks",
            }
            and "Curr" in k.get("Options", "").split(),
            "Неизвестный коэффициент или уровень цен",
        )
        require(
            k.get("Code")
            in (
                "421/пр_2020_прил.10_т.5_п.9.3_гр.3",
                "Прил.27.3 п.3.1",
                "ВОР",
                "571/пр_2022_п.83_т.2_стр.4_стб.3",
            ),
            "Коэффициент вне профиля: " + str(k.get("Code")),
        )
        if mode == "separate":
            require(
                "Value_MT" in k.attrib and not {"Value_OZ", "Value_EM"} & set(k.attrib),
                "Коэффициент отдельной позиции",
            )
        vals = {}
        if mode == "cost":
            if "Value_EM" in k.attrib:
                vals["ЭМ"] = dec(k.get("Value_EM"))
            if "Value_MT" in k.attrib:
                vals["МАТ"] = dec(k.get("Value_MT"))
            if "Value_OZ" in k.attrib:
                vals["ЗТ"] = dec(k.get("Value_OZ"))
            if "Value_EM" in k.attrib:
                vals["ЗТМ"] = dec(k.get("Value_EM"))
        else:
            attr = {
                "worker": "Value_OZ",
                "machine": "Value_EM",
                "mat": "Value_MT",
                "separate": "Value_MT",
            }[mode]
            if attr in k.attrib:
                vals["Стоимость" if mode == "separate" else "Расход"] = dec(k.get(attr))
        if vals:
            details.append((k, vals))
    if not details:
        return D(1)

    def product(key):
        return math.prod((v.get(key, 1) for _, v in details), start=D(1))

    if mode == "cost":
        final = {"ОТ": product("ЗТ"), "ЭМ": product("ЭМ"), "ОТМ": product("ЗТМ")}
        if any("МАТ" in v for _, v in details):
            final["МАТ"] = product("МАТ")
        final.update(ЗТ=product("ЗТ"), ЗТМ=product("ЗТМ"))
    elif mode == "separate":
        final = {"Стоимость": product("Стоимость")}
    else:
        final = {"Расход": product("Расход"), "Стоимость": D(1)}
    group = put(parent, "Coefficients")
    for k, vals in [(None, final)] + details:
        el = put(group, "Final" if k is None else "Coefficient")
        vs = put(el, "Values")
        for key, v in vals.items():
            fields(put(vs, "Value"), Target=key, CoefValue=v)
        if k is not None:
            fields(el, Name=k.attrib["Caption"], Reason=k.attrib["Code"])
    return product("Стоимость" if mode == "separate" else "Расход")


def add_prices(e, src, price, total, indexes):
    fields(e, PricePerUnitCur=price, PriceTotalCur=total)
    if "ForcedResIdx" in src.get("Options", "").split():
        key = src.attrib["IndexCode"]
        ri = indexes[key]
        kind = "EM" if src.tag == "Mch" else "MT"
        base = dec(src.find("PriceBase").attrib["MT" if src.tag == "Position" else "Value"])
        index = dec(ri.get(kind, "1"))
        fields(e, PricePerUnitBase=base, PriceTotalBase=0)
        eindex = put(e, "Index")
        fields(eindex, Name=ri.attrib["Caption"], Reason=key, Num=1)
        fields(put(eindex, "Value"), Final=index, IndexValue=index)


def summary(parent, s):
    for typ in ["Building", "Summary"]:
        if typ == "Summary":
            fields(parent, Other=0, OtherTotal=0)
        e = put(parent, typ)
        for key in [
            "Total",
            "WorkersSalary",
            "MachinistSalary",
            "Salary",
            "Overhead",
            "Profit",
            "Machines",
        ]:
            put(e, key, s[key])
        fields(put(e, "Materials"), Total=s["Materials"], Price=s["Materials"])
        put(e, "Direct", s["Direct"])
        if typ == "Summary":
            fields(
                e,
                TotalLaborCosts=s["LaborCosts"] + s["MachinistLaborCosts"],
                LaborCosts=s["LaborCosts"],
                MachinistLaborCosts=s["MachinistLaborCosts"],
            )
        fields(e, Transport=s["Transport"], Price=s["Total"])
    put(parent, "Total", s["Total"])
    require(s["Total"] == s["Direct"] + s["Overhead"] + s["Profit"], "Не сходится итог")


def cost(item, p, qty, ks, vr, idx, ids):
    s = Counter()
    require(vr.get("NaclMask") == vr.get("PlanMask") == "ФОТ", "База НР и СП должна быть ФОТ")
    require(
        p.find("Resources/Tzr") is not None or p.find("Resources/Tzm") is not None,
        "Нет трудовых ресурсов нормы",
    )
    nr = put(item, "Overheads")
    sp = put(item, "Profits")
    c = put(item, "Cost")
    q = p.find("Quantity")
    fields(
        c,
        Num=p.get("Number"),
        Prefix="ГЭСНр" if p.get("Code").startswith("ГЭСНр") else "ГЭСН",
        Code=p.get("Code").removeprefix("ГЭСН").removeprefix("р"),
        Name=p.get("Caption"),
        Quantity=qty,
        QuantityFormula=fmt(dec(q.get("Fx").lstrip("=")))
        + (" / " + q.attrib["KUnit"] if q.attrib["KUnit"] != "1" else ""),
        QuantityTotal=qty,
        Unit=p.get("Units"),
    )
    unit = put(c, "PerUnit")
    totals = put(c, "Totals")
    apply_coeff(c, ks, "cost")
    internal = put(c, "ResourcesInternal")
    extra = None
    crew = D(0)
    for j, r in enumerate(p.find("Resources"), 1):
        require(r.tag in {"Tzr", "Tzm", "Mch", "Mat"} and j < 1000, "Ресурс вне профиля")
        require(
            set(r.get("Options", "").split()) <= {"NotCount", "Project", "ForcedResIdx"},
            "Особые параметры ресурса " + str(r.get("Code")),
        )
        cons = dec(r.get("Quantity", "0"))
        require("Quantity" in r.attrib or "Project" in r.get("Options", ""), "Нет расхода")
        if r.tag == "Tzm":
            put(unit, "MachinistLaborCosts", cons)
            continue
        if r.tag == "Tzr":
            put(unit, "LaborCosts", cons)
        external = "NotCount" in r.get("Options", "")
        if external:
            require(r.tag == "Mat", "Неучтённый ресурс вне профиля")
            if extra is None:
                extra = put(c, "Resources")
            res = put(extra, "Material")
            # В этом формате порядковый номер ресурса включает строки Tzm.
            ident = str(int(p.get("SysID")) * 1000 + j)
            require(ident not in ids, "Неоднозначный ID ресурса")
            ids[ident] = len(ids) + 1
            put(res, "IDResource", ids[ident])
        else:
            res = put(internal, {"Tzr": "Worker", "Mch": "Machine", "Mat": "Material"}[r.tag])
        fields(
            res, Code=r.get("Code"), Name=r.get("Caption"), Consumption=cons, Unit=r.get("Units")
        )
        mode = {"Tzr": "worker", "Mch": "machine", "Mat": "mat"}[r.tag]
        holder = ET.Element("tmp")
        full = cons * qty * apply_coeff(holder, ks, mode)
        vol = full.quantize(D("0.0000001"), rounding=ROUND_HALF_UP)
        price = D(0) if external else dec(r.find("PriceCurr").attrib["Value"])
        amount = money(price * vol)
        add_prices(res, r, price, amount, idx)
        put(res, "ConsumptionTotal", vol)
        res.extend(holder)
        if mode == "worker":
            s["WorkersSalary"] += amount
            s["LaborCosts"] += vol
        elif mode == "machine":
            s["Machines"] += amount
            if r.find("Tzm2022") is None:
                continue
            require(len(r.findall("Tzm2022")) == 1, "Требуется один разряд машиниста")
            z = r.find("Tzm2022").attrib
            wage, grade, count = dec(z["Price"]), dec(z["WorkClass"]), dec(z["Quantity"])
            crew += cons * count
            opvol = (full * count).quantize(D("0.0000001"), rounding=ROUND_HALF_UP)
            salary = money(wage * opvol)
            op = put(res, "Machinist")
            fields(
                op,
                Code=f"4-100-{int(grade * 10):03}",
                Grade=grade,
                Consumption=cons * count,
                Count=count,
                Unit="чел.-ч",
                PricePerUnitCur=wage,
                PriceTotalCur=salary,
                ConsumptionTotal=opvol,
            )
            apply_coeff(op, ks, "machine")
            s["MachinistSalary"] += salary
            s["MachinistLaborCosts"] += opvol
        else:
            s["Materials"] += amount
    require(
        crew == dec(unit.findtext("MachinistLaborCosts", "0")),
        "Проверьте состав машинистов: " + p.get("Number"),
    )
    s["Salary"] = s["WorkersSalary"] + s["MachinistSalary"]
    s["Direct"] = s["Salary"] + s["Machines"] + s["Materials"]
    curr = put(totals, "Current")
    nat = put(totals, "Natural")
    for key in [
        "Direct",
        "Machines",
        "WorkersSalary",
        "MachinistSalary",
        "Salary",
        "Materials",
        "LaborCosts",
        "MachinistLaborCosts",
    ]:
        if s[key]:
            put(nat if key.endswith("Costs") else curr, key, s[key])
    for e, reason, perc, field in [
        (nr, "NrCode", "NaclCurr", "Overhead"),
        (sp, "SpCode", "PlanCurr", "Profit"),
    ]:
        rate = dec(vr.attrib[perc])
        s[field] = money(rate * s["Salary"] / 100)
        fields(
            e,
            Reason=vr.attrib[reason],
            Name=vr.get("Caption"),
            Target="ФОТ",
            Value=rate,
            ValueTotal=rate,
            PriceCur=s[field],
        )
    s["Total"] = s["Direct"] + s["Overhead"] + s["Profit"]
    return s


def convert(d, profile, allocations=None):
    if allocations is None:
        allocations = {}
    require(isinstance(allocations, dict), "Ожидается словарь пересчётов ЛС")
    rules = allocations.copy()
    groups = {}
    splits = set()
    root, price, sections = header(d, profile)
    ridx = {q.get("Code"): q for q in d.find("Indexes/IndexesRes")}
    pidx = {q.get("Code"): q for q in d.find("Indexes/IndexesPos")}
    vids = {v.get("ID"): v for v in d.iter("Vid_Rab")}
    ids = {}
    grand = Counter()
    require(
        len(d.findall("Chapters/Chapter/Position")) == len(list(d.iter("Position"))) > 0,
        "Проверить структуру разделов",
    )
    positions = d.findall("Chapters/Chapter/Position")
    for key in ("Number", "SysID"):
        require(all(p.attrib[key].strip() for p in positions), "Не заполнен " + key)
        require(len({p.attrib[key] for p in positions}) == len(positions), "Повтор " + key)
    require(
        all(
            ch.tag == "Chapter" and len(ch) > 0 and all(p.tag == "Position" for p in ch)
            for ch in d.find("Chapters")
        ),
        "Нет поддержки вложенных разделов и служебных строк",
    )
    for j, ch in enumerate(d.findall("Chapters/Chapter"), 1):
        s = put(sections, "Section")
        fields(s, Code=j, Name=ch.attrib["Caption"])
        ls = put(s, "Items")
        subtotal = Counter()
        for p in ch.findall("Position"):
            c = p.attrib["Code"]
            require(
                all(
                    q.tag
                    in {
                        "PriceBase",
                        "PriceCurr",
                        "Quantity",
                        "Koefficients",
                        "Resources",
                        "WorksList",
                    }
                    for q in p
                ),
                "Неподдерживаемые узлы позиции " + p.attrib["Number"],
            )
            require(
                len(p.findall("Quantity")) == 1 and p.get("MarketAnalysisDocLink") is None,
                "Особая структура позиции " + p.attrib["Number"],
            )
            work = c.startswith("ГЭСН")
            ismat = c.startswith("ФСБЦ-")
            require(
                c
                in (
                    "ГЭСНр68-02-006-02",
                    "ГЭСН27-03-008-02",
                    "49-1",
                    "02-15-1-01-0010",
                    "ГЭСН27-03-014-01",
                    "ГЭСН27-06-035-01",
                    "ГЭСН27-03-004-01",
                    "ГЭСН27-06-008-02",
                    "ГЭСН27-06-029-01",
                    "ГЭСН27-06-030-01",
                    "ГЭСН27-04-001-04",
                    "ГЭСН27-02-010-02",
                    "ГЭСН01-02-027-05",
                    "ГЭСН27-09-008-01",
                    "ГЭСН27-09-012-01",
                    "ГЭСН27-09-015-01",
                    "ГЭСН27-09-006-01",
                    "03-1",
                    "03-2",
                    "14-1",
                    "14-2",
                    "01-20-1-01-0008",
                )
                or ismat,
                "Вне профиля: " + c,
            )
            require(
                p.get("Vr2001")
                in (
                    ("10085",)
                    if c.startswith("ГЭСНр68")
                    else ("10004",)
                    if c.startswith("ГЭСН01")
                    else ("10031",)
                    if work or ismat
                    else ("11391",)
                    if c == "02-15-1-01-0010"
                    else ("11390", "11411")
                ),
                "Вид работ вне профиля: " + c,
            )
            require(
                set(p.get("Options", "").split()) <= {"ForcedResIdx", "OnlyPosNk", "OnlyPosPk"},
                "Особые параметры: " + c,
            )
            require(work or p.find("Resources") is None, "Неожиданные ресурсы " + c)
            q = p.find("Quantity")
            qty = dec(q.attrib["Result"])
            links = q.findall("CalcRows/Item")
            require(
                len(links) == 1 and len(q) == 1 and len(q[0]) == 1,
                "Нужна одна связь с ВОР в позиции " + p.attrib["Number"],
            )
            link = links[0].attrib
            require(
                urlsplit(link["ExternalLink"]).scheme == "grand"
                and link["LinkedPosNumber"].strip()
                and urlsplit(link["ExternalLink"]).path,
                "Проверить ссылку ВОР: " + c,
            )
            require(work or dec(q.get("KUnit", 1)) == 1, "Кратность отдельной позиции: " + c)
            require(
                qty > 0 and qty * dec(q.get("KUnit", 1)) == dec(q.attrib["Fx"].removeprefix("=")),
                "Проверить формулу объёма: " + c,
            )
            number = p.attrib["Number"]
            source = dec(link["Value"])
            physical = qty * dec(q.get("KUnit", 1))
            require(source > 0, "Неположительный объём ВОР: " + number)
            group = (urlsplit(link["ExternalLink"]).path, link["LinkedPosNumber"], c)
            groups.setdefault(group, []).append((source, physical, p.get("NotCountedResSysID")))
            if number in rules:
                rule = rules.pop(number)
                require(
                    isinstance(rule, dict)
                    and rule.get("vor") == link["LinkedPosNumber"]
                    and rule.get("code") == c,
                    "Неверная привязка пересчёта: " + number,
                )
                if rule.get("factor") == "split":
                    require(
                        ismat and p.get("Units") == link.get("Units"),
                        "Делить можно только материал в единицах ВОР: " + number,
                    )
                    splits.add(group)
                else:
                    expected = (source * dec(rule["factor"])).quantize(
                        D("0.0000001"), rounding=ROUND_HALF_UP
                    )
                    require(physical == expected, "Расхождение пересчёта: " + number)
            else:
                require(physical == source, "Нужен подтверждённый пересчёт из ВОР: " + number)
            item = put(ls, "Item")
            fields(
                item,
                SummaryType="Строительные",
                WorkType="Строительные" if work or ismat else "Перевозка",
            )
            ks = p.findall("Koefficients/K")
            if work:
                require(
                    "KUnit" in q.attrib and dec(q.get("KUnit")) > 0, "Нужна кратность нормы: " + c
                )
                ks += d.findall("Koefficients/K")
                require(len(p.findall("Resources")) == 1, "Проверить ресурсы " + c)
                amounts = cost(item, p, qty, ks, vids[p.get("Vr2001")], ridx, ids)
            else:
                r = put(item, "Material" if ismat else "Transport")
                fields(
                    r,
                    Num=p.get("Number"),
                    Code=c,
                    Name=p.get("Caption"),
                    Consumption=qty,
                    Unit=p.get("Units"),
                )
                holder = ET.Element("tmp")
                factor = apply_coeff(holder, ks, "separate")
                rate = dec(p.find("PriceCurr").attrib["MT"])
                amount = money(rate * qty * factor)
                add_prices(r, p, rate, amount, pidx)
                put(r, "ConsumptionTotal", qty)
                r.extend(holder)
                if ismat:
                    require(
                        p.get("NotCountedResSysID") in ids,
                        "Не найдена привязка материала в позиции " + p.attrib["Number"],
                    )
                    put(
                        put(r, "LinkResource"),
                        "IDResourceLink",
                        ids[p.attrib["NotCountedResSysID"]],
                    )
                    put(r, "IsReturnMat", "false")
                amounts = Counter(Total=amount, Direct=amount)
                amounts["Materials" if ismat else "Transport"] = amount
            put(put(item, "Totals"), "Current", amounts["Total"])
            put(put(item, "TotalsUnit"), "Current", money(amounts["Total"] / qty))
            qtf = put(item, "QTF")
            fn = Path(unquote(urlsplit(link["ExternalLink"]).path)).with_suffix(".gge").name
            fields(qtf, FileNameQTF=fn, NumQTF=link["LinkedPosNumber"])
            subtotal.update(amounts)
        summary(put(s, "SectionPrice"), subtotal)
        grand.update(subtotal)
    require(not rules, "Не использованы пересчёты: " + ", ".join(rules))
    for group, parts in groups.items():
        if group in splits:
            require(
                len(parts) > 1
                and len({v for v, _, _ in parts}) == 1
                and len({ident for _, _, ident in parts}) == len(parts)
                and sum(volume for _, volume, _ in parts) == parts[0][0],
                "Проверьте сумму долей и ссылки на ресурсы: " + str(group),
            )
        elif group[-1].startswith("ФСБЦ-") and len(parts) > 1:
            raise ValueError(
                "Повтор материала по одной строке ВОР без распределения: " + str(group)
            )
    linked = {p.get("NotCountedResSysID") for p in positions}
    if ids.keys() - linked:
        print("Открытые ресурсы без привязки материала:", sorted(ids.keys() - linked))
    summary(price, grand)
    put(root, "ExportDateTime", datetime.now().strftime("%Y-%m-%dT%H:%M:%S.00"))
    return root


def diffs(l, r, path=""):
    path += "/" + l.tag
    if l.tag != r.tag:
        yield path, l.tag, r.tag
        return
    if l.attrib != r.attrib:
        yield path, l.attrib, r.attrib
    if (l.text or "").strip() != (r.text or "").strip():
        yield path, l.text, r.text
    if [e.tag for e in l] != [e.tag for e in r]:
        yield path, [e.tag for e in l], [e.tag for e in r]
        return
    for i, (u, v) in enumerate(zip(l, r), 1):
        yield from diffs(u, v, path + f"[{i}]")


def check_vor(d, root, path):
    import zipfile

    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as archive:
            files = [f for f in archive.namelist() if f.lower().endswith(".gge")]
            require(len(files) == 1, "Нужна одна ВОР в архиве")
            fn = Path(files[0]).name
            vor = ET.fromstring(archive.read(files[0]))
    else:
        fn = path.name
        vor = ET.parse(path).getroot()
    require(
        vor.tag == "Construction"
        and vor.findtext("Meta/File/Version") == "3.01"
        and vor.find(".//Work") is not None,
        "Нужна ВОР 3.01",
    )
    works = {w.findtext("Num"): w for w in vor.iter("Work")}
    require(len(works) == len(list(vor.iter("Work"))), "Номера ВОР неоднозначны")
    rows = root.findall("Object/Estimate/Sections/Section/Items/Item")
    for p, item in zip(d.iter("Position"), rows, strict=True):
        src = p.find("Quantity/CalcRows/Item").attrib
        num = item.findtext("QTF/NumQTF")
        msg = "Несоответствие ВОР в позиции ЛС " + p.attrib["Number"]
        require(item.findtext("QTF/FileNameQTF") == fn and num in works, msg)
        w = works[num]
        require(
            w.findtext("Name") == src["Caption"]
            and w.findtext("Unit") == src["Units"]
            and dec(w.findtext("Quantity")) == dec(src["Value"]),
            msg,
        )
    print("Проверено ссылок на ВОР:", len(rows))
    missing = works.keys() - {row.findtext("QTF/NumQTF") for row in rows}
    if missing:
        print("Нет ссылок из этой ЛС на строки ВОР:", ", ".join(sorted(missing)))


def compare(root, reference):
    changes = list(diffs(root, reference))
    for k, u, v in changes[:8]:
        print(k, repr(u)[:100], repr(v)[:100])
    ignore = {
        "/Construction[1]/Meta[1]/Soft[1]/Name",
        "/Construction[1]/Meta[1]/Soft[2]/Version",
        "/Construction[5]/ExportDateTime",
    }
    require(
        all(k in ignore for k, _, _ in changes), "Обнаружены отличия от эталона вне служебных полей"
    )
    print("Отличий в сметных данных нет. Отличий в служебных полях:", len(changes))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--profile", required=True, type=Path, help="Подтверждённые реквизиты проекта (JSON)"
    )
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--reference", type=Path, help="Образец ГГЭ только для проверки результата")
    parser.add_argument("--vor", type=Path, help="ВОР в формате GGE или ZIP для проверки ссылок")
    parser.add_argument(
        "--allocations", type=Path, help="Подтверждённые пересчёты ВОР по номерам ЛС (JSON)"
    )
    args = parser.parse_args()
    require(args.output.suffix.lower() == ".gge", "Укажите новый файл .gge")
    d = ET.parse(args.source).getroot()
    profile = json.loads(args.profile.read_text(encoding="utf-8-sig"))
    rules = json.loads(args.allocations.read_text(encoding="utf-8-sig")) if args.allocations else {}
    root = convert(d, profile, rules)
    ET.indent(root, space="  ")
    data = (
        ('<?xml version="1.0" encoding="utf-8"?>\n' + ET.tostring(root, encoding="unicode") + "\n")
        .replace("\n", "\r\n")
        .encode("utf-8")
    )
    result = ET.fromstring(data)
    if args.vor:
        check_vor(d, result, args.vor)
    else:
        print("ВОР не передана, цели ссылок не проверены")
    if args.reference:
        compare(result, ET.parse(args.reference).getroot())
    with args.output.open("xb") as f:
        f.write(data)
    print("Итого, руб.:", result.findtext("Object/Estimate/EstimatePrice/Total"))
    print(
        "Разделов:",
        len(result.findall(".//Section")),
        "позиций:",
        len(result.findall(".//Items/Item")),
    )
    print("Проверить XSD отдельно:", args.output)


if __name__ == "__main__":
    try:
        main()
    except (
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        OSError,
        ET.ParseError,
        InvalidOperation,
        BadZipFile,
    ) as exc:
        raise SystemExit(f"Экспорт остановлен ({type(exc).__name__}): {exc}") from None

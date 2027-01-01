"""Synthetic fixtures only. No project documents or external services."""

import tempfile
import unittest
import xml.etree.ElementTree as ET
from copy import deepcopy
from pathlib import Path
from zipfile import ZipFile

from export_gge import check_vor, compare, convert

PROFILE = {
    "region": "01",
    "zone": "Зона теста",
    "subregion": "00",
    "territory": "Территория",
    "construction_number": "10",
    "object_number": "20",
    "method": "Методика теста",
    "registration_date": "01.01.2026",
    "registration_number": "1",
    "order": "Тест",
}

XML = """<Document DocumentType="{2B0470FD-477C-4359-9F34-EEBE36B7D340}">
<Parameters Mode2020Order="2026" Options="2022Mode"/>
<Properties Constr="Тест" Object="Объект" LocNum="30" Description="Пример"/>
<DocDates СreationDate="01.01.2026" BasePriceDate="01.01.2001" CurrPriceDate="01.01.2026"/>
<RegionInfo AdmRegionCode="01" AdmRegionZone="Зона теста"/>
<FRSN_Info><Overhd_Info/><Profit_Info/><Index_Info/><Wage_Info OrderDetails="Тест"/></FRSN_Info>
<GsDocSignatures><Item ID="300" Value="А"/><Item ID="310" Value="Б"/></GsDocSignatures>
<Indexes><IndexesRes/><IndexesPos/></Indexes>
<VidRab_Catalog><Vid_Rab ID="10031" NaclMask="ФОТ" PlanMask="ФОТ" NaclCurr="50" PlanCurr="25" NrCode="А" SpCode="Б" Caption="Тест"/></VidRab_Catalog>
<Chapters><Chapter Caption="Тест">
<Position Number="1" SysID="10" Code="ГЭСН27-09-008-01" Caption="Работа" Units="100 шт" Vr2001="10031">
<Quantity Fx="=16" Result="0,16" KUnit="100"><CalcRows><Item Caption="Работа" Value="16" Units="шт" ExternalLink="grand://File/work/demo.xml?ID=1" LinkedPosNumber="1"/></CalcRows></Quantity>
<Resources>
<Tzr Code="1-100-30" Caption="Рабочий" Units="чел.-ч" Quantity="5"><PriceCurr Value="100"/></Tzr>
<Mat Code="01" Caption="Материал" Units="шт" Quantity="100" Options="NotCount"/>
</Resources></Position>
<Position Number="2" SysID="11" Code="ФСБЦ-01" Caption="Материал" Units="шт" Vr2001="10031" NotCountedResSysID="10002">
<Quantity Fx="=16" Result="16"><CalcRows><Item Caption="Материал" Units="шт" Value="16" ExternalLink="grand://File/work/demo.xml?ID=2" LinkedPosNumber="2"/></CalcRows></Quantity>
<PriceCurr MT="2,50"/></Position>
<Position Number="3" SysID="12" Code="14-1" Caption="Погрузка" Vr2001="11411" Units="т">
<Quantity Fx="=1" Result="1"><CalcRows><Item Caption="Погрузка" Units="т" Value="1" ExternalLink="grand://File/work/demo.xml?ID=3" LinkedPosNumber="3"/></CalcRows></Quantity>
<PriceCurr MT="2,005"/></Position>
</Chapter></Chapters></Document>"""


class ExportTest(unittest.TestCase):
    def setUp(self):
        self.xml = ET.fromstring(XML)
        for node in self.xml.iter():
            if node.tag in ("FRSN_Info", "Overhd_Info", "Profit_Info", "Index_Info"):
                node.attrib.update(
                    BaseName="Тест",
                    BaseType="GSN",
                    RegDate="01.01.2026",
                    RegNumber="1",
                    OrderDetails="Тест",
                )
        self.rows = self.xml.findall("Chapters/Chapter/Position")

    def test_totals_and_links(self):
        root = convert(self.xml, PROFILE)
        self.assertEqual(root.findtext("Num"), "10")
        self.assertEqual(root.findtext("Object/Num"), "20")
        self.assertEqual(root.findtext("Object/Estimate/Num"), "30")
        self.assertEqual(root.findtext(".//Cost/QuantityFormula"), "16 / 100")
        self.assertEqual(root.findtext(".//Cost/Quantity"), "0.16")
        self.assertEqual(root.findtext(".//Overheads/PriceCur"), "40")
        self.assertEqual(root.findtext(".//Profits/PriceCur"), "20")
        self.assertEqual(root.findtext(".//EstimatePrice/Total"), "182.01")
        self.assertEqual(root.findtext(".//LinkResource/IDResourceLink"), "1")
        self.assertEqual(root.findtext(".//QTF/FileNameQTF"), "demo.gge")
        self.assertEqual([q.text for q in root.iter("NumQTF")], ["1", "2", "3"])

    def test_reject_unsupported_data(self):
        for path, key, value in [
            ("Position", "Options", "Inactive"),
            ("Position", "Code", "OTHER"),
            ("Position/Quantity", "Result", "16"),
            ("Position[2]", "NotCountedResSysID", "999"),
            ("Position[2]", "SysID", "10"),
            ("Position/Quantity/CalcRows/Item", "ExternalLink", ""),
        ]:
            with self.subTest(key=key):
                doc = deepcopy(self.xml)
                doc.find("Chapters/Chapter/" + path).set(key, value)
                with self.assertRaises(ValueError):
                    convert(doc, PROFILE)
        with self.assertRaises(ValueError):
            convert(self.xml, dict(PROFILE, zone="другая зона"))

    def test_link_count(self):
        rows = self.rows[0].find("Quantity/CalcRows")
        rows.append(deepcopy(rows[0]))
        with self.assertRaises(ValueError):
            convert(self.xml, PROFILE)
        rows.clear()
        with self.assertRaises(ValueError):
            convert(self.xml, PROFILE)

    def test_factor(self):
        self.rows[0].find("Quantity/CalcRows/Item").set("Value", "8")
        rule = {"1": {"code": self.rows[0].get("Code"), "vor": "1", "factor": "2"}}
        with self.assertRaises(ValueError):
            convert(self.xml, PROFILE)
        self.assertEqual(convert(self.xml, PROFILE, rule).findtext(".//Cost/Quantity"), "0.16")
        for key, bad in [("vor", "2"), ("factor", "3"), ("code", "OTHER")]:
            with self.assertRaises(ValueError):
                convert(self.xml, PROFILE, {"1": {**rule["1"], key: bad}})

    def test_split(self):
        material = self.rows[1]
        other = deepcopy(material)
        other.attrib.update(Number="4", SysID="13", NotCountedResSysID="10003")
        self.xml.find("Chapters/Chapter").append(other)
        resources = self.rows[0].find("Resources")
        resources.append(deepcopy(resources.find("Mat")))
        for row in (material, other):
            row.find("Quantity").attrib.update(Result="8", Fx="=8")
        rule = {"vor": "2", "code": "ФСБЦ-01", "factor": "split"}
        rules = {"2": rule, "4": rule}
        doc = convert(self.xml, PROFILE, rules)
        self.assertEqual([x.text for x in doc.iter("IDResourceLink")], ["1", "2"])
        other.set("NotCountedResSysID", "10002")
        with self.assertRaises(ValueError):
            convert(self.xml, PROFILE, rules)
        other.set("NotCountedResSysID", "10003")
        other.find("Quantity").attrib.update(Result="9", Fx="=9")
        with self.assertRaises(ValueError):
            convert(self.xml, PROFILE, rules)

    def test_machine_crew(self):
        self.xml.find(".//Vid_Rab").set("ID", "10085")
        self.rows[0].attrib.update(Code="ГЭСНр68-02-006-02", Vr2001="10085")
        resources = self.rows[0].find("Resources")
        resources[0] = ET.fromstring('<Tzm Quantity="6"/>')
        resources.append(
            ET.fromstring(
                '<Mch Quantity="3" Code="01" Caption="Машина" Units="маш.-ч"><PriceCurr Value="1"/><Tzm2022 Quantity="2" WorkClass="4" Price="10"/></Mch>'
            )
        )
        resources.append(
            ET.fromstring(
                '<Mch Quantity="1" Code="02" Caption="Оборудование" Units="маш.-ч"><PriceCurr Value="1"/></Mch>'
            )
        )
        root = convert(self.xml, PROFILE)
        self.assertEqual(root.findtext(".//Cost/Prefix"), "ГЭСНр")
        self.assertEqual(root.findtext(".//Machinist/Consumption"), "6")
        self.assertEqual(root.findtext(".//Machinist/ConsumptionTotal"), "0.96")
        resources[0].set("Quantity", "3")
        with self.assertRaises(ValueError):
            convert(self.xml, PROFILE)

    def test_reference(self):
        doc = convert(self.xml, PROFILE)
        ref = deepcopy(doc)
        ref.find("Meta/Soft/Name").text = "Другая программа"
        compare(doc, ref)
        ref.find(".//Transport/Consumption").text = "2"
        with self.assertRaises(ValueError):
            compare(doc, ref)

    def test_zip_vor(self):
        root = convert(self.xml, PROFILE)
        v = ET.fromstring(
            "<Construction><Meta><File><Version>3.01</Version></File></Meta></Construction>"
        )
        for row in self.rows:
            src = row.find("Quantity/CalcRows/Item")
            w = ET.SubElement(v, "Work")
            for name, key in [
                ("Num", "LinkedPosNumber"),
                ("Quantity", "Value"),
                ("Name", "Caption"),
                ("Unit", "Units"),
            ]:
                ET.SubElement(w, name).text = src.get(key)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "demo.zip"
            with ZipFile(path, "w") as archive:
                archive.writestr("folder/demo.gge", ET.tostring(v, encoding="utf-8"))
            check_vor(self.xml, root, path)
            root.find(".//QTF/NumQTF").text = "3"
            with self.assertRaises(ValueError):
                check_vor(self.xml, root, path)


if __name__ == "__main__":
    unittest.main()

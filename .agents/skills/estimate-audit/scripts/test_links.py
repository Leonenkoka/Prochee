import unittest
from links import ET, LS, VOR, audit


def sample():
    ls = ET.fromstring(f"""<Document DocumentType="{LS}">
    <Position Number="5"><Quantity><CalcRows>
    <Item ExternalLink="grand://File/%D0%92.gsfx?ID=P1" LinkedPosNumber="1"/>
    </CalcRows></Quantity></Position></Document>""")
    vor = ET.fromstring(f"""<Document DocumentType="{VOR}">
    <Position Identifier="P1" Number="1"/></Document>""")
    return [("LS.xml", ls), ("В.xml", vor)]


class Links(unittest.TestCase):
    def test_match(self):
        self.assertEqual(audit(sample())[0]["ok"], 1)

    def test_missing(self):
        self.assertIn("отсутствует", audit(sample()[:1])[1][0])

    def test_duplicate_file(self):
        self.assertIn("неоднозначное", audit(sample() + sample()[1:])[1][0])

    def test_wrong_number(self):
        docs = sample()
        docs[1][1][0].set("Number", "2")
        self.assertEqual(audit(docs)[0]["issues"], 1)

    def test_duplicate_id(self):
        docs = sample()
        docs[1][1].append(docs[1][1][0])
        self.assertEqual(audit(docs)[0]["issues"], 1)

    def test_two_links(self):
        docs = sample()
        rows = docs[0][1].find(".//CalcRows")
        ET.SubElement(rows, "Item", ExternalLink="grand://File/В.gsfx?ID=P2",
                      LinkedPosNumber="2")
        ET.SubElement(docs[1][1], "Position", Identifier="P2", Number="2")
        self.assertEqual(audit(docs)[0]["ok"], 2)

    def test_missing_attribute(self):
        docs = sample()
        del docs[0][1].find(".//Item").attrib["ExternalLink"]
        self.assertIn("неполная", audit(docs)[1][0])

    def test_empty(self):
        self.assertEqual(audit([])[0]["links"], 0)

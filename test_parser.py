import unittest
from address_parser import parse_street
class ParserTests(unittest.TestCase):
    def test_standard(self):
        p=parse_street('123 MAIN ST APT 4'); self.assertEqual((p['parsed_num'],p['street_parsed'],p['parsed_unit']),('123','MAIN','4'))
    def test_fraction(self): self.assertEqual(parse_street('123 1/2 MAIN ST')['parsed_num'],'123 1/2')
    def test_direction(self): self.assertEqual(parse_street('101 SOUTHWEST AVENUE')['street_parsed'],'SOUTHWEST')
    def test_attached(self): self.assertEqual(parse_street('5408MAYVIEWROAD')['parsed_num'],'5408')
    def test_blank(self): self.assertEqual(parse_street('')['street_parsed'],'')
    def test_pobox(self): self.assertEqual(parse_street('PO BOX 5774')['parsed_whole'],'PO BOX 5774')
    def test_rural(self): self.assertEqual(parse_street('RR 1 BOX 12')['parsed_whole'],'RR 1 BOX 12')
if __name__=='__main__': unittest.main()

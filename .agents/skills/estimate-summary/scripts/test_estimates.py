import unittest

from assemble import route
from control import D, rate, solve, r10


def setup_config():
    idx = dict(url='https://example.org/index',row='Test',index=10,date='2025-01-01')
    return dict(land=0,asof='2025-02-01',smr=idx,eq=dict(idx,index=5))


class Tests(unittest.TestCase):
    def test_groups(self):
        rows = [['A',2,'a','1'],['B',2,'a','2'],['C',2,'b','3'],['D',4,'a','4']]
        result = route(rows,list('ABCD'))
        self.assertEqual(result,[(2,'a',['A','B'],'ОСР'),(2,'b',['C'],'ЛСР'),(4,'a',['D'],'ЛСР')])

    def test_missing(self):
        with self.assertRaises(ValueError):
            route([['A',1,'a','x']],list('AB'))

    def test_repeat(self):
        with self.assertRaises(ValueError):
            route([['A',1,'a','x'],['A',2,'b','y']],['A'])

    def test_rounding(self):
        self.assertEqual(r10(15),20)
        self.assertEqual(r10(-15),-20)

    def test_late(self):
        cfg = setup_config()
        cfg['smr']['date'] = '2025-04-01'
        with self.assertRaises(ValueError):
            solve(10000000,10500000,0,cfg)
        cfg['replay'] = True
        self.assertTrue(solve(10000000,10500000,0,cfg)['warnings'])

    def test_no_equipment(self):
        cfg = setup_config()
        del cfg['eq']
        self.assertEqual(solve(10000000,10500000,0,cfg)['amount'],214000)

    def test_base(self):
        cfg = dict(setup_config(),land=1000000)
        v = solve(11000000,11500000,1000000,cfg)
        self.assertEqual(v['amount'],214000)
        self.assertEqual(v['millions'],D('1.1714'))

    def test_boundary(self):
        with self.assertRaises(ValueError):
            rate(D(30))
        self.assertEqual(rate(D('30.001')),D('1.93'))
        self.assertEqual(rate(D(1000)),D('1.07'))

    def test_changing_rate(self):
        v = solve(250000000,297000000,0,setup_config())
        self.assertEqual(v['pct'],D('1.93'))

    def test_unstable(self):
        with self.assertRaisesRegex(ValueError,'диапазон'):
            solve(250000000,295000000,0,setup_config())

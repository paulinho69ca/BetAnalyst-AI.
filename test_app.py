import unittest
from app import *

class Tests(unittest.TestCase):
    def test_symmetry(self):
        p=poisson(1.3,1.3)
        self.assertAlmostEqual(sum(p),1)
        self.assertAlmostEqual(p[0],p[2])

    def test_limits(self):
        self.assertEqual(top([]),[])
        self.assertEqual([x['ev'] for x in top([{},*({'ev':i} for i in range(6))])],[5,4,3])

    def test_replay(self):
        t=datetime(2026,12,10,12,tzinfo=TZ)
        def row(code,i):
            return dict(Div=code,HomeTeam='A',AwayTeam='B',day=t.date()-timedelta(days=i),Time='14:00',FTHG='4',FTAG='0',AvgH='1.50',AvgD='4',AvgA='6')
        hist={c:[row(c,i) for i in range(1,21)] for c in LEAGUES}
        games=[row(c,0) for c in LEAGUES]
        data=analyse(t,games,hist)
        self.assertEqual(len(data['picks']),3)
        self.assertEqual(data['stats']['n'],36)
        self.assertEqual(data['stats']['profit'],18)
        hist['P1'].append(dict(row('P1',-1),FTHG='0',FTAG='9'))
        self.assertEqual(data,analyse(t,games,hist))
        self.assertFalse(analyse(t+timedelta(hours=3),games,hist)['picks'])
        hist['P1']=[]
        self.assertFalse(analyse(t,games,hist)['picks'])
        self.assertFalse(analyse(t,[],hist)['feed'])

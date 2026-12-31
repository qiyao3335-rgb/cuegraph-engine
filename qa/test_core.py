"""Unit tests use in-memory fixtures. They never render a second sample."""
from fractions import Fraction
import unittest
import sys
from pathlib import Path
root=Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root/'src'))
from timeline import Scene,read,verify,Failure,merge,pairs

class Tests(unittest.TestCase):
    def setUp(self):
        self.doc=read(root/'example/scene.json')
        self.sc=Scene(self.doc)
        self.edit=read(root/'example/edit.json')

    def error(self,code,fn):
        with self.assertRaises(Failure) as ex:fn()
        self.assertEqual(ex.exception.record['code'],code)

    def test_graph(self):
        t,p=self.sc.apply(self.edit)
        self.assertEqual(len(p['changed']),10)
        self.assertEqual(t.path('rings'),['axe','fall','touch','rings'])
        self.assertEqual(t.at['touch'],Fraction('134.37'))
        self.assertEqual(t.at['rings'],Fraction('134.32'))
        self.assertEqual(t.at['rings']-t.at['touch'],Fraction('-0.05'))
        self.assertEqual(p['frame_ranges'],[[3131,3353]])
        self.assertEqual(p['sample_ranges'],[[6264480,6557760]])
        self.assertEqual(self.sc.doc,self.doc)

    def test_equivalent_times(self):
        for x in ('12f','1/2','24000samples','0.500s'):
            t,p=self.sc.apply(dict(self.edit,shift={'fall':x}))
            self.assertEqual(t.at['fall'],Fraction('130.93'))

    def test_conflict(self):
        self.error('CONFLICT',lambda:self.sc.apply(dict(self.edit,shift={'fall':'-1f'})))

    def test_lock(self):
        self.error('LOCKED',lambda:self.sc.apply(dict(self.edit,shift={'axe':'1f'})))

    def test_descendant_protected(self):
        self.doc['events']['rings']['locked']=True
        s=Scene(self.doc)
        self.error('LOCKED_DEPENDENT',lambda:s.apply(dict(self.edit,base=s.revision)))
        self.assertEqual(s.doc,self.doc)

    def test_stale(self):
        s,_=self.sc.apply(self.edit)
        self.error('STALE_REVISION',lambda:s.apply(self.edit))

    def test_cyclic(self):
        self.doc['events']['fall']['parent']='rings'
        self.error('CYCLE',lambda:Scene(self.doc))

    def test_unknown_parent(self):
        self.doc['events']['fall']['parent']='absent'
        self.error('MISSING_PARENT',lambda:Scene(self.doc))

    def test_overlap(self):
        self.error('AMBIGUOUS_MOVE',lambda:self.sc.apply(dict(self.edit,shift={'fall':'12f','rings':'1f'})))

    def test_overrun(self):
        self.error('OUT_OF_WINDOW',lambda:self.sc.apply(dict(self.edit,shift={'fall':'3s'})))

    def test_fractional_rate(self):
        s=Scene({'schema':1,'window':[0,2000],'fps':'30000/1001','hz':48000,'events':{
          'clock':{'kind':'event','at':'30000f'},'image':{'kind':'picture','parent':'clock','offset':0,'length':'1f'},
          'audio':{'kind':'sound','parent':'clock','offset':0,'length':'0.01'}}})
        self.assertEqual(s.at['clock'],Fraction(1001))
        self.error('OFF_GRID',lambda:s.apply({'base':s.revision,'shift':{'clock':'1f'}}))
        t,p=s.apply({'base':s.revision,'shift':{'clock':'5f'}})
        self.assertEqual(t.at['clock']-s.at['clock'],Fraction(8008,48000))
        self.assertEqual(p['frame_ranges'],[[30000,30001],[30005,30006]])

    def test_impacts(self):
        self.assertEqual(merge([[12,14],[4,6],[6,9],[5,7],[22,22]]),[[4,9],[12,14]])

    def test_no_rounding(self):
        for x in (0.5,True,'1/0','nan','',None):
            with self.assertRaises(Failure):self.sc.time(x)
        self.error('OFF_GRID',lambda:self.sc.apply(dict(self.edit,shift={'fall':'1/100s'})))

    def test_wrong_receipt(self):
        _,plan=self.sc.apply(self.edit)
        self.error('WRONG_EVIDENCE_REVISION',lambda:verify(plan,{'revision':'old'}))
        v=verify(plan,{'base':plan['base'],'revision':plan['revision'],'measured':{}})
        self.assertFalse(v['ok'])
        self.assertEqual(len(v['issues']),12)

    def test_duplicate_key(self):
        self.error('DUPLICATE_KEY',lambda:pairs([('rings',1),('rings',2)]))

    def test_mix_tail_budget(self):
        self.doc['mix_tail']='6s'
        s=Scene(self.doc)
        self.error('MIX_TAIL_TRUNCATED',lambda:s.apply(dict(self.edit,base=s.revision)))

    def test_evidence_guard(self):
        _,plan=self.sc.apply(self.edit)
        fake={'base':plan['base'],'revision':plan['revision'],
              'measured':{**{r['id']:r['ticks'] for r in plan['changed'] if 'ticks' in r},
              **dict.fromkeys(plan['locked'],0)}}
        self.assertTrue(verify(plan,fake)['ok'])
        fake['measured']['rings']=0
        self.assertEqual(verify(plan,fake)['issues'][0]['id'],'rings')
        fake['measured']['bank']=False
        self.assertEqual(len(verify(plan,fake)['issues']),2)
    
if __name__=='__main__':unittest.main(verbosity=2)

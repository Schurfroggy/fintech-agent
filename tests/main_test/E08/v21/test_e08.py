"""Offline counterfactual checks: only allowed evidence scope changes."""
import unittest
from e08_common import *
import e08_methods as m
import e08_budget as b
import e08_transport as t
import methods_v2 as v2

class E08Tests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.receipt=json.loads((HERE/'authorization.json').read_text())
  cls.events=t.history()
  cls.cases=rows(ROOT/json.loads((HERE/'active-run.json').read_text())['run_dir']/'cases.jsonl')
 def key(self):
  cid,arm=self.receipt['new_conditions_list'][0]
  return dict(experiment_id=EXPERIMENT,case_id=cid,arm_id=arm,attempt=1,run_id='fixture')
 def test_scope_and_budget(self):
  self.assertEqual(b.reservation_check(self.events,self.key(),100,1)['total_tokens'],3884)
  for key in [dict(self.key(),case_id='not-selected'),dict(self.key(),arm_id='E-F1'),dict(self.key(),attempt=2)]:
   with self.assertRaises(t.BudgetStop): b.reservation_check(self.events,key,100,1)
 def test_no_reuse_dispatch(self):
  c=next(c for c in self.cases if c['batch']==1)
  with self.assertRaises(t.BudgetStop):b.reservation_check(self.events,dict(self.key(),case_id=c['case_id'],arm_id='E-A1'),100,1)
 def test_input_and_step_limit(self):
  for count,step in [(3437,1),(100,4),(100,0)]:
   with self.assertRaises(t.BudgetStop):b.reservation_check(self.events,self.key(),count,step)
 def test_duplicate_and_unknown(self):
  key=self.key();e=dict(key,step=1,event_type='settled',usage={'total_tokens':10})
  with self.assertRaisesRegex(t.BudgetStop,'duplicate'):b.reservation_check(self.events+[e],key,100,1)
  e.update(event_type='usage_unknown',request_id='newunknown')
  with self.assertRaisesRegex(t.BudgetStop,'unresolved'):b.reservation_check(self.events+[e],key,100,2)
 def test_global_and_local_caps(self):
  key=self.key();e=dict(experiment_id='fixture',event_type='settled',usage={'total_tokens':1200000})
  with self.assertRaisesRegex(t.BudgetStop,'review'):b.reservation_check(self.events+[e],key,100,1)
  e['usage']['total_tokens']=20000000
  with self.assertRaisesRegex(t.BudgetStop,'hard'):b.reservation_check(self.events+[e],key,100,1)
 def test_identical_preview_only_allowed_ids_differ(self):
  for c in self.cases:
   v=json.loads((ROOT/c['visible_path']).read_text());a,ids=m.initial(v,'E-A1',c['kind']);f,ids2=m.initial(v,'E-F3',c['kind'])
   self.assertEqual(ids,ids2);self.assertEqual((a,ids),v2.initial(v,'E-A1',c['kind']))
   self.assertEqual(a[0],f[0]);self.assertEqual(a[-1]['content'].split('\nAllowed full-source IDs:')[0],f[-1]['content'].split('\nAllowed full-source IDs:')[0])
   reply=json.dumps({'request_ids':[ids[5]]})
   self.assertEqual(m.open_ids(reply,ids,[],'E-A1'),[ids[5]])
   with self.assertRaises(ValueError):m.open_ids(reply,ids,[],'E-F3')
   opened=ids[:2];reply=json.dumps({'request_ids':opened})
   a=m.next_messages(v,a,reply,opened,opened,c['kind'],ids,arm='E-A1',final=False)
   self.assertEqual(a,v2.next_messages(v,v2.initial(v,'E-A1',c['kind'])[0],reply,opened,opened,c['kind'],ids,False))
   f=m.next_messages(v,f,reply,opened,opened,c['kind'],ids,arm='E-F3',final=False)
   self.assertEqual(a[-1]['content'].split(' Alternatively return')[0],f[-1]['content'].split(' Alternatively return')[0])
   self.assertTrue(f[-1]['content'].endswith(', '.join(ids[2:5])+'.'))
 def test_ef3_scores_not_silently_dropped(self):
  score=candidate.score({'case_id':'fixture','arm_id':'E-F3','assessment':None,'tokens':0,'model_calls':0,'status':'failed'},{'kind':'numeric','label':'entailed'})
  g=next(g for g in aggregate([score]) if g['arm_id']=='E-F3' and g['kind']=='all' and g['metric']=='label_accuracy')
  self.assertEqual((g['numerator'],g['denominator']),(0,1))

if __name__=='__main__':unittest.main(verbosity=2)

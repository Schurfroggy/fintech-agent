"""40 new paired conditions, <=120 calls/466080 tokens; prior holds retained."""
from e08_common import *
from n01_online import BudgetStop
LIMITS={'E-A1':(3500,384,3),'E-F3':(3500,384,3)}

def reservation_check(events,key,count,step):
 receipt=json.loads((HERE/'authorization.json').read_text())
 if (key['experiment_id']!=EXPERIMENT or [key['case_id'],key['arm_id']] not in receipt['new_conditions_list'] or key['attempt']!=1):
  raise BudgetStop('scope_violation')
 cap,output,steps=LIMITS[key['arm_id']]
 if not 1<=step<=steps:raise BudgetStop('step_limit')
 if count+64>cap:raise BudgetStop('input_limit')
 # Reviewed historical failures stay fully reserved; no exemption for new failures.
 holds=receipt['reviewed_holds']
 actual=[e for e in events if e['event_type']!='settled']
 if sorted(actual,key=lambda e:e['request_id'])!=sorted(holds,key=lambda e:e['request_id']):raise BudgetStop('unresolved_ledger')
 if any(e.get('contract_violations') for e in events):raise BudgetStop('provider_contract_violation')
 own=[e for e in events if e['experiment_id']==EXPERIMENT]
 same=[e for e in own if e['case_id']==key['case_id'] and e['arm_id']==key['arm_id']]
 if sorted(e['step'] for e in same)!=list(range(1,step)) or any(e['run_id']!=key['run_id'] for e in same):raise BudgetStop('duplicate_step_or_case')
 if len(own)>=120:raise BudgetStop('experiment_request_limit')
 def charge(e):return e['usage']['total_tokens'] if e['event_type']=='settled' else e['reservation']['total_tokens']
 if sum(map(charge,own))+cap+output>466080:raise BudgetStop('experiment_token_limit')
 if len(events)>=CONFIG['budget_policy']['max_new_calls']:raise BudgetStop('global_request_limit')
 total=sum(map(charge,events))+cap+output
 if total>CONFIG['budget_policy']['hard_tokens']:raise BudgetStop('hard_token_limit')
 if total>=CONFIG['budget_policy']['review_tokens']:raise BudgetStop('review_threshold')
 return {'prompt_tokens':cap,'completion_tokens':output,'total_tokens':cap+output}

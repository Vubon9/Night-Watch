from __future__ import annotations
from dataclasses import dataclass, field
from datetime import datetime, date
from threading import RLock
from typing import Any
import re, unicodedata

EVENTS = {'LOGIN','DEVICE_CHANGE','SIM_SWAP','PASSWORD_RESET','BENEFICIARY_ADD','TRANSFER','MFS_CASHOUT','CARD_TXN','BILL_PAY','SALARY_CREDIT','REMITTANCE_IN','ANALYST_VERDICT','SESSION_START','RULES_UPDATE','SESSION_END'}
MONEY_OUT = {'TRANSFER','MFS_CASHOUT','CARD_TXN','BILL_PAY'}
MONEY_IN = {'SALARY_CREDIT','REMITTANCE_IN'}
MONEY = MONEY_OUT | MONEY_IN
REQUIRED = {
 'SESSION_START':['config'], 'RULES_UPDATE':['rules'], 'TRANSFER':['customer','account_id','amount','rail','device_id','geo','counterparty'],
 'MFS_CASHOUT':['customer','account_id','amount','agent_id','geo'], 'CARD_TXN':['customer','account_id','amount','card_id','merchant','entry_mode'],
 'BILL_PAY':['customer','account_id','amount','biller_category'], 'SALARY_CREDIT':['customer','account_id','amount','source'],
 'REMITTANCE_IN':['customer','account_id','amount','source_country'], 'LOGIN':['customer','device_id','geo','success'],
 'DEVICE_CHANGE':['customer','old_device_id','new_device_id'], 'SIM_SWAP':['customer'], 'PASSWORD_RESET':['customer','device_id','method'],
 'BENEFICIARY_ADD':['customer','beneficiary'], 'ANALYST_VERDICT':['ref_seq','verdict'], 'SESSION_END':[]}

def validate_event(e: dict) -> str | None:
    for k in ('session_id','seq','type','ts','received_at'):
        if k not in e or e[k] is None: return 'MISSING_FIELD'
    if not isinstance(e['session_id'],str) or not isinstance(e['seq'],int) or isinstance(e['seq'],bool) or e['seq']<1: return 'INVALID_FIELD'
    if e['type'] not in EVENTS: return 'UNKNOWN_TYPE'
    try:
        datetime.fromisoformat(e['ts']); datetime.fromisoformat(e['received_at'])
    except Exception: return 'INVALID_FIELD'
    for k in REQUIRED[e['type']]:
        if k not in e or e[k] is None: return 'MISSING_FIELD'
    if e['type'] in MONEY and (not isinstance(e.get('amount'),int) or isinstance(e.get('amount'),bool) or e['amount']<=0): return 'INVALID_FIELD'
    if e['type']=='TRANSFER' and e.get('rail') not in {'NPSB','BEFTN','RTGS','INTERNAL'}: return 'INVALID_FIELD'
    if e['type']=='CARD_TXN' and e.get('entry_mode') not in {'ONLINE','POS'}: return 'INVALID_FIELD'
    if e['type']=='LOGIN' and not isinstance(e.get('success'),bool): return 'INVALID_FIELD'
    if e['type']=='ANALYST_VERDICT' and e.get('verdict') not in {'FRAUD','LEGIT'}: return 'INVALID_FIELD'
    return None

def get_path(obj: dict, path: str):
    cur: Any = obj
    for part in path.split('.'):
        if not isinstance(cur,dict) or part not in cur: return None
        cur = cur[part]
    return cur

def compare(fact, op, value=None):
    if op == 'is_missing': return fact is None
    if fact is None: return False
    if op in ('eq','neq'):
        same = type(fact) is type(value) and fact == value
        return same if op=='eq' else (not same if type(fact) is type(value) else False)
    if op in ('gt','gte','lt','lte'):
        if type(fact) not in (int,float) or type(value) not in (int,float): return False
        return {'gt':fact>value,'gte':fact>=value,'lt':fact<value,'lte':fact<=value}[op]
    if op in ('in','not_in'):
        if not isinstance(value,list): return False
        found = any(type(fact) is type(v) and fact==v for v in value)
        return found if op=='in' else not found
    if op=='contains_any':
        if not isinstance(fact,str) or not isinstance(value,list) or not all(isinstance(v,str) for v in value): return False
        norm=lambda s: unicodedata.normalize('NFC',s).lower()
        return any(norm(v) in norm(fact) for v in value)
    return False

def evaluate(cond: dict, facts: dict) -> bool:
    if 'fact' in cond: return compare(facts.get(cond['fact']),cond.get('op'),cond.get('value'))
    if 'all' in cond: return all(evaluate(c,facts) for c in cond['all'])
    if 'any' in cond: return any(evaluate(c,facts) for c in cond['any'])
    if 'not' in cond: return not evaluate(cond['not'],facts)
    return False

@dataclass
class Night:
    accounts: dict[str,int]
    customer_accounts: dict[str,str]
    ruleset: dict
    hold_capacity: int
    history: list[dict] = field(default_factory=list)
    frozen: set[str] = field(default_factory=set)
    holds: dict[int,dict] = field(default_factory=dict)
    responses: dict[int,dict] = field(default_factory=dict)
    payloads: dict[int,dict] = field(default_factory=dict)
    max_seq: int = 1
    capacity_used: dict[str,int] = field(default_factory=dict)
    confirmed_fraud: set[str] = field(default_factory=set)
    beneficiary_added: dict[tuple[str,str],datetime] = field(default_factory=dict)
    lock: RLock = field(default_factory=RLock)

    @classmethod
    def from_start(cls,e):
        cfg=e['config']; ac={x['account_id']:x['balance'] for x in cfg.get('accounts',[])}
        ca={x['customer_id']:x['account_id'] for x in cfg.get('accounts',[])}
        return cls(ac,ca,cfg.get('rules',{}),cfg.get('hold_capacity_per_hour',0))
    def store(self,e,r): self.responses[e['seq']]=r; self.payloads[e['seq']]=e

def facts_for(n:Night,e:dict):
    facts={}
    def walk(prefix,obj):
        if isinstance(obj,dict):
            for k,v in obj.items(): walk(prefix+'.'+k if prefix else k,v)
        else: facts[prefix]=obj
    walk('event',e)
    typ=e['type']; acct=e.get('account_id'); cust=e.get('customer',{}); ts=datetime.fromisoformat(e['ts'])
    if typ in MONEY_OUT:
        facts['account.balance']=n.accounts.get(acct)
        facts['txn.hour']=ts.hour
        if 'geo' in e: facts['txn.geo_is_home']=e.get('geo')==cust.get('home_geo')
        facts['txn.amount_pct_of_monthly_avg']=e['amount']*100//max(1,cust.get('avg_monthly_out',0))
    if typ=='TRANSFER':
        cp=e.get('counterparty',{}); first=cp.get('first_seen')
        facts['counterparty.is_new']=first is None
        facts['counterparty.confirmed_fraud']=cp.get('account_id') in n.confirmed_fraud
        if first:
            try: facts['counterparty.first_seen_days']=(ts.date()-date.fromisoformat(first)).days
            except Exception: pass
        added=n.beneficiary_added.get((cust.get('id'),cp.get('account_id')))
        if added: facts['counterparty.mins_since_beneficiary_add']=int((ts-added).total_seconds()//60)
    # Feature calculations are centralized; unknown feature names intentionally remain missing.
    history=n.history
    for name in set(re.findall(r'\bf\.[A-Za-z0-9_]+',str(n.ruleset))):
        key=name[2:]
        facts[name]=feature_value(key,e,history)
    return facts

def feature_value(name,e,hist):
    typ=e.get('type'); ts=datetime.fromisoformat(e['ts']); acct=e.get('account_id'); cust=e.get('customer',{}).get('id'); card=e.get('card_id'); dev=e.get('device_id'); cp=e.get('counterparty',{}).get('account_id')
    # Generic feature patterns; all windows are defined in the official keyword table.
    m=re.fullmatch(r'out_count_(10|15|20|25|30)m',name) or re.fullmatch(r'out_cnt_60m',name)
    if m:
        w=int(m.group(1) or 60); return sum(1 for x in hist if x.get('type') in MONEY_OUT and x.get('account_id')==acct and 0 <= (ts-datetime.fromisoformat(x['ts'])).total_seconds() <= w*60)
    m=re.fullmatch(r'out_sum_(15|30|60|90)m',name)
    if m:
        w=int(m.group(1)); return sum(x['amount'] for x in hist if x.get('type') in MONEY_OUT and x.get('account_id')==acct and 'amount' in x and 0 <= (ts-datetime.fromisoformat(x['ts'])).total_seconds() <= w*60)
    if name=='out_sum_30m_inc':
        return sum(x['amount'] for x in hist+[e] if x.get('type') in MONEY_OUT and x.get('account_id')==acct and 'amount' in x and 0 <= (ts-datetime.fromisoformat(x['ts'])).total_seconds() <= 1800)
    m=re.fullmatch(r'failed_logins_(20|30|45|60)m',name)
    if m:
        w=int(m.group(1)); return sum(1 for x in hist if x.get('type')=='LOGIN' and x.get('customer',{}).get('id')==cust and x.get('success') is False and 0 <= (ts-datetime.fromisoformat(x['ts'])).total_seconds() <= w*60)
    if name=='failed_25m': return sum(1 for x in hist if x.get('type')=='LOGIN' and x.get('customer',{}).get('id')==cust and x.get('success') is False and 0 <= (ts-datetime.fromisoformat(x['ts'])).total_seconds() <= 1500)
    if name=='mins_since_sim_swap':
        past=[x for x in hist if x.get('type')=='SIM_SWAP' and x.get('customer',{}).get('id')==cust]
        return int((ts-max(datetime.fromisoformat(x['ts']) for x in past)).total_seconds()//60) if past else None
    if name=='mins_since_device_change':
        past=[x for x in hist if x.get('type')=='DEVICE_CHANGE' and x.get('customer',{}).get('id')==cust]
        return int((ts-max(datetime.fromisoformat(x['ts']) for x in past)).total_seconds()//60) if past else None
    if name=='mins_since_out':
        past=[x for x in hist if x.get('type') in MONEY_OUT and x.get('account_id')==acct]
        return int((ts-max(datetime.fromisoformat(x['ts']) for x in past)).total_seconds()//60) if past else None
    return None

def process_event(n:Night,e:dict):
    typ=e['type']
    ack={"decision":"ACK","reason_codes":["NONE"],"matched_rules":[],"actions":[]}
    if typ=='RULES_UPDATE': n.ruleset=e['rules']; return ack
    if typ=='SESSION_END': return ack
    if typ=='BENEFICIARY_ADD':
        b=e['beneficiary']; n.beneficiary_added[(e['customer']['id'],b['account_id'])]=datetime.fromisoformat(e['ts']); n.history.append(e); return ack
    if typ=='ANALYST_VERDICT':
        ref=e['ref_seq']; hold=n.holds.get(ref)
        if hold and not hold['resolved']:
            hold['resolved']=True; acct=hold['account_id']; amount=hold['amount']
            if e['verdict']=='FRAUD': n.accounts[acct]+=amount
            elif hold.get('internal_to'): n.accounts[hold['internal_to']]+=amount
        original=n.payloads.get(ref,{})
        if e['verdict']=='FRAUD' and original.get('type')=='TRANSFER': n.confirmed_fraud.add(original.get('counterparty',{}).get('account_id'))
        n.history.append(e); return ack
    if typ not in MONEY:
        n.history.append(e); return ack
    acct=e['account_id']; amount=e['amount']
    if typ in MONEY_IN:
        n.accounts[acct]=n.accounts.get(acct,0)+amount
        n.history.append(e)
        return {"decision":"APPROVE","reason_codes":["NONE"],"matched_rules":[],"actions":[],"balance_after":n.accounts[acct]}
    if acct in n.frozen:
        decision='DECLINE'; reasons=['ACCOUNT_FROZEN']; matched=[]; actions=[]
    elif n.accounts.get(acct,0)<amount:
        decision='DECLINE'; reasons=['INSUFFICIENT_FUNDS']; matched=[]; actions=[]
    else:
        facts=facts_for(n,e); rules=sorted((r for r in n.ruleset.get('rules',[]) if r.get('enabled')),key=lambda r:(r.get('priority',0),r.get('id','')))
        default=n.ruleset.get('default',{'decision':'APPROVE','reason':'NONE'}); decision=default.get('decision','APPROVE'); reason=default.get('reason','NONE'); matched=[]; freeze=False
        for rule in rules:
            compiled=rule.get('compiled')
            if compiled and evaluate(compiled.get('when',{}),facts):
                matched.append(rule['id']); then=compiled.get('then',{}); decision=then.get('decision',decision); reason=then.get('reason',reason); freeze=bool(then.get('freeze',False))
                if compiled.get('stop'): break
        reasons=[reason] if reason else ['NONE']; actions=[]
        if decision=='HOLD':
            hour=datetime.fromisoformat(e['ts']).strftime('%Y-%m-%dT%H')
            if n.capacity_used.get(hour,0)>=n.hold_capacity:
                decision='APPROVE'; reasons=['HOLD_CAPACITY_EXCEEDED']
            else: n.capacity_used[hour]=n.capacity_used.get(hour,0)+1
        if decision=='DECLINE' and freeze:
            n.frozen.add(acct); actions=[{"type":"FREEZE","account_id":acct}]
    if decision=='APPROVE': n.accounts[acct]-=amount
    elif decision=='HOLD':
        n.accounts[acct]-=amount
        n.holds[e['seq']]={'account_id':acct,'amount':amount,'resolved':False,'internal_to':e.get('counterparty',{}).get('account_id') if e.get('rail')=='INTERNAL' else None}
    n.history.append(e)
    response={"decision":decision,"reason_codes":reasons,"matched_rules":matched,"actions":actions,"balance_after":n.accounts[acct],"facts":facts if 'facts' in locals() else {},"explanation":f"{decision}: {', '.join(reasons)}"}
    return response

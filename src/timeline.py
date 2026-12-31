"""Fractional clocks, relative events, impact planning and observed-clock checks.
Standard library only. No knowledge of any specific drawing or audio backend.
All intervals are half-open. A frame is sampled at its start time.
"""
from __future__ import annotations
from fractions import Fraction as F
from pathlib import Path
from collections import defaultdict
import argparse, hashlib, json, sys, math, re

class Failure(ValueError):
    def __init__(self,code,**info):
        self.record={'ok':False,'code':code,**info}
        super().__init__(json.dumps(self.record,ensure_ascii=False))

def require(ok,code,**context):
    if not ok: raise Failure(code,**context)

def pairs(rows):
    d={}
    for k,v in rows:
        require(k not in d,'DUPLICATE_KEY',key=k)
        d[k]=v
    return d

def read(path):
    return json.loads(Path(path).read_text('utf-8-sig'),object_pairs_hook=pairs)

def exact(v):
    require(type(v) in (str,int) and len(str(v))<=48 and re.fullmatch(r'[+-]?(?:\d+(?:\.\d+)?|\d+/\d+)',str(v)),
            'EXACT_TIME_REQUIRED',value=str(v)[:60])
    try: return F(v)
    except (ValueError,ZeroDivisionError): raise Failure('INVALID_TIME',value=str(v))

def key(d):
    return hashlib.sha256(json.dumps(d,sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()).hexdigest()

def text(v):
    # Never pass rounded seconds back to the solver.
    return str(v)

def merge(spans):
    result=[]
    for lo,hi in sorted(spans):
        if lo>=hi: continue
        if result and result[-1][1]>=lo:result[-1][1]=max(result[-1][1],hi)
        else:result.append([lo,hi])
    return result

def exact_ticks(t,rate,name):
    v=t*rate
    require(v.denominator==1,'OFF_GRID',id=name,units=str(v),rate=str(rate))
    return int(v)

def copy_scene(doc):
    """All nested leaf fields have already been validated as scalars."""
    result=dict(doc,window=list(doc['window']),
                events={name:e.copy() for name,e in doc['events'].items()})
    if 'limits' in doc:
        result['limits']=[r.copy() for r in doc['limits']]
    return result

class Scene:
    def __init__(self,doc):
        require(isinstance(doc,dict) and type(doc.get('schema')) is int and doc['schema']==1,'SCHEMA')
        require(set(doc)<={'schema','fps','hz','window','events','limits','title','mix_tail'},'UNKNOWN_SCENE_FIELD')
        require({'fps','hz','window','events'} <= set(doc),'SCENE_FIELDS')
        require(isinstance(doc.get('title',''),str),'TITLE')
        require(type(doc['window']) is list and len(doc['window'])==2,'WINDOW')
        self.fps=exact(doc['fps'])
        self.hz=exact(doc['hz'])
        require(self.fps>0 and self.hz>0 and self.hz.denominator==1,'RATE')
        self.lo,self.hi=map(self.time,doc['window'])
        require(self.hi>self.lo,'WINDOW')
        self.tail=self.time(doc.get('mix_tail',0))
        require(self.tail>=0,'TAIL')
        events=doc['events']
        require(isinstance(events,dict) and 0<len(events)<=50000,'EVENTS')
        self.parent={}
        self._children=defaultdict(list)
        self._order={name:i for i,name in enumerate(events)}
        self._rules=defaultdict(list)
        self.at={}
        for name,e in events.items():
            require(isinstance(e,dict) and isinstance(name,str) and 0<len(name)<=96 and set(e)<={'at','parent','offset','length','kind','locked','label'},'EVENT_FIELDS',id=name)
            require(e.get('kind') in ('event','picture','sound','guard'),'KIND',id=name)
            require(isinstance(e.get('label',''),str),'LABEL',id=name)
            require(type(e.get('locked',False)) is bool,'LOCK_TYPE',id=name)
            require(('at' in e) != ('parent' in e) and ('offset' in e)==('parent' in e),'ANCHOR',id=name)
            if 'parent' in e:
                p=e['parent']
                require(isinstance(p,str) and p in events,'MISSING_PARENT',id=name,parent=p)
                self.parent[name]=p
                self._children[p].append(name)
        # Walk each chain once. Parents may appear after children in the document.
        for name in events:
            node=name
            chain=[];visited=set()
            while node not in self.at:
                require(node not in visited,'CYCLE',chain=chain+[node])
                chain.append(node);visited.add(node)
                if node not in self.parent: break
                node=self.parent[node]
            for n in reversed(chain):
                e=events[n]
                self.at[n]=self.at[e['parent']]+self.time(e['offset']) if n in self.parent else self.time(e['at'])
        self.end={}
        for n,e in events.items():
            span=self.time(e.get('length',0))
            require(span>=0 and (span>0 or e['kind']=='event'),'SPAN',id=n)
            self.end[n]=self.at[n]+span
            require(self.lo<=self.at[n]<self.hi and self.end[n]<=self.hi,'OUT_OF_WINDOW',id=n,start=text(self.at[n]),end=text(self.end[n]))
        require(isinstance(doc.get('limits',[]),list),'LIMIT_FIELDS')
        for i,rule in enumerate(doc.get('limits',[])):
            require(isinstance(rule,dict) and {'left','right'}<=set(rule)<={'left','right','min','max'} and ('min' in rule or 'max' in rule),'LIMIT_FIELDS')
            a,b=rule['left'],rule['right']
            require(isinstance(a,str) and isinstance(b,str) and a in events and b in events,'MISSING_LIMIT_EVENT',ids=[a,b])
            self._rules[a].append(i)
            self._rules[b].append(i)
            self._check_limit(rule)
        self.doc=copy_scene(doc)
        self.events=self.doc['events']
        self.revision=key(self.doc)

    def _check_limit(self,rule):
        a,b=rule['left'],rule['right']
        gap=self.at[b]-self.at[a]
        if ('min' in rule and gap<self.time(rule['min'])) or ('max' in rule and gap>self.time(rule['max'])):
            raise Failure('CONFLICT',left=a,right=b,gap=str(gap),rule=rule)

    def time(self,v):
        if isinstance(v,str):
            if v.endswith('samples'): return exact(v[:-7])/self.hz
            if v.endswith('ms'): return exact(v[:-2])/1000
            if v.endswith('f'): return exact(v[:-1])/self.fps
            if v.endswith('s'): return exact(v[:-1])
        return exact(v)

    def path(self,n):
        require(isinstance(n,str) and n in self.events,'UNKNOWN_EVENT',id=n)
        route=[n]
        while route[-1] in self.parent: route.append(self.parent[route[-1]])
        return route[::-1]

    def describe(self,n):
        route=self.path(n)
        return {'id':n,'label':self.events[n].get('label',n),'kind':self.events[n]['kind'],
                'path':route,'at':text(self.at[n]),'seconds':float(self.at[n]),'end':text(self.end[n]),
                'first_frame':math.ceil(self.at[n]*self.fps),'first_sample':math.ceil(self.at[n]*self.hz),
                'locked':self.events[n].get('locked',False)}

    def descendants(self,n):
        """Depth-first, including n. Traverses each edge once even in a long chain."""
        require(isinstance(n,str) and n in self.events,'UNKNOWN_EVENT',id=n)
        stack=[n]
        while stack:
            name=stack.pop()
            yield name
            stack.extend(reversed(self._children.get(name,())))

    def affected(self,shift):
        causes={}
        for root in shift:
            require(isinstance(root,str) and root in self.events,'UNKNOWN_EVENT',id=root)
            require(not self.events[root].get('locked'),'LOCKED',id=root)
            for n in self.descendants(root):
                if n!=root and n in shift:
                    raise Failure('AMBIGUOUS_MOVE',path=self.path(n))
                if self.events[n].get('locked'):
                    raise Failure('LOCKED_DEPENDENT',id=n,path=self.path(n))
                causes[n]=root
        return causes

    def apply(self,patch):
        require(isinstance(patch,dict) and set(patch)=={'base','shift'},'PATCH_FIELDS')
        require(patch['base']==self.revision,'STALE_REVISION',current=self.revision)
        shift=patch['shift']
        require(isinstance(shift,dict) and len(shift)>0,'EMPTY_EDIT')
        causes=self.affected(shift)
        deltas={n:self.time(v) for n,v in shift.items()}
        # Topology is invariant under a translation. Share only private indexes.
        other=object.__new__(Scene)
        other.__dict__=self.__dict__.copy()
        other.doc=nxt=copy_scene(self.doc)
        other.events=nxt['events']
        other.parent=self.parent.copy()
        other.at=self.at.copy()
        other.end=self.end.copy()
        for n,delta in deltas.items():
            field='offset' if n in self.parent else 'at'
            e=nxt['events'][n]
            require(delta!=0,'ZERO_MOVE',id=n)
            e[field]=text(self.time(e[field])+delta)
            # Never serialize a value the loader would refuse on the next edit.
            exact(e[field])
        touched_rules=set()
        for n,root in causes.items():
            other.at[n]+=deltas[root]
            other.end[n]+=deltas[root]
            if not (self.lo<=other.at[n]<self.hi and other.end[n]<=self.hi):
                raise Failure('OUT_OF_WINDOW',id=n,start=text(other.at[n]),end=text(other.end[n]))
            touched_rules.update(self._rules.get(n,()))
        for i in sorted(touched_rules):
            other._check_limit(nxt['limits'][i])
        other.revision=key(nxt)
        return other,self.impact(other,causes,deltas)

    def impact(self,other,causes,deltas=None):
        """Build a media ledger for an already validated target scene."""
        changed=[]; spans={'picture':[],'sound':[]}
        for n in sorted(causes,key=self._order.__getitem__):
            e=self.events[n]
            change=deltas[causes[n]] if deltas is not None else other.at[n]-self.at[n]
            k=e['kind']
            row={'id':n,'kind':k,'cause':causes[n],
                 'from_s':float(self.at[n]),'to_s':float(other.at[n]),'delta_s':text(change)}
            if k in spans:
                rate=self.fps if k=='picture' else self.hz
                row['ticks']=exact_ticks(change,rate,n)
                for s in [self,other]:
                    lo,hi=math.ceil(s.at[n]*rate),math.ceil(s.end[n]*rate)
                    if lo==hi:
                        row['unsampled']=True
                    else:
                        spans[k].append([lo,hi])
            changed.append(row)
        wet=[[a,b+math.ceil(self.tail*self.hz)] for a,b in spans['sound']]
        require(all(b<=math.ceil(self.hi*self.hz) for _,b in wet),'MIX_TAIL_TRUNCATED')
        plan={'ok':True,'base':self.revision,'revision':other.revision,'changed':changed,
              'locked':[n for n,e in self.events.items() if e.get('locked')],
              'frame_ranges':merge(spans['picture']),'dry_sample_ranges':merge(spans['sound']),
              'sample_ranges':merge(wet)}
        return plan

def verify(plan,receipt,events=None,complete=False):
    """Verify required offsets and reject any reported unintended motion.

    A complete gate also requires zero observations for unchanged picture
    and sound events. Abstract event anchors have no intrinsic sample unit.
    """
    require(isinstance(receipt,dict),'INVALID_EVIDENCE')
    require(receipt.get('revision')==plan['revision'] and receipt.get('base')==plan['base'],'WRONG_EVIDENCE_REVISION')
    require(isinstance(receipt.get('measured'),dict),'INVALID_OBSERVATIONS')
    measurements=receipt['measured']
    issues=[]
    for row in plan['changed']:
        if row.get('unsampled'):
            issues.append({'id':row['id'],'code':'UNSAMPLED_EVENT'})
    expected={r['id']:r['ticks'] for r in plan['changed'] if 'ticks' in r}
    require(bool(expected),'NO_OBSERVABLE_CHANGE')
    expected.update({n:0 for n in plan['locked']})
    if complete:
        require(events is not None,'EVENTS_REQUIRED')
        for n,e in events.items():
            if e['kind'] in ('picture','sound','guard'):
                expected.setdefault(n,0)
    for n in measurements:
        if n not in expected:
            if events is None or n not in events or events[n]['kind']=='event':
                issues.append({'id':n,'code':'UNEXPECTED_OBSERVATION'})
            else:
                expected[n]=0
    for name,v in expected.items():
        w=measurements.get(name)
        if type(w)!=int or w!=v:
            issues.append({'id':name,'expected_ticks':v,'observed_ticks':w,
                           'code':'MISSING_OBSERVATION' if w is None else 'MISMATCH'})
    return {'ok':not issues,'revision':plan['revision'],'checked':len(expected),'issues':issues}

def main():
    p=argparse.ArgumentParser()
    p.add_argument('command',choices=['inspect','query','plan','commit','check'])
    p.add_argument('scene')
    p.add_argument('input',nargs='?')
    p.add_argument('--out')
    p.add_argument('--evidence')
    args=p.parse_args()
    sc=Scene(read(args.scene))
    if args.command=='inspect':
        return {'ok':True,'revision':sc.revision,'events':[sc.describe(n) for n in sc.events]}
    if args.command=='query':return {'ok':True,'revision':sc.revision,'event':sc.describe(args.input)}
    require(args.input,'PATCH_REQUIRED')
    nxt,plan=sc.apply(read(args.input))
    if args.command=='commit':
        require(args.out,'DESTINATION_REQUIRED')
        with open(args.out,'x',encoding='utf8') as out:
            json.dump(nxt.doc,out,ensure_ascii=False,indent=2)
    if args.command=='check':
        require(args.evidence,'EVIDENCE_REQUIRED')
        return verify(plan,read(args.evidence),sc.events)
    return plan

if __name__=='__main__':
    sys.stdout.reconfigure(encoding='utf8')
    try:result=main()
    except Failure as exc:result=exc.record
    except (ValueError,OSError,TypeError,KeyError,AttributeError) as exc:
        result={'ok':False,'code':'INPUT','reason':str(exc)}
    print(json.dumps(result,ensure_ascii=False,allow_nan=False))
    sys.exit(0 if result['ok'] else 2)

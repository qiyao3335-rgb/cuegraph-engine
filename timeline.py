"""Fractional clocks, relative events, impact planning and observed-clock checks.
Standard library only. No knowledge of any specific drawing or audio backend.
All intervals are half-open. A frame is sampled at its start time.
"""
from __future__ import annotations
from fractions import Fraction as F
from pathlib import Path
from copy import deepcopy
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

class Scene:
    def __init__(self,doc):
        require(isinstance(doc,dict) and doc.get('schema')==1,'SCHEMA')
        require(set(doc)<={'schema','fps','hz','window','events','limits','title','mix_tail'},'UNKNOWN_SCENE_FIELD')
        self.doc=deepcopy(doc)
        self.revision=key(self.doc)
        self.fps=exact(doc['fps'])
        self.hz=exact(doc['hz'])
        require(self.fps>0 and self.hz>0 and self.hz.denominator==1,'RATE')
        self.lo,self.hi=map(self.time,doc['window'])
        require(self.hi>self.lo,'WINDOW')
        self.tail=self.time(doc.get('mix_tail',0))
        require(self.tail>=0,'TAIL')
        self.events=events=self.doc['events']
        require(isinstance(events,dict) and 0<len(events)<=50000,'EVENTS')
        self.parent={}
        self.at={}
        for name,e in events.items():
            require(isinstance(e,dict) and len(name)<=96 and name and set(e)<={'at','parent','offset','length','kind','locked','label'},'EVENT_FIELDS',id=name)
            require(e['kind'] in ('event','picture','sound','guard'),'KIND',id=name)
            require(type(e.get('locked',False)) is bool,'LOCK_TYPE',id=name)
            require(('at' in e) != ('parent' in e) and ('offset' in e)==('parent' in e),'ANCHOR',id=name)
            if 'parent' in e:
                p=e['parent']
                require(isinstance(p,str) and p in events,'MISSING_PARENT',id=name,parent=p)
                self.parent[name]=p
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
        for rule in doc.get('limits',[]):
            require(set(rule)<={'left','right','min','max'} and ('min' in rule or 'max' in rule),'LIMIT_FIELDS')
            a,b=rule['left'],rule['right']
            require(a in events and b in events,'MISSING_LIMIT_EVENT',ids=[a,b])
            gap=self.at[b]-self.at[a]
            if ('min' in rule and gap<self.time(rule['min'])) or ('max' in rule and gap>self.time(rule['max'])):
                raise Failure('CONFLICT',left=a,right=b,gap=str(gap),rule=rule)

    def time(self,v):
        if isinstance(v,str):
            if v.endswith('samples'): return exact(v[:-7])/self.hz
            if v.endswith('f'): return exact(v[:-1])/self.fps
            if v.endswith('s'): return exact(v[:-1])
        return exact(v)

    def path(self,n):
        require(n in self.events,'UNKNOWN_EVENT',id=n)
        route=[n]
        while route[-1] in self.parent: route.append(self.parent[route[-1]])
        return route[::-1]

    def describe(self,n):
        route=self.path(n)
        return {'id':n,'label':self.events[n].get('label',n),'kind':self.events[n]['kind'],
                'path':route,'at':text(self.at[n]),'seconds':float(self.at[n]),'end':text(self.end[n]),
                'first_frame':math.ceil(self.at[n]*self.fps),'first_sample':math.ceil(self.at[n]*self.hz),
                'locked':self.events[n].get('locked',False)}

    def apply(self,patch):
        require(isinstance(patch,dict) and set(patch)=={'base','shift'},'PATCH_FIELDS')
        require(patch['base']==self.revision,'STALE_REVISION',current=self.revision)
        shift=patch['shift']
        require(isinstance(shift,dict) and len(shift)>0,'EMPTY_EDIT')
        nxt=deepcopy(self.doc)
        for n,v in shift.items():
            route=self.path(n)
            require(not set(route[:-1]).intersection(shift),'AMBIGUOUS_MOVE',path=route)
            require(not self.events[n].get('locked'),'LOCKED',id=n)
            field='offset' if n in self.parent else 'at'
            e=nxt['events'][n]
            delta=self.time(v)
            require(delta!=0,'ZERO_MOVE',id=n)
            e[field]=text(self.time(e[field])+delta)
        # Recompute before committing. Locked descendants must remain fixed too.
        other=Scene(nxt)
        changed=[]; spans={'picture':[],'sound':[]}
        for n,e in self.events.items():
            change=other.at[n]-self.at[n]
            if not change:continue
            require(not e.get('locked'),'LOCKED_DEPENDENT',id=n,path=self.path(n))
            k=e['kind']
            row={'id':n,'kind':k,'cause':next(x for x in self.path(n) if x in shift),
                 'from_s':float(self.at[n]),'to_s':float(other.at[n]),'delta_s':text(change)}
            if k in spans:
                rate=self.fps if k=='picture' else self.hz
                row['ticks']=exact_ticks(change,rate,n)
                for s in [self,other]:
                    spans[k].append([math.ceil(s.at[n]*rate),math.ceil(s.end[n]*rate)])
            changed.append(row)
        wet=[[a,b+math.ceil(self.tail*self.hz)] for a,b in spans['sound']]
        require(all(b<=math.ceil(self.hi*self.hz) for _,b in wet),'MIX_TAIL_TRUNCATED')
        plan={'ok':True,'base':self.revision,'revision':other.revision,'changed':changed,
              'locked':[n for n,e in self.events.items() if e.get('locked')],
              'frame_ranges':merge(spans['picture']),'dry_sample_ranges':merge(spans['sound']),
              'sample_ranges':merge(wet)}
        return other,plan

def verify(plan,receipt):
    """An adapter measures offsets on signals. Missing evidence never passes."""
    require(receipt.get('revision')==plan['revision'] and receipt.get('base')==plan['base'],'WRONG_EVIDENCE_REVISION')
    measurements=receipt['measured']
    issues=[]
    expected={r['id']:r['ticks'] for r in plan['changed'] if 'ticks' in r}
    expected.update({n:0 for n in plan['locked']})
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
        return verify(plan,read(args.evidence))
    return plan

if __name__=='__main__':
    sys.stdout.reconfigure(encoding='utf8')
    try:result=main()
    except Failure as exc:result=exc.record
    except (ValueError,OSError,TypeError,KeyError,AttributeError) as exc:
        result={'ok':False,'code':'INPUT','reason':str(exc)}
    print(json.dumps(result,ensure_ascii=False,allow_nan=False))
    sys.exit(0 if result['ok'] else 2)

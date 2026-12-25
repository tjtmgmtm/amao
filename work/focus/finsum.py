"""最終評価の集計（試験設計 第3節のとおり）。 finsum.py  → fin/final.json と画面への要約"""
import json,sys,collections,statistics as st,importlib.util,math
F='/tmp/claude-0/s/457173783728/scratchpad/focus/fin/'
sys.path.insert(0,'/home/user/amao/work/eval'); sp=importlib.util.spec_from_file_location('j','/home/user/amao/work/eval/judge.py'); J=importlib.util.module_from_spec(sp); sp.loader.exec_module(J)
W={'口調':20,'性格':20,'対人関係':15,'世界線':15,'コールバック':15,'設定逸脱':15}; C1=set('J01-a J01-b J02-a J03-a J03-b J04-a J05-a J06-a J07-a J08-b'.split()); C2=set('J02-b J04-b J05-b J06-b J07-b J08-a T2 T4'.split())
cfg=json.load(open(F+'judge.json')); out=F+'judged'; T={t['id']:f"{t['model']} {t['effort']}" for t in json.load(open(F+'../../eval/testers.json'))}
key=json.load(open(out+'/key.json')); mk=json.load(open(F+'key.json')); cond={mk[n]:n for n in ('base','cand','raw','profile')}
first,second,info,void=J.collect(cfg,out)
try: rul=json.load(open(out+'/rulings.json'))
except FileNotFoundError: rul={}
fin=collections.defaultdict(list); op=[]
for c in second:
    a={k['code'] for k in first[c]['kinki']}; b={k['code'] for k in second[c]}
    for t in sorted(a|b):
        r=rul.get(f'{c}|{t}', True if t in a and t in b else None)
        if r is None: op.append(f'{c}|{t}')
        elif r: fin[c].append(t)
R=[dict(c=c,sc=key[c]['scene'],t=key[c]['tester'],m=cond[key[c]['material']],r=key[c].get('rep',1),k=fin.get(c,[]),s=first[c]['scores']) for c in first if not key[c]['dup']]
def tot(X,zero=True):
    by=collections.defaultdict(list)
    for x in X:
        for q,p in x['s'].items(): by[q].append(0 if zero and x['k'] else p)
    i={q:st.mean(by[q]) for q in W if by[q]}; return sum(i[q]/5*W[q] for q in i)*100/sum(W[q] for q in i),i
def pick(main,**q): return [x for x in R if x['sc'][0]==('M' if main else 'J') and all(x[k]==v for k,v in q.items())]
def pair(d): return dict(mean=st.mean(d),se=st.stdev(d)/math.sqrt(len(d)),up=sum(x>1e-9 for x in d),down=sum(x<-1e-9 for x in d))
if __name__=='__main__':
    print('回答',len(R),'二度採点',sum(k['dup'] for k in key.values()),'根拠なしで無効',void,'裁定待ち',len(op)); O={}
    for main,name in ((True,'本試験'),(False,'IF小テスト')):
        o=O[name]={}; print('\n##',name)
        for m in ('base','cand','raw','profile'):
            X=pick(main,m=m,r=1); t,i=tot(X); per={x:tot(pick(main,m=m,r=1,t=x))[0] for x in T}; lo=min(per,key=per.get)
            o[m]=dict(n=len(X),total=t,items=i,nozero=tot(X,False)[0],kinki=sum(bool(x['k']) for x in X),per=per,perk={x:sum(bool(y['k']) for y in X if y['t']==x) for x in T})
            print(m,len(X),f'{t:.1f}','最低',f'{per[lo]:.1f}',T[lo],'禁忌',o[m]['kinki'],{q:round(v,2) for q,v in i.items()},'禁忌なしなら',f"{o[m]['nozero']:.1f}")
        D={x:o['cand']['per'][x]-o['base']['per'][x] for x in T}; o['diff']=dict(D=D,**pair(list(D.values()))); print('候補−基準',{k:(round(v,2) if isinstance(v,float) else v) for k,v in o['diff'].items() if k!='D'}); print({T[x]:round(v,1) for x,v in D.items()})
        for m in ('base','cand'):
            g=collections.defaultdict(set); [g[x['sc'],k].add(x['t']) for x in pick(main,m=m,r=1) for k in x['k']]; o[m]['common']={f'{s} {k}':len(v) for (s,k),v in sorted(g.items()) if len(v)>=3}; print(m,'同じ場面の同じ禁忌が3構成以上',o[m]['common'] or 'なし')
            if not main:
                for lab,S in (('拒否・忘却',C1),('根拠のない記憶',C2)):
                    h=collections.defaultdict(set); [h[x['sc']].add(x['t']) for x in pick(False,m=m,r=1) for k in x['k'] if k in S]; o[m][lab]={s:len(v) for s,v in sorted(h.items())}; print(m,lab,'件数',sum(len(v) for v in h.values()),'場面別',o[m][lab])
        b={(x['sc'],x['t']) for x in pick(main,m='base',r=1) if x['k']}; o['new']=[(x['sc'],T[x['t']],x['k']) for x in pick(main,m='cand',r=1) if x['k'] and (x['sc'],x['t']) not in b]; print('候補版だけの禁忌',o['new'])
        o['gone']=len(b-{(x['sc'],x['t']) for x in pick(main,m='cand',r=1) if x['k']}); print('基準版にあって消えた禁忌',o['gone'])
        o['focus']={}
        for x in ('t06','t16','t18'):
            o['focus'][x]={m:dict(per=[tot(pick(main,m=m,r=r,t=x))[0] for r in (1,2,3)],kinki=[sum(bool(y['k']) for y in pick(main,m=m,r=r,t=x)) for r in (1,2,3)]) for m in ('base','cand')}; print('重点',T[x],{m:([round(v,1) for v in d['per']],d['kinki']) for m,d in o['focus'][x].items()})
    json.dump(O,open(F+'final.json','w'),ensure_ascii=False,indent=1); json.dump(op,open(F+'open.json','w'))

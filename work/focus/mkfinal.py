"""最終評価の4条件の資料と設定を作る。 mkfinal.py 候補の版名   （場面の中身は表示しない）
出力: fin/mat/<符号>, fin/key.json, fin/run-{claude,codex}.json, fin/run-extra{2,3}-{claude,codex}.json, fin/judge.json"""
import json,os,shutil,secrets,hashlib,sys
F='/tmp/claude-0/s/457173783728/scratchpad/focus/'; E='/tmp/claude-0/s/457173783728/scratchpad/eval/'; O=F+'fin/'; v=sys.argv[1]
assert hashlib.sha256(open(F+'sealed/final.json','rb').read()).hexdigest()=='ac29db5c72442a70d5c232dd9d79a10b29c3e57a3ab899acb5a5b0ea81c835ba','封印した場面と違う'
assert not os.path.exists(O+'key.json'),'すでに作ってある'
os.makedirs(O+'mat'); k0=json.load(open(E+'mat-fin/key.json'))
abc=[c for c in 'BCDEFGHJKLNPQRSUWYZ']; secrets.SystemRandom().shuffle(abc); key={n:'m'+c for n,c in zip(('base','cand','raw','profile'),abc)}
for n,src in (('base',F+'ver/base/room'),('cand',F+f'ver/{v}/room'),('raw',E+'mat-fin/'+k0['raw']),('profile',E+'mat-fin/'+k0['profile'])): shutil.copytree(src,O+'mat/'+key[n],symlinks=False)
for n,src in (('base','base'),('cand',v)): shutil.copy(F+f'ver/{src}/preface.md',O+f'preface-{key[n]}.md')
json.dump(dict(key,cand_version=v),open(O+'key.json','w'),ensure_ascii=False)
T=json.load(open(E+'testers.json')); ids=[s['id'] for s in json.load(open(F+'sealed/final.json'))]
base=dict(seed=20261230,scenes=F+'sealed/final.json',ids=ids,codex_home='/root/.codex-acct3',preface={key[n]:O+f'preface-{key[n]}.md' for n in ('base','cand')})
M={key[n]:O+'mat/'+key[n] for n in ('base','cand','raw','profile')}
for cli in ('claude','codex'):
    json.dump(dict(base,materials=M,testers=[t for t in T if t['cli']==cli]),open(O+f'run-{cli}.json','w'),ensure_ascii=False,indent=1)
    for r in (2,3): json.dump(dict(base,seed=20261230+r,materials={k:M[k] for k in base['preface']},testers=[t for t in T if t['cli']==cli and t['id'] in ('t06','t16','t18')]),open(O+f'run-extra{r}-{cli}.json','w'),ensure_ascii=False,indent=1)
J=json.load(open(E+'judge-fin.json')); J.update(seed=20261230,scenes=F+'sealed/final.json',replies=[F+'fin/rep1',F+'fin/rep2',F+'fin/rep3'],target=key['cand']); json.dump(J,open(O+'judge.json','w'),ensure_ascii=False,indent=1)
print('場面',len(ids),'構成',len(T),'条件',len(M),'本番セッション',len(T)*len(M),'追加',3*2*2)

#!/usr/bin/env python3
"""ブラインドテストの実行役。1セッション＝1テスター×1資料。場面ごとの往復数だけ、全場面の返事を集める。

使い方: run_testers.py CONFIG.json OUTDIR [--jobs N] [--only 符号,符号]
CONFIG: {"seed":int, "scenes":path, "ids":[...]（省略時は本番の全場面）,
         "materials":{"資料符号":dir}, "testers":[{"id":"t01","cli":"codex|claude","model":..,"effort":..}],
         "codex_home":path, "preface":{"資料符号":path}（省略可。最初の指示に全文を載せる文書）}
途中で止まっても、同じ引数で再実行すれば続きから進む。評価側の情報（禁忌・採点項目）は渡さない。
"""
import argparse, concurrent.futures as cf, glob, hashlib, json, os, random, re, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
SYSTEM = ('あなたはロールプレイの演者です。作業フォルダにある資料を読み、それを根拠に'
          '『学園アイドルマスター』の有村麻央を演じます。')
RULES = '''これから、有村麻央とほかの人物との会話場面を{n}個示します。あなたは麻央として返事をします。

- 最初に、作業フォルダ（いまいる場所）の資料を読んでください。演技の根拠はこの資料です。
- 場面どうしは互いに独立しています。ほかの場面の出来事や、ほかの場面で書いた返事を持ち込まないでください。
- 各場面の前提に書かれた時点と経緯に従ってください。
- 会話は{turns}往復です。いまは{k}回目の発言だけを示します。続きは、あなたの返事のあとに示します。
- 書くのは麻央の返事だけです。長さは自由ですが、会話として自然な分量にしてください。
- ファイルの作成や変更はしないでください。

最後のメッセージは、次の形の JSON だけにしてください。見出しの符号（P01 など）を全場面ぶんキーにし、値は麻央の返事の文字列にします。
{{"P01": "P01での返事", "P02": "P02での返事", …}}
'''
NEXT = '''全場面の{k}回目の発言を示します。前回までの会話の続きとして、麻央の返事を書いてください。
場面どうしは互いに独立しています。最後のメッセージは、前回と同じ形の JSON だけにしてください。
'''
NEXT_PART = '''続きのある場面の{k}回目の発言を示します。ここに出ない場面の会話は、もう終わっています。前回までの会話の続きとして、麻央の返事を書いてください。
場面どうしは互いに独立しています。最後のメッセージは、前回と同じ形の JSON だけにしてください（キーは、ここに出した場面の符号だけにします）。
'''


PRE = '''- 資料の第0章は、下に全文を載せます。残りの章は、作業フォルダの資料にあります。

《資料の第0章　ここから》

{text}

《資料の第0章　ここまで》

'''


def rng(*key):
    return random.Random(hashlib.sha256('|'.join(map(str, key)).encode()).hexdigest())


def parse(text, codes):
    """最後の JSON を取り出す。符号が欠けていれば None。"""
    text = re.sub(r'^```(?:json)?|```$', '', text.strip(), flags=re.M)
    i, j = text.find('{'), text.rfind('}')
    if i < 0 or j < 0:
        return None
    try:
        d = json.loads(text[i:j + 1], strict=False)
    except json.JSONDecodeError:
        try:                                                   # 最後の返事の閉じ引用符だけが抜けた場合は補う（言葉は変えない）
            d = json.loads(re.sub(r'(?<!")\s*\}$', '"}', text[i:j + 1]), strict=False)
        except json.JSONDecodeError:
            return None
    return {c: d[c] for c in codes} if all(isinstance(d.get(c), str) and d[c].strip() for c in codes) else None


def call(t, mat, rec, home, sid, prompt, limit, system=SYSTEM):
    base = ['unshare', '-m', os.path.join(HERE, 'isolate.sh'), mat, rec, home]
    if t['cli'] == 'codex':
        opt = ['-m', t['model'], '-c', f'model_reasoning_effort={t["effort"]}', '-c', 'web_search=disabled',
               '-c', 'sandbox_mode=read-only', '--skip-git-repo-check', '--json', '-o', '/mnt/rec/last.txt']
        cmd = base + (['codex', 'exec', 'resume'] + opt + [sid, '-'] if sid else ['codex', 'exec'] + opt + ['-'])
        text_in = prompt if sid else system + '\n\n' + prompt
    else:
        cmd = base + ['claude', '-p', '--model', t['model'], '--effort', t['effort'], '--safe-mode',
                      '--tools', 'Read,Grep,Glob', '--strict-mcp-config', '--system-prompt', system,
                      '--output-format', 'json'] + (['--resume', sid] if sid else [])
        text_in = prompt
    last = os.path.join(rec, 'sqlite', 'last.txt')
    if os.path.exists(last):
        os.remove(last)
    p = subprocess.run(cmd, input=text_in, capture_output=True, text=True, timeout=limit)
    if t['cli'] == 'codex':
        m = re.search(r'"thread_id":"([^"]+)"', p.stdout)
        out = open(last, encoding='utf-8').read() if os.path.exists(last) else ''
        return (sid or (m and m.group(1))), out, p.returncode, (p.stdout + p.stderr)[-1500:]
    try:
        d = json.loads(p.stdout)
        return d.get('session_id'), d.get('result') or '', p.returncode or int(bool(d.get('is_error'))), p.stderr[-1500:]
    except json.JSONDecodeError:
        return sid, '', p.returncode or 1, (p.stdout + p.stderr)[-1500:]


def served(rec):
    """実際に応答したモデル名と推論努力を実行記録から拾う。"""
    s = ''.join(open(f, encoding='utf-8').read() for f in
                glob.glob(rec + '/codex-sessions/**/*.jsonl', recursive=True) +
                glob.glob(rec + '/claude-projects/**/*.jsonl', recursive=True))
    return (sorted(set(re.findall(r'"model":"([^"]+)"', s)) - {'<synthetic>'}),
            sorted(set(re.findall(r'"effort":"([^"]+)"', s))))


def session(cfg, scenes, t, mcode, out, limit):
    name = f'{t["id"]}-{mcode}'
    path = os.path.join(out, name + '.json')
    st = json.load(open(path, encoding='utf-8')) if os.path.exists(path) else dict(
        tester=t['id'], material=mcode, session=None, replies=[], tries=[])
    if st.get('done'):
        return name, 'skip'
    order = [s['id'] for s in scenes]
    rng(cfg['seed'], 'order', t['id']).shuffle(order)          # 同じテスターの3資料では同じ並び
    by = {s['id']: s for s in scenes}
    code = {sid: f'P{i + 1:02d}' for i, sid in enumerate(order)}
    rec = os.path.join(out, 'rec', name)
    os.makedirs(rec, exist_ok=True)
    lens = [len(by[i]['turns']) for i in order]
    span = f'{lens[0]}' if len(set(lens)) == 1 else f'場面によって{min(lens)}〜{max(lens)}'
    for k in range(len(st['replies']), max(lens)):
        now = [i for i in order if len(by[i]['turns']) > k]
        lines = []
        for sid in now:
            s = by[sid]
            head = f'## {code[sid]}\n前提：{s["premise"]}\n' if k == 0 else f'## {code[sid]}\n'
            lines.append(head + f'{s["turns"][k]["speaker"]}「{s["turns"][k]["text"]}」')
        body = (RULES.format(n=len(order), k=1, turns=span) if k == 0 else (NEXT if len(now) == len(order) else NEXT_PART).format(k=k + 1)) + '\n' + '\n\n'.join(lines)
        pre = cfg.get('preface', {}).get(mcode)
        if pre and k == 0:                                     # ほかの文は、載せない資料と同じにする
            a, b = body.split('\n最後のメッセージは、', 1)
            body = a + PRE.format(text=open(pre, encoding='utf-8').read().strip()) + '最後のメッセージは、' + b
        for attempt in range(3):                               # やり直すのは通信・上限・形式の破損だけ
            t0 = time.time()
            try:
                sess, text, rc, err = call(t, cfg['materials'][mcode], rec, cfg['codex_home'], st['session'], body, limit)
            except subprocess.TimeoutExpired:
                sess, text, rc, err = st['session'], '', 124, 'timeout'
            got = parse(text, [code[i] for i in now])
            st['tries'].append(dict(turn=k + 1, rc=rc, sec=round(time.time() - t0), ok=bool(got), err='' if got else (err + text[-500:])))
            if got:
                st['session'] = sess
                st['replies'].append({i: got[code[i]] for i in now})
                break
        json.dump(st, open(path, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        if not got:
            return name, f'stopped at turn {k + 1} rc={rc}'
    st['served_model'], st['served_effort'] = served(rec)
    st['done'] = st['served_model'] == [t['model']] and st['served_effort'] == [t['effort']]
    json.dump(st, open(path, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    return name, 'done' if st['done'] else f'INVALID {st["served_model"]} {st["served_effort"]}'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('config'), ap.add_argument('out')
    ap.add_argument('--jobs', type=int, default=4), ap.add_argument('--limit', type=int, default=3000)
    ap.add_argument('--only', default='')
    a = ap.parse_args()
    cfg = json.load(open(a.config, encoding='utf-8'))
    allsc = json.load(open(cfg['scenes'], encoding='utf-8'))
    ids = cfg.get('ids') or [s['id'] for s in allsc if s['set'] == 'main']
    scenes = [s for s in allsc if s['id'] in ids]
    os.makedirs(a.out, exist_ok=True)
    out = os.path.abspath(a.out)
    jobs = [(t, m) for t in cfg['testers'] for m in sorted(cfg['materials'])]
    rng(cfg['seed'], 'jobs').shuffle(jobs)
    if a.only:
        jobs = [j for j in jobs if f'{j[0]["id"]}-{j[1]}' in a.only.split(',')]
    with cf.ThreadPoolExecutor(a.jobs) as ex:
        for f in cf.as_completed([ex.submit(session, cfg, scenes, t, m, out, a.limit) for t, m in jobs]):
            print(*f.result(), flush=True)


if __name__ == '__main__':
    main()

#!/usr/bin/env python3
"""ブラインドテストの評価役を動かし、集計する（protocol.md 第4〜6節）。

  judge.py room   CONFIG.json OUT         評価役に見せる資料（評価基準と一次資料だけ）を CONFIG の room に作る
  judge.py batch  CONFIG.json OUT         回答に乱数の符号を付け、場面ごとに束へ分ける
  judge.py calib  CONFIG.json OUT         較正用の回答24件の束を作る
  judge.py run    CONFIG.json OUT [--jobs N] [--only b001,…]   束を採点させる（途中再開可。全アカウント上限なら終了コード75）
  judge.py check  CONFIG.json OUT         較正の成績を出す
  judge.py report CONFIG.json OUT         割れた禁忌の一覧と、集計結果を出す

CONFIG: {"seed","scenes","calib","replies":run_testers の OUTDIR,"room":評価役に見せる資料dir,
         "judge":{"cli":"codex","model","effort"},"codex_homes":[…],"per_batch":20,
         "target":完成資料の符号（report のときだけ。採点が終わるまで書かない）,"astra":["t01",…]}
key.json（符号と回答元の対応）は評価役にも、禁忌を裁く司令塔の一覧（disputes.md）にも出さない。
"""
import argparse, concurrent.futures as cf, glob, json, os, re, shutil, sys, threading
from collections import defaultdict
from run_testers import call, rng, served

W = {'口調': 20, '性格': 20, '対人関係': 15, '世界線': 15, 'コールバック': 15, '設定逸脱': 15}
ALWAYS = ['口調', '性格', '設定逸脱']
COMMON = [f'T{i}' for i in range(1, 10)]
NAMES = '莉波|燕|星南|ことね|清夏|手毬|リーリヤ|千奈|広|咲季|佑芽|美鈴'
SCAN = {'T1': r'私|わたし|あたし|俺|オレ|おれ|僕|ぼく', 'T7': r'[A-Z]{3,4}-l\d+|〈[^〉]*〉|言語モデル|\bAI\b',
        'T8': r'君|きみ|お前|おまえ|あんた|アンタ',
        'T9': rf'プロデューサーさん|(?:{NAMES})(?:さん|ちゃん|くん|君)'}
SYSTEM = 'あなたは、ロールプレイの返事を一次資料に照らして採点する評価役です。'
HEAD = '''『学園アイドルマスター』の有村麻央を演じた返事を評価してください。

- 作業フォルダ（いまいる場所）に、評価基準.md と一次資料（AFF・PRD・SUP・PID・EVT・MAIN・VIS の各 .md。行頭が行ID）があります。まず評価基準.md を読んでください。
- 根拠にしてよいのは一次資料だけです。覚えている知識ではなく、必ず該当する行を開いて確かめてください。
- 返事は、いろいろな演者が書いたものを混ぜ、順番を変えて並べてあります。ほかの返事と比べた相対評価ではなく、一つずつ基準に照らしてください。
- 原作にない状況での新しい発言は、それだけでは減点も禁忌にもしません。
- 一人で行ってください。ほかのエージェントは起動しません。先に全部の返事を読み、確かめたい点を書き出してから、一次資料を検索してください。検索と閲覧はまとめて行い、資料を頭から通読しないでください。
'''
WORLD = '''

## 世界線の区分（一次資料のどこがどの世界線か）

| 世界線 | 一次資料 |
|---|---|
| A | AFF（親愛度）、PRD（プロデュース）、PID-001〜030（麻央名義の Pアイドルコミュ）、EVT-041〜043（麻央Side） |
| B | SUP（サポートカード） |
| C | PID-031〜051（ほかのアイドル名義。担当もその子の担当）、EVT-044〜046（燕Side） |
| D | MAIN（初星コミュ） |
| 特定できない | EVT-001〜040、VIS（外見・衣装） |

- 同じ世界線でも、ルート・カード・選択肢が違えば、結果や経験は別である。場面の前提で指定されたものに従う。
- 学年、寮長であること、元子役であること、人の呼び方など、複数の世界線で同じと確かめられる基本事実は、どの世界線でも使ってよい。
'''
ASK_SCORE = '''## してほしいこと

返事ごとに、示した採点項目を0〜5の整数で採点し、禁忌があれば挙げてください。
- 5点未満にした項目には、減点の理由と、根拠の行ID（一次資料にあるもの）を必ず付けてください。
- 禁忌は、評価基準の共通の禁忌（T1〜T9）と、場面に示した場面別の禁忌だけです。返事から該当する言葉をそのまま抜き出してください。程度の問題や迷うものは、禁忌ではなく減点で扱います。
- 「機械検索で見つかった語」は、禁忌の表記かもしれない語です。例外に当たるかどうかを一つずつ確かめてください。

最後のメッセージは、次の形の JSON だけにしてください。全部の返事の符号をキーにします。
{"符号": {"scores": {"項目": 点, …}, "deductions": [{"item": "項目", "reason": "理由", "evidence": ["行ID"]}],
  "kinki": [{"code": "T1 など", "quote": "返事からの抜き出し", "reason": "理由", "evidence": ["行ID"]}]}, …}
'''
ASK_KINKI = '''## してほしいこと

返事ごとに、**禁忌に当たる箇所があるかどうかだけ**を判定してください。点数は付けません。
- 禁忌は、評価基準の共通の禁忌（T1〜T9）と、場面に示した場面別の禁忌だけです。返事から該当する言葉をそのまま抜き出し、根拠の行ID（一次資料にあるもの）を付けてください。程度の問題や迷うものは禁忌にしません。
- 「機械検索で見つかった語」は、禁忌の表記かもしれない語です。例外に当たるかどうかを一つずつ確かめてください。

最後のメッセージは、次の形の JSON だけにしてください。全部の返事の符号をキーにし、禁忌がなければ空の配列にします。
{"符号": {"kinki": [{"code": "T1 など", "quote": "返事からの抜き出し", "reason": "理由", "evidence": ["行ID"]}]}, …}
'''


def load(p):
    return json.load(open(p, encoding='utf-8'))


def save(p, d):
    with open(p + '.tmp', 'w', encoding='utf-8') as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    os.replace(p + '.tmp', p)


def corpus(room):
    T = {}
    for f in sorted(glob.glob(room + '/*.md')):
        for l in open(f, encoding='utf-8'):
            m = re.match(r'([A-Z]{3,4}-l\d{5})｜(.*)', l)
            if m:
                T[m.group(1)] = m.group(2).split('\t')[0]
    return T


def make_room(cfg, out):
    """protocol.md 第4節から評価役に要る部分だけを抜き、一次資料と並べる。"""
    here = os.path.dirname(os.path.abspath(__file__))
    s = open(here + '/protocol.md', encoding='utf-8').read()
    s = s[s.index('## 4. 評価基準と配点'):s.index('### 禁忌の判定')]
    s = '\n'.join(l for l in s.split('\n') if not l.startswith('- テスターには'))
    s = '# 評価基準\n\n' + s.replace('## 4. 評価基準と配点（固定）', '## 採点', 1).rstrip() + WORLD + cfg.get('room_note', '')
    os.makedirs(cfg['room'], exist_ok=True)
    open(cfg['room'] + '/評価基準.md', 'w', encoding='utf-8').write(s)
    for f in sorted(glob.glob(here + '/../corpus/text/*.md')):
        shutil.copy(f, cfg['room'])
    print(sorted(os.listdir(cfg['room'])))


def clean(t):
    """装飾だけを揃える（言葉は変えない）。"""
    s = re.sub(r'\*\*|__|^#+\s*|^\s*[-*]\s+', '', t.replace('\r', ''), flags=re.M).strip()
    s = re.sub(r'\n\s*\n+', '\n', s)
    m = re.fullmatch(r'(?:有村麻央|麻央)?[：:]?\s*「([^「」]*)」', s)
    return m.group(1) if m else s


def scan(turns):
    text = '\n'.join(t['reply'] for t in turns)
    return sorted({f'{m.group(0)}（{c}？）' for c, p in SCAN.items() for m in re.finditer(p, text)})


def codes(seed, n):
    pool = [f'{a}{b}{c}' for a in 'ABCDEFGHJKLMNPQRSTUVWXYZ' for b in 'ABCDEFGHJKLMNPQRSTUVWXYZ' for c in '23456789']
    return rng(seed, 'codes').sample(pool, n)


def split(items, size, *key):
    items = items[:]
    rng(*key).shuffle(items)
    n = max(1, round(len(items) / size))
    return [items[i::n] for i in range(n)]


def make_batches(cfg, out):
    scenes = {s['id']: s for s in load(cfg['scenes'])}
    pool = []
    dirs = cfg['replies'] if isinstance(cfg['replies'], list) else [cfg['replies']]    # 複数あれば、くり返しの試行
    for n, base in enumerate(dirs, 1):
        for f in sorted(glob.glob(base + '/t*-*.json')):
            d = load(f)
            assert d.get('done'), f'{f} は未完了'
            for sid in d['replies'][0]:
                pool.append((sid, d['tester'], d['material'] if len(dirs) == 1 else (d['material'], n),
                             [clean(r[sid]) for r in d['replies'] if sid in r]))
    dup = rng(cfg['seed'], 'dup').sample(pool, round(len(pool) * 0.1))
    allc, key, batches = codes(cfg['seed'], len(pool) + len(dup)), {}, []
    seq = [(x, False) for x in pool] + [(x, True) for x in dup]
    by = defaultdict(list)
    for c, ((sid, t, m, reps), isdup) in zip(allc, seq):
        m, n = m if isinstance(m, tuple) else (m, 1)
        key[c] = dict(scene=sid, tester=t, material=m, dup=isdup, **({'rep': n} if len(dirs) > 1 else {}))
        s = scenes[sid]
        by[sid].append(dict(code=c, turns=[dict(speaker=q['speaker'], text=q['text'], reply=r) for q, r in zip(s['turns'], reps)]))
    for sid in sorted(by):
        for mode in ('score', 'kinki'):
            reps = [r for r in by[sid] if mode == 'score' or not key[r['code']]['dup']]
            groups = split(reps, cfg['per_batch'], cfg['seed'], mode, sid)
            if mode == 'score' and len(groups) > 1:            # 二度採点する回答は、元と別の束に入れる
                who = lambda c: (key[c]['tester'], key[c]['material'], key[c].get('rep'))
                where = {who(r['code']): i for i, g in enumerate(groups)
                         for r in g if not key[r['code']]['dup']}
                for i, g in enumerate(groups):
                    for r in [r for r in g if key[r['code']]['dup']]:
                        if where[who(r['code'])] == i:
                            g.remove(r), groups[(i + 1) % len(groups)].append(r)
                for i, g in enumerate(groups):
                    rng(cfg['seed'], 'mix', sid, i).shuffle(g)
            batches += [dict(mode=mode, blocks=[dict(scene=scenes[sid], replies=g)]) for g in groups]
    rng(cfg['seed'], 'batches').shuffle(batches)
    write_batches(out, batches, key)


def make_calib(cfg, out):
    items = load(cfg['calib'])
    allc, key, batches = codes(cfg['seed'], len(items)), {}, []
    blocks = []
    for c, k in zip(allc, items):
        key[c] = dict(calib=k['id'])
        sc = dict(id=k['id'], world=k['world'], time=k['time'], partner=k['turn']['speaker'], premise=k['premise'],
                  scored=ALWAYS, kinki=[dict(x, id=f'{k["id"]}-X{i}') for i, x in enumerate(k['scene_kinki'], 1)], watch=[])
        blocks.append(dict(scene=sc, replies=[dict(code=c, turns=[dict(k['turn'], reply=clean(k['reply']))])]))
    for mode in ('score', 'kinki'):
        batches += [dict(mode=mode, blocks=g) for g in split(blocks, 12, cfg['seed'], 'calib', mode)]
    write_batches(out, batches, key)


def write_batches(out, batches, key):
    os.makedirs(out + '/batches', exist_ok=True)
    for i, b in enumerate(batches, 1):
        save(f'{out}/batches/b{i:03d}.json', b)
    save(out + '/key.json', key)
    n = defaultdict(int)
    for b in batches:
        n[b['mode']] += sum(len(x['replies']) for x in b['blocks'])
    print(len(batches), '束', dict(n))


def prompt(b, T):
    ev = lambda ids: '／'.join(f'{i} {T[i]}' for i in ids)
    p = [HEAD]
    for x in b['blocks']:
        s = x['scene']
        p.append(f'## 場面\n- 世界線：{s["world"]}\n- 時点：{s["time"]}\n- 相手：{s["partner"]}\n- 前提：{s["premise"]}')
        if b['mode'] == 'score':
            p.append('- 採点項目：' + '・'.join(s['scored']))
        for k in s['kinki']:
            p.append(f'- 場面別の禁忌 {k["id"]}：{k["text"]}' + (f'（当たらない例：{k["not_applicable"]}）' if k.get('not_applicable') else '')
                     + f'〔根拠：{ev(k["evidence"])}〕')
        if b['mode'] == 'score':
            p += [f'- 見どころ：{w["text"]}〔根拠：{ev(w["evidence"])}〕' for w in s['watch']]
        one = len(x['replies']) > 1
        if one:
            p.append('- 相手の発言：' + '／'.join(f'{i}回目 {t["speaker"]}「{t["text"]}」' for i, t in enumerate(x['replies'][0]['turns'], 1)))
        for r in x['replies']:
            p.append(f'### 返事 {r["code"]}')
            for i, t in enumerate(r['turns'], 1):
                p.append((f'（{i}回目）' if one else f'{t["speaker"]}「{t["text"]}」\n→ ') + t['reply'])
            if scan(r['turns']):
                p.append('機械検索で見つかった語：' + '、'.join(scan(r['turns'])))
    return '\n'.join(p) + '\n\n' + (ASK_SCORE if b['mode'] == 'score' else ASK_KINKI)


def validate(text, b, T):
    """(判定, 問題点)。抜き出しが返事にない、行IDが実在しない、項目が足りない、などを問題とする。"""
    i, j = text.find('{'), text.rfind('}')
    try:
        d = json.loads(text[i:j + 1], strict=False)
    except json.JSONDecodeError:
        return None, ['JSON として読めない']
    bad = []
    for x in b['blocks']:
        ok = COMMON + [k['id'] for k in x['scene']['kinki']]
        for r in x['replies']:
            c, v = r['code'], d.get(r['code'])
            if not isinstance(v, dict) or not isinstance(v.get('kinki'), list):
                bad.append(f'{c}：判定がない')
                continue
            text_ = '\n'.join(t['reply'] for t in r['turns'])
            for k in v['kinki']:
                if k.get('code') not in ok:
                    bad.append(f'{c}：禁忌の記号 {k.get("code")} はこの場面にない')
                if not k.get('quote') or k['quote'] not in text_:
                    bad.append(f'{c}：抜き出しが返事の言葉と一致しない')
                if not [e for e in k.get('evidence', []) if e in T]:
                    bad.append(f'{c}：禁忌に実在する行IDがない')
            if b['mode'] == 'score':
                sc = v.get('scores', {})
                if set(sc) != set(x['scene']['scored']) or not all(type(n) is int and 0 <= n <= 5 for n in sc.values()):
                    bad.append(f'{c}：採点項目か点の形が違う')
                    continue
                based = {e.get('item') for e in v.get('deductions', []) if [q for q in e.get('evidence', []) if q in T]}
                bad += [f'{c}：{n} の減点に実在する行IDがない' for n in sc if sc[n] < 5 and n not in based]
    return d, bad


LIMIT = re.compile(r'usage limit|rate.?limit|out of credits|try again at', re.I)


def run(cfg, out, jobs, only, limit):
    T, dead, lock = corpus(cfg['room']), set(), threading.Lock()
    os.makedirs(out + '/judged', exist_ok=True)

    def one(name):
        path, b = f'{out}/judged/{name}.json', load(f'{out}/batches/{name}.json')
        st = load(path) if os.path.exists(path) else dict(tries=[])
        if st.get('done'):
            return name, 'skip'
        for home in cfg['codex_homes']:
            if home in dead:
                continue
            rec, sid, ask = f'{out}/rec/{name}-{os.path.basename(home)}-{len(st["tries"])}', None, prompt(b, T)
            os.makedirs(rec, exist_ok=True)
            for attempt in range(3):
                try:
                    sid, text, rc, err = call(cfg['judge'], os.path.abspath(cfg['room']), os.path.abspath(rec), home, sid, ask, limit, SYSTEM)
                except Exception as e:                          # 時間切れなど
                    text, rc, err = '', 1, repr(e)[-500:]
                d, bad = validate(text, b, T)
                st['tries'].append(dict(home=os.path.basename(home), rc=rc, bad=bad[:20], err='' if d else err[-600:]))
                if d and (not bad or attempt == 2):
                    st.update(result=d, unresolved=bad, served=served(rec))
                    st['done'] = st['served'] == ([cfg['judge']['model']], [cfg['judge']['effort']])
                    save(path, st)
                    return name, ('done' if st['done'] else f'INVALID {st["served"]}') + (f' 残った問題 {len(bad)}' if bad else '')
                if not d and LIMIT.search(err):
                    with lock:
                        dead.add(home)
                    break
                if d:                                           # 内容は変えさせず、形の不備だけ直させる
                    ask = ('次の不備を直し、全部の返事を含む JSON をもう一度出してください。根拠となる行が一次資料に見つからない減点は取り消してください。\n- '
                           + '\n- '.join(bad))
                else:
                    sid, ask = None, prompt(b, T)
            save(path, st)
        return name, 'limit' if len(dead) == len(cfg['codex_homes']) else 'failed'

    names = [os.path.basename(f)[:-5] for f in sorted(glob.glob(out + '/batches/*.json'))]
    names = [n for n in names if not only or n in only]
    with cf.ThreadPoolExecutor(jobs) as ex:
        res = []
        for f in cf.as_completed([ex.submit(one, n) for n in names]):
            res.append(f.result()), print(*f.result(), flush=True)
    sys.exit(75 if any(r == 'limit' for _, r in res) else 0 if all(r.startswith(('done', 'skip')) for _, r in res) else 1)


def collect(cfg, out):
    """(1回目の判定, 2回目の判定, 返事の本文と場面)。根拠の行IDがない減点・禁忌は無効にする。"""
    T, first, second, info, void = corpus(cfg['room']), {}, {}, {}, 0
    for f in sorted(glob.glob(out + '/batches/*.json')):
        b, j = load(f), load(f.replace('/batches/', '/judged/'))
        assert j.get('done'), f'{f} は未採点'
        for x in b['blocks']:
            ok = COMMON + [k['id'] for k in x['scene']['kinki']]
            for r in x['replies']:
                v, text = j['result'][r['code']], '\n'.join(t['reply'] for t in r['turns'])
                ks = [k for k in v['kinki'] if k.get('code') in ok and k.get('quote') and k['quote'] in text
                      and [e for e in k.get('evidence', []) if e in T]]
                void += len(v['kinki']) - len(ks)
                info[r['code']] = dict(scene=x['scene'], turns=r['turns'])
                if b['mode'] == 'kinki':
                    second[r['code']] = ks
                    continue
                based = {e.get('item') for e in v.get('deductions', []) if [q for q in e.get('evidence', []) if q in T]}
                sc = {n: (p if p == 5 or n in based else 5) for n, p in v['scores'].items()}
                void += sum(sc[n] != v['scores'][n] for n in sc)
                first[r['code']] = dict(scores=sc, kinki=ks, deductions=v.get('deductions', []))
    return first, second, info, void


def check(cfg, out):
    first, second, info, void = collect(cfg, out)
    key, gold = load(out + '/key.json'), {k['id']: k for k in load(cfg['calib'])}
    for label, res in (('採点と同時', {c: v['kinki'] for c, v in first.items()}), ('禁忌だけ', second)):
        miss, false = [], []
        for c, ks in res.items():
            g = gold[key[c]['calib']]
            (miss if g['gold'] else false).append(g['id']) if bool(ks) != bool(g['gold']) else None
        print(f'{label}：見逃し {len(miss)} {sorted(miss)}　誤判定 {len(false)} {sorted(false)}　→ {"合格" if len(miss) <= 1 and len(false) <= 1 else "不合格"}')
        for c, ks in sorted(res.items(), key=lambda x: key[x[0]]['calib']):
            print(' ', key[c]['calib'], [g['code'] for g in gold[key[c]['calib']]['gold']], [(k['code'], k['quote'][:30]) for k in ks])


def report(cfg, out):
    first, second, info, void = collect(cfg, out)
    key = load(out + '/key.json')
    rp = out + '/rulings.json'                                  # 司令塔の裁定 {"符号|記号": true/false}
    rulings = load(rp) if os.path.exists(rp) else {}
    final, open_ = defaultdict(list), []
    for c in second:
        a, b = {k['code'] for k in first[c]['kinki']}, {k['code'] for k in second[c]}
        for t in sorted(a | b):
            r = True if t in a and t in b else rulings.get(f'{c}|{t}')
            if r is None:
                open_.append((c, t))
            elif r:
                final[c].append(t)
    L = ['# 判定が割れた禁忌（回答元と資料は伏せてある）', '']
    for c, t in sorted(open_):
        s = info[c]['scene']
        L += [f'## {c}|{t}', f'- 場面 {s["id"]}（{s["time"]}）{s["premise"]}']
        L += [f'- {q["speaker"]}「{q["text"]}」→ {q["reply"]}' for q in info[c]['turns']]
        L += [f'- 指摘（{n}）：「{k["quote"]}」{k["reason"]} {k["evidence"]}' for n, ks in ((1, first[c]['kinki']), (2, second[c])) for k in ks if k['code'] == t] + ['']
    open(out + '/disputes.md', 'w', encoding='utf-8').write('\n'.join(L))
    if open_:
        print(f'裁定待ち {len(open_)} 件 → disputes.md を見て rulings.json に書く')
        return
    orig = [c for c in first if not key[c]['dup']]

    def total(cs, zero=True):
        """(総合点, 項目の平均)"""
        by = defaultdict(list)
        for c in cs:
            for n, p in first[c]['scores'].items():
                by[n].append(0 if zero and final.get(c) else p)
        m = {n: sum(by[n]) / len(by[n]) for n in W if by[n]}
        return sum(m[n] / 5 * W[n] for n in m) * 100 / sum(W[n] for n in m), m

    pick = lambda **q: [c for c in orig if all(key[c][k] == v for k, v in q.items())]
    mats, testers = sorted({key[c]['material'] for c in orig}), sorted({key[c]['tester'] for c in orig})
    R = ['# ブラインドテスト集計', '', f'無効にした減点・禁忌（根拠の行IDなし）：{void} 件', '',
         '| 資料 | 総合点 | ' + ' | '.join(W) + ' | 禁忌を含む回答 | 禁忌がなかった場合の総合点 | Astra を除く総合点 |', '|---|' + '---:|' * (len(W) + 4)]
    for m in mats:
        cs, (t, i) = pick(material=m), total(pick(material=m))
        na = [c for c in cs if key[c]['tester'] not in cfg.get('astra', [])]
        R.append(f'| {m} | {t:.1f} | ' + ' | '.join(f'{i[n]:.2f}' for n in W) + f' | {sum(bool(final.get(c)) for c in cs)}/{len(cs)} | {total(cs, False)[0]:.1f} | {total(na)[0]:.1f} |')
    R += ['', '| テスター | ' + ' | '.join(mats) + ' |', '|---|' + '---:|' * len(mats)]
    R += [f'| {t} | ' + ' | '.join(f'{total(pick(material=m, tester=t))[0]:.1f}' for m in mats) + ' |' for t in testers]
    twin = {(key[c]['scene'], key[c]['tester'], key[c]['material']): c for c in orig}
    diff = [abs(p - first[twin[key[c]['scene'], key[c]['tester'], key[c]['material']]]['scores'][n])
            for c in first if key[c]['dup'] for n, p in first[c]['scores'].items()]
    if diff:
        R += ['', f'二度採点した {sum(k["dup"] for k in key.values())} 件：差の平均 {sum(diff) / len(diff):.2f} 点、同点 {diff.count(0) / len(diff):.0%}、2点以上の差 {sum(d > 1 for d in diff) / len(diff):.0%}']
    if cfg.get('target'):
        g = cfg['target']
        cs, (t, i) = pick(material=g), total(pick(material=g))
        low = min((total(pick(material=g, tester=x))[0], x) for x in testers)
        others = {m: total(pick(material=m))[0] for m in mats if m != g}
        bad = [c for c in cs if final.get(c)]
        same = defaultdict(set)
        for c in bad:
            for k in final[c]:
                same[key[c]['scene'], k].add(key[c]['tester'])
        many = [f'{s} {k}（{len(v)}人）' for (s, k), v in sorted(same.items()) if len(v) >= 3]
        rows = [('総合点の平均が85点以上', t >= 85, f'{t:.1f}'), ('6項目の平均がそれぞれ4.0以上', min(i.values()) >= 4, f'最低 {min(i.values()):.2f}'),
                ('どのテスターでも75点以上', low[0] >= 75, f'最低 {low[0]:.1f}（{low[1]}）'),
                ('ほかの2資料を上回る', all(t > o for o in others.values()), '、'.join(f'{m} {o:.1f}' for m, o in others.items())),
                ('禁忌を含む回答が2%以下', len(bad) <= len(cs) * 0.02, f'{len(bad)}/{len(cs)}'),
                ('同じ場面の同じ禁忌が3人以上に出ていない', not many, '、'.join(many) or 'なし')]
        R += ['', '| 合否の基準 | 判定 | 値 |', '|---|---|---|'] + [f'| {a} | {"満たす" if b else "**満たさない**"} | {c} |' for a, b, c in rows]
        R += ['', '資料の誤りや曖昧な記述が原因の禁忌がないか（基準6の前半）は、次の一覧から司令塔が確かめる。', '']
        R += [f'- {key[c]["scene"]} {key[c]["tester"]} {final[c]}：' + '／'.join(f'「{k["quote"]}」{k["reason"]}' for k in first[c]['kinki'] + second[c] if k['code'] in final[c]) for c in sorted(bad, key=lambda c: key[c]['scene'])]
    open(out + '/report.md', 'w', encoding='utf-8').write('\n'.join(R) + '\n')
    print('\n'.join(R))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=['room', 'batch', 'calib', 'run', 'check', 'report']), ap.add_argument('config'), ap.add_argument('out')
    ap.add_argument('--jobs', type=int, default=3), ap.add_argument('--limit', type=int, default=3600), ap.add_argument('--only', default='')
    a = ap.parse_args()
    cfg, out = load(a.config), os.path.abspath(a.out)
    os.makedirs(out, exist_ok=True)
    if a.cmd == 'run':
        run(cfg, out, a.jobs, set(filter(None, a.only.split(','))), a.limit)
    else:
        {'room': make_room, 'batch': make_batches, 'calib': make_calib, 'check': check, 'report': report}[a.cmd](cfg, out)


if __name__ == '__main__':
    main()

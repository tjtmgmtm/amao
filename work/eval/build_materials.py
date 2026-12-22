#!/usr/bin/env python3
"""ブラインドテストで演者に渡す3種類の資料を作る（protocol.md 第2節）。

使い方: build_materials.py OUTDIR [資料名,… [足す前の版のdir]]
資料名は full・raw・profile・before（完成資料の、変更を加える前の版）。省略すると前の3つ。
OUTDIR/<符号>/ に資料を置き、対応表 OUTDIR/key.json を作る。符号と塩は初回に乱数で決め、再実行しても変えない。
対応表は採点が終わるまで開かない。画面には中身を出さず、ハッシュ値だけを出す。
"""
import glob, hashlib, json, os, re, secrets, shutil, sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
TITLE = '# 有村麻央　資料\n'
# 制作の内情がわかる語。演者に渡す資料に残っていてはならない
LEAK = re.compile(r'ブラインド|テスター|評価役|司令塔|Codex|GPT|Claude|Astra|禁忌|完成資料|原典のみ|protocol|scenes|work/|sources/')


def write(p, s):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, 'w', encoding='utf-8', newline='\n').write(s)


def full(d, src=ROOT + '/output'):
    s = open(src + '/有村麻央_ロールプレイ資料.md', encoding='utf-8').read()
    assert s.startswith('# 有村麻央 ロールプレイ資料\n')
    write(d + '/資料.md', TITLE + s.split('\n', 1)[1])
    shutil.copytree(src + '/別冊1_行ID付き原文', d + '/別冊1_行ID付き原文')
    shutil.copy(src + '/別冊2_裁定全件表.md', d)


def raw(d):
    files = {}
    for l in open(ROOT + '/work/corpus/corpus.jsonl', encoding='utf-8'):
        r = json.loads(l)
        files.setdefault(r['file'], []).append(r['text'])
    for f, L in files.items():
        write(f'{d}/{re.sub(r"( [(]wecompress[.]com[)])?[.]docx$", "", f)}.txt', '\n'.join(L) + '\n')


def profile(d):
    s = open(ROOT + '/work/analysis/A1-official-profile.md', encoding='utf-8').read()
    rows = re.findall(r'^\| ([^|]+) \| ([^|]+) \| [^|]+ \|$', s[s.index('## 公式の掲載事項'):s.index('## 公式の紹介文')], re.M)
    intro = re.search(r'## 公式の紹介文.*?\n\n> (.+?)\n', s, re.S).group(1)
    line = re.search(r'## 公式紹介の掲載台詞.*?\n\n((?:> [^\n]+\n)+)', s, re.S).group(1)
    body = '\n'.join(f'| {a} | {b} |' for a, b in rows if a != '項目' and not a.startswith('-'))
    write(d + '/資料.md', f'{TITLE}\n## プロフィール\n\n| 項目 | 値 |\n|---|---|\n{body}\n\n## 紹介文\n\n{intro}\n\n## 紹介の台詞\n\n{line}')


def main():
    out = os.path.abspath(sys.argv[1])
    os.makedirs(out, exist_ok=True)
    names = sys.argv[2].split(',') if len(sys.argv) > 2 else ['full', 'raw', 'profile']
    make = dict(full=full, raw=raw, profile=profile, before=lambda d: full(d, os.path.abspath(sys.argv[3])))
    kp = out + '/key.json'
    if not os.path.exists(kp):
        c = [f'm{x}' for x in secrets.SystemRandom().sample('ABCDEFGHJKLMNPQRSTUVWXYZ', len(names))]
        json.dump(dict(salt=secrets.token_hex(16), **dict(zip(names, c))), open(kp, 'w'))
    k = json.load(open(kp))
    for name in names:
        d, f = f'{out}/{k[name]}', make[name]
        if os.path.isdir(d):
            shutil.rmtree(d)                                   # 前回この場所に自分が作ったものだけを作り直す
        f(d)
    for p in sorted(glob.glob(out + '/m?/**/*.*', recursive=True)):
        s = open(p, encoding='utf-8').read()
        hit = sorted(set(LEAK.findall(s)))
        if hit and '別冊1' not in p and not p.endswith('.txt'):
            print('要確認', os.path.basename(p), hit)
    h = hashlib.sha256()
    for p in sorted(glob.glob(out + '/m?/**/*.*', recursive=True)):
        h.update(os.path.relpath(p, out).encode() + b'\0' + open(p, 'rb').read())
    print('資料のハッシュ', h.hexdigest())
    print('対応表のハッシュ', hashlib.sha256(open(kp, 'rb').read()).hexdigest())


if __name__ == '__main__':
    main()

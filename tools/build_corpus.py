"""一次資料を原典順に索引化する。Python 3.10+、python-docx 1.2。"""
import csv
import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from docx import Document
from docx.oxml.ns import qn

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'work/corpus'
# この順序が lid・UID の一部。ファイル名によるソートはしない。
SOURCES = {
    'AFF': ['有村麻央1〜37全分岐.docx'],
    'PRD': [
        '有村麻央プロデュースコミュ定期公演『初』-全分岐.docx',
        '有村麻央プロデュースコミュNEXT IDOL AUDITION.docx',
        '有村麻央プロデュースコミュHatsuboshi IDOL FESTIVAL.docx',
        '有村麻央授業-全分岐.docx',
        '有村麻央おでかけ-全分岐.docx',
        '有村麻央営業-全分岐.docx',
        '有村麻央その他.docx',
    ],
    'SUP': ['有村麻央サポートコミュ.docx'],
    'PID': ['有村麻央Pアイドルコミュ.docx'],
    'EVT': ['有村麻央イベントコミュ.docx'],
    'MAIN': ['初星コミュ-全分岐.docx'],
    'VIS': ['有村麻央ビジュアル解説 (wecompress.com).docx'],
}
CHOICE = re.compile(r'【(分岐|選択肢) (\d+(?:・\d+)*)】(?:「(.*)」)?')
RETURN = '【ここから共通】'
SHARED = '【共通の返答】'
FACT = '〈事実｜UNKNOWN｜—｜—〉'
RULE = '〈解釈｜UNKNOWN｜—｜—〉'
OPEN = '〈未確認｜UNKNOWN｜—｜—〉'


@dataclass
class Unit:
    uid: str
    file: str
    parents: list[str]
    scene: str
    start: int
    heading: int
    end: int
    rows: list[dict] = field(default_factory=list)

    @property
    def prefix(self):
        return self.uid.split('-')[0]

    @property
    def heading_lid(self):
        return next(r['lid'] for r in self.rows if r['pid'] == self.heading)


def find_units(prefix, file, paragraphs, offset, issues):
    """上位見出しは次の場面の先頭に含める。空段落も含む pid 区間を返す。"""
    units, parents, headings = [], [], set()
    pending = None
    episode = 0
    story_number = 0
    for pid, paragraph in enumerate(paragraphs, 1):
        t = paragraph.text.strip()
        if not t:
            continue
        if prefix == 'VIS':
            if paragraph.style.name == 'Title':
                headings.add(pid)
                pending = pid
                continue
            if paragraph.style.name != 'Heading 1':
                continue
            scene = t
            uid = f'VIS-{len(units)+1:02}'
        elif prefix == 'AFF':
            if not any(run.bold for run in paragraph.runs):
                continue
            scene = t
            if t == '有村麻央親愛度コミュ第10.5話':
                uid = 'AFF-10.5'
            elif t.startswith('有村麻央親愛度コミュ幕間'):
                uid = f'AFF-{episode:02}-EX'
            else:
                episode += 1
                match = re.fullmatch(r'有村麻央親愛度コミュ第(\d+)話', t)
                uid = f'AFF-{episode:02}'
                if not match or int(match[1]) != episode:
                    issues.append((uid, '原典の話数が文書順と一致しないため文書順で付番。'))
        elif t.startswith('#'):
            level = len(t) - len(t.lstrip('#'))
            if level > len(parents) + 1 or not any(r.bold for r in paragraph.runs):
                raise ValueError(f'{file} pid={pid} 上位見出しの書式を確認')
            parents = parents[:level-1] + [t[level:].strip()]
            if level == 1:
                story_number = 0
            pending = pending or pid
            headings.add(pid)
            continue
        elif t.startswith(('・', '- ')):
            scene = t.removeprefix('・').removeprefix('- ').strip()
            uid = f'{prefix}-{offset+len(units)+1:03}'
            # EVT の Side はイベント内で話数を引き継ぐ。
            if prefix in ('PID', 'EVT', 'MAIN'):
                story_number += 1
                if scene != f'第{story_number}話':
                    issues.append((uid, f'上位区分内の順序では第{story_number}話。原記載を確認。'))
        else:
            if pending or not units:
                raise ValueError(f'{file} pid={pid} 場面見出しがない')
            continue
        start = pending or pid
        if units:
            units[-1].end = start - 1
        headings.add(pid)
        units.append(Unit(uid, file, parents, scene, start, pid, len(paragraphs)))
        pending = None
    if not units or pending or units[0].start != 1:
        raise ValueError(f'{file} 見出し構造を確認')
    if prefix == 'AFF' and episode != 37:
        issues.append((units[-1].uid, f'整数話の見出しが{episode}件。37件と異なる。'))
    return units, headings


def classify(text, heading, visual):
    if heading:
        return 'heading', None, None
    if visual:
        return 'narration', None, None
    if CHOICE.fullmatch(text):
        return 'branch', None, None
    if text in (RETURN, SHARED):
        return 'other', None, None
    if text.startswith('【'):
        raise ValueError(f'未知の制御行 {text}')
    # 最初の開きと最後の閉じだけを外し、台詞内の入れ子や空白を保つ。
    if m := re.fullmatch(r'([^「]+)「(.*)」', text, re.S):
        body = m[2]
        mono = re.fullmatch(r'（.*）|\(.*\)', body, re.S)
        return 'monologue' if mono else 'speech', m[1], body
    if m := re.fullmatch(r'([^「(（]+)(\(.*\)|（.*）)', text, re.S):
        return 'monologue', m[1], m[2]
    return 'narration', None, None


def mark_branches(unit):
    """共通復帰を明記した群と、場面末までしか追えない群を区別する。"""
    group = 0
    active = None
    members = []
    labels = {}
    for r in unit.rows:
        t = r['text']
        if r['kind'] == 'other' and t in (RETURN, SHARED):
            active = None
            if t == RETURN:
                members = []
                labels = {}
            # 共通の返答の間だけ中断。後の番号のみの分岐は同じ群を参照する。
            continue
        if r['kind'] == 'branch':
            m = CHOICE.fullmatch(t)
            nums = [int(x) for x in m[2].split('・')]
            if m[3] is not None:
                if nums == [1]:
                    if members:
                        raise ValueError(f"{r['lid']} 前の分岐が未終了")
                    group += 1
                labels[nums[0]] = m[3]
            multi = len(nums) > 1
            active = dict(group=f'{unit.uid}#{group}',
                          no=nums if multi else nums[0],
                          label=[labels[n] for n in nums] if multi else labels[nums[0]])
        if active:
            r['branch'] = active
            r['branch_scope'] = 'explicit'
            members.append(r)
    for r in members:
        r['branch_scope'] = 'heuristic'


def images(paragraph):
    for drawing in paragraph._p.xpath('.//w:drawing'):
        prop, = drawing.xpath('.//wp:docPr')
        blip, = drawing.xpath('.//a:blip')
        part = paragraph.part.related_parts[blip.get(qn('r:embed'))]
        yield dict(media=str(part.partname).lstrip('/'), alt=prop.get('descr'))


def read_sources():
    units, vis, issues = [], [], []
    for prefix, files in SOURCES.items():
        offset = number = 0
        for file in files:
            doc = Document(ROOT / 'sources' / 'primary' / file)
            ps = doc.paragraphs
            if len(ps) != len(doc.element.xpath('//w:p')):
                raise ValueError(f'{file} 本文直下以外にも段落あり')
            current, headings = find_units(prefix, file, ps, offset, issues)
            for u in current:
                for pid in range(u.start, u.end+1):
                    p = ps[pid-1]
                    t = p.text
                    lid = f'{prefix}-l{number+1:05}' if t.strip() else None
                    if prefix == 'VIS':
                        key = f'VIS-p{pid:04}'
                        vis.append(dict(paragraph_id=key, pid=pid, uid=u.uid, lid=lid,
                                        file=file, images=list(images(p))))
                    if lid is None:
                        continue
                    number += 1
                    kind, speaker, utterance = classify(t, pid in headings, prefix == 'VIS')
                    row = dict(lid=lid, pid=pid, file=file, prefix=prefix, uid=u.uid,
                               path=u.parents + [u.scene], kind=kind, speaker=speaker,
                               text=t, utterance=utterance, branch=None, branch_scope=None,
                               is_mao=speaker == '麻央')
                    if prefix == 'VIS':
                        row['paragraph_id'] = key
                    u.rows.append(row)
                mark_branches(u)
            actual = [(r['pid'], r['text']) for u in current for r in u.rows]
            expected = [(i, p.text) for i, p in enumerate(ps, 1) if p.text.strip()]
            if expected != actual:
                raise ValueError(f'{file} 段落照合失敗')
            if len(doc.inline_shapes) != (sum(len(v['images']) for v in vis) if prefix == 'VIS' else 0):
                raise ValueError(f'{file} 画像照合失敗')
            units.extend(current)
            offset += len(current)
    if len({u.uid for u in units}) != len(units):
        raise ValueError('UID重複')
    return units, vis, issues


def dump(obj):
    return json.dumps(obj, ensure_ascii=False)


def write_lines(path, lines):
    with (OUT / path).open('w', encoding='utf-8', newline='\n') as f:
        for line in lines:
            f.write(line + '\n')


def write_table(path, header, data):
    with (OUT / path).open('w', encoding='utf-8', newline='') as f:
        writer = csv.writer(f, delimiter='\t', lineterminator='\n')
        writer.writerow(header.split())
        writer.writerows(data)


def mao_counts(rows):
    c = Counter(r['kind'] for r in rows if r['is_mao'])
    return c.total(), c['speech'], c['monologue']


def unit_record(u):
    speakers = list(dict.fromkeys(r['speaker'] for r in u.rows if r['speaker']))
    return (u.uid, u.prefix, u.file, dump(u.parents), u.scene, u.start, u.end,
            u.heading, u.rows[0]['lid'], u.rows[-1]['lid'], u.heading_lid,
            len(u.rows), *mao_counts(u.rows), dump(speakers))


def speaker_records(rows):
    counts = defaultdict(Counter)
    for r in rows:
        if r['speaker']:
            counts[r['prefix'], r['speaker']][r['kind']] += 1
    for (prefix, speaker), c in counts.items():
        yield prefix, speaker, c.total(), c['speech'], c['monologue']


def number_label(b):
    return '・'.join(map(str, b['no'])) if isinstance(b['no'], list) else str(b['no'])


def render_text(prefix, units):
    yield f'# {prefix}　行ID付き原文'
    yield ''
    for u in units:
        if u.prefix != prefix:
            continue
        yield f"## {u.uid}　{' ／ '.join(u.parents + [u.scene])} 〔{u.heading_lid}〕"
        yield ''
        yield '```text'
        for r in u.rows:
            line = f"{r['lid']}｜{r['text']}"
            if b := r['branch']:
                flag = ' 暫定' if r['branch_scope'] == 'heuristic' else ''
                line += f"\t〔#{b['group'].split('#')[1]} 分岐{number_label(b)}{flag}〕"
            yield line
        yield '```'
        yield ''


def ambiguities(units, rows, issues):
    yield '# 要裁定・照合メモ'
    yield ''
    yield '## 親愛度の追加見出しと各原典の話数'
    yield ''
    for u in units:
        if u.prefix == 'AFF' and not u.uid[4:].isdigit():
            yield f"- {FACT}{u.scene}〔{u.heading_lid}、pid {u.heading}〕"
            yield f"  {RULE}独立した話として {u.uid} を仮付与。整数話の番号は維持。"
        for uid, detail in issues:
            if uid == u.uid:
                yield f"- {OPEN}{u.scene}〔{u.heading_lid}〕 {detail}"
    if not issues:
        yield f'- {FACT}AFF の整数話は第1〜37話の順で各1件。PID のカード内、EVT のイベント内、MAIN の章内も第1話から連番。'
        yield f'- {RULE}EVT の Side は上位イベントの話数を引き継ぐ。掲載範囲より後の欠落は判定対象外。'
    yield ''
    yield '## 同じ上位見出しの下で重複する場面名'
    yield ''
    same = defaultdict(list)
    for u in units:
        same[(u.prefix, *u.parents, u.scene)].append(u)
    repeats = [us for us in same.values() if len(us) > 1]
    yield f'{RULE}{len(repeats)}組。条件の異同を推測せず、出現順に別UIDを付与。'
    yield ''
    for us in repeats:
        names = ' ／ '.join(us[0].parents + [us[0].scene])
        refs = '、'.join(f'{u.uid}〔{u.heading_lid}〕' for u in us)
        yield f'- {names}　{refs}'
    yield ''
    yield '## 原典間の表記差'
    yield ''
    for u in units:
        if u.prefix != 'VIS':
            continue
        for visual, card in [('fluolite', 'Fluorite'), ('campus mode!!', 'Campus mode!!')]:
            if f'「{visual}」' in u.scene:
                refs = '、'.join(v.rows[0]['lid'] for v in units if v.prefix == 'PID'
                                and v.rows[0]['text'].startswith(f'#【{card}】'))
                yield f'- {OPEN}{visual}〔{u.heading_lid}〕と {card}〔{refs}〕。同一視や原文訂正は保留。'
    yield ''
    yield '## 分岐間に個別の本文がない箇所'
    yield ''
    yield f'{OPEN}分岐の直後が別の分岐または共通復帰の行。応答が省略されたかは未確認。'
    yield ''
    yield (f'{RULE}特に PRD-078〔PRD-l01795〜PRD-l01810〕と PRD-080〔PRD-l01827〜PRD-l01840〕では'
           '選択肢が連続し、復帰の標識を挟んで状況が変わる。標識の位置を優先したため、分岐別の引用前に要確認。')
    yield ''
    for u in units:
        for a, b in zip(u.rows, u.rows[1:]):
            if a['text'].startswith('【分岐') and (b['kind'] == 'branch' or b['text'] == RETURN):
                yield f"- {u.uid}　{a['text']}〔{a['lid']}〕 → {b['text']}〔{b['lid']}〕"
    yield ''
    yield '## 話者不明の確認候補'
    yield ''
    unknown = [r for r in rows if re.fullmatch('[？?]+', r['speaker'] or '')]
    yield f'{OPEN}疑問符の話者を全件掲載（{len(unknown)}行）。他者の可能性も含む。麻央の集計対象外。'
    yield ''
    yield ('〈仮説｜UNKNOWN｜—｜—〉麻央の候補として、直後に一般生徒が麻央を呼ぶ AFF-l00009・AFF-l00012'
           '〔AFF-l00009〜AFF-l00016〕、麻央と星南の叫び声に先行する EVT-l01445〔EVT-l01445〜EVT-l01449〕を優先照合。')
    yield ''
    for r in unknown:
        yield f"- {r['uid']}　{r['lid']}｜{r['text']}"
    yield ''
    yield '## 共通復帰が明記されない分岐'
    yield ''
    spans = defaultdict(list)
    for r in rows:
        if r['branch_scope'] == 'heuristic':
            b = r['branch']
            spans[b['group'], number_label(b)].append(r)
    groups = len({group for group, no in spans})
    yield (f'{OPEN}{groups}群、{len(spans)}区間、計{sum(map(len, spans.values()))}行。'
           '各範囲は選択肢の行から次の分岐・見出しの直前または文書末まで。共通部分が混ざる可能性あり。')
    yield ''
    yield '| グループ | 番号 | 開始lid | 終了lid | 選択肢 |'
    yield '|---|---:|---|---|---|'
    for (group, no), span in spans.items():
        first = span[0]
        yield f"| {group} | {no} | {first['lid']} | {span[-1]['lid']} | {first['branch']['label']} |"


def stats(units):
    rows = [r for u in units for r in u.rows]
    values = [sum(u.end-u.start+1 for u in units), len(rows), len(units), *mao_counts(rows)]
    return ' | '.join(map(str, values))


def readme(units, vis):
    yield '# 有村麻央　一次資料コーパス'
    yield ''
    yield ('リポジトリ直下で `python3 tools/build_corpus.py` を実行する。'
           'Python 3.10 以上と python-docx 1.2.0 で利用可能。出力は UTF-8、LF。'
           '原典の並び・書式に依存するため、差し替え時は再生成前後のIDを照合する。')
    yield ''
    yield '## 参照手順'
    yield ''
    yield ('1. `text/<接頭辞>.md` で前後の文脈を読む。ユニット見出しの〔lid〕は場面見出しの位置。'
           '分岐行のタブ以降は付記。')
    yield ('2. `units.tsv` の UID・範囲・原典名・場面見出し位置で出典を特定する。'
           '`parents` と `speakers` は TSV デコード後に JSON 配列として読む。話者は初出順。')
    yield ('3. 引用は `corpus.jsonl` の `lid` をキーに `text` と照合する。'
           '台詞の中身だけなら `utterance` を使う。原典には `file` と `pid` の組で戻る。')
    yield ('4. 話者別集計は `speakers.tsv`、同名場面・話者不明・暫定分岐などは `ambiguities.md` を参照。'
           '札の UNKNOWN は、この索引で世界線の判定を行わないことを表す。')
    yield ''
    yield '## 接頭辞別集計'
    yield ''
    yield f'{FACT}麻央計は speaker が麻央と一致する行数。直接の台詞と心内文を分けて示す。'
    yield ''
    head = '段落数 | 行数 | UID数 | 麻央計 | 麻央の台詞 | 麻央の心内文 |'
    yield '| 接頭辞 | ' + head
    yield '|---|---:|---:|---:|---:|---:|---:|'
    for prefix in SOURCES:
        yield f'| {prefix} | {stats([u for u in units if u.prefix == prefix])} |'
    yield f'| 合計 | {stats(units)} |'
    yield ''
    yield '## 原典順と書式'
    yield ''
    yield f'{FACT}本文はすべて文書直下の段落。PRD のみ下表の順で7件を連結する。'
    yield ''
    yield '| 接頭辞 | sources/primary/ 内のファイル | 上位見出し・場面の形式 | ' + head
    yield '|---|---|---|---:|---:|---:|---:|---:|---:|'
    formats = {
        'AFF': '太字の話見出し・幕間',
        'SUP': '太字 #カード → ・場面',
        'PID': '太字 #カードと人物 → ・第n話',
        'EVT': '太字 #イベント → 一部は太字 ##Side → ・第n話',
        'MAIN': '太字 #章 → ・第n話',
        'VIS': 'Title と序文 → Heading 1',
    }
    for prefix, files in SOURCES.items():
        for file in files:
            us = [u for u in units if u.file == file]
            if prefix == 'PRD':
                fmt = '太字 #区分'
                if len(us[0].parents) == 2:
                    fmt += ' → 太字 ##シナリオ'
                fmt += ' → - 場面' if '営業' in file else ' → ・場面'
            else:
                fmt = formats[prefix]
            yield f'| {prefix} | {file} | {fmt} | {stats(us)} |'
    yield ''
    yield '## ID と見出し'
    yield ''
    yield f'{RULE}以下は索引上の規則。見出しの記号を除いた表記は検索用で、原文は各行の text に保持する。'
    yield ''
    yield ('- `pid` は各ファイルで1から数える段落位置。空段落も含む。'
           '`lid` は接頭辞ごとに1から数え、`AFF-l00001` のように小文字の l と5桁を使う。'
           '`Paragraph.text.strip()` が空の段落を除外し、保存時には strip しない。')
    yield ('- `uid` は場面単位。範囲は両端を含む。先行する上位見出しと巻頭の説明は直後の場面に、'
           '場面間の空段落は前の場面に含める。heading_pid と heading_lid は場面見出し自体を指す。')
    yield ('- AFF の整数話は AFF-01〜AFF-37。整数話の並びと原記載が異なる場合は文書順を優先し要裁定とする。'
           '第10.5話と末尾の幕間はそれぞれ AFF-10.5 と AFF-37-EX として別に保持する。')
    yield ('- PRD・SUP・PID・EVT・MAIN は場面ごとに接頭辞内で001から付番。'
           '太字の # と ## は階層順に更新し、ファイル境界でリセットする。'
           '`path` は上位見出しの配列に場面名を加えたもの。上位見出しだけなら units.tsv の parents を使う。')
    yield ('- VIS は Heading 1 ごとに VIS-01 から付番。Title は文書表題。'
           '通常段落の太字は項目ラベルであり、独立見出しに数えない。')
    media = [im for v in vis for im in v['images']]
    unique_media = len({im['media'] for im in media})
    yield (f"- `vis_paragraphs.jsonl` は VIS 全{len(vis)}段落を `paragraph_id`（VIS-p0001 形式）で引く索引。"
           f"画像のある{sum(bool(v['images']) for v in vis)}段落に延べ{len(media)}点（参照先{unique_media}ファイル）。"
           '`images` は出現順の配列で、media は埋め込み参照先、alt は wp:docPr の descr。'
           '同じ画像の再掲時も alt は掲載箇所ごとに保持する。'
           '空白だけの段落や画像のみの段落は lid が null。画像本体は収録しない。')
    yield ''
    yield '## 行種別と分岐'
    yield ''
    yield ('- `heading` は表題・上位・場面見出し。`speech` は話者名にかぎ括弧が続く台詞。'
           '`monologue` はかぎ括弧内の全体が丸括弧のもの、または話者名に丸括弧が直結する心内文。'
           '全角・半角とも認識する。utterance は外側のかぎ括弧のみを除き、丸括弧は残す。')
    yield ('- `speaker` と `utterance` は台詞・心内文以外では null。'
           '`is_mao` は speaker が麻央に完全一致するときのみ true。'
           '`narration` は話者のない地の文・詩・ト書き・VIS の解説。')
    yield ('- `branch` は分岐または選択肢の表示行。`other` は共通復帰・共通返答の標識。'
           '表示行とその配下の branch 属性に group（UID#場面内の群番号）、no（選択番号）、'
           'label（選択肢のかぎ括弧内）を記録。共通部分では branch と branch_scope が null。')
    yield ('- 1番の選択肢から新しい群とする。共通復帰の標識の直前で群を閉じる（explicit）。'
           '復帰の明示がない群では全選択肢を heuristic とし、次の分岐・見出しの直前かファイル末までを割り当てる。')
    yield ('- AFF-33 の選択肢提示から再分岐まで〔AFF-l02572〜AFF-l02578〕は同じ群。'
           '共通返答中は分岐を外し、番号だけの分岐で元の label を再利用する。'
           '1・2の併記行だけは no と label を対応する配列で保持する。')


def main():
    units, vis, issues = read_sources()
    rows = [r for u in units for r in u.rows]
    (OUT / 'text').mkdir(parents=True, exist_ok=True)
    write_lines('corpus.jsonl', map(dump, rows))
    write_lines('vis_paragraphs.jsonl', map(dump, vis))
    write_table('units.tsv', 'uid prefix file parents scene pid_start pid_end heading_pid '
                'lid_start lid_end heading_lid lines mao_lines mao_speech mao_monologue speakers',
                map(unit_record, units))
    write_table('speakers.tsv', 'prefix speaker lines speech monologue', speaker_records(rows))
    for prefix in SOURCES:
        write_lines(f'text/{prefix}.md', render_text(prefix, units))
    write_lines('ambiguities.md', ambiguities(units, rows, issues))
    write_lines('README.md', readme(units, vis))
    print(f'{len(units)} units, {len(rows)} lines, {len(vis)} VIS paragraphs')


if __name__ == '__main__':
    main()

#!/usr/bin/env python3
"""原稿を配布用の本体・別冊に組む。--check は再生成後に照合と紙面の書き出しを行う。"""
import argparse
import csv
from collections import Counter
from copy import deepcopy
from io import BytesIO
import itertools
import json
from pathlib import Path
import re
import shutil
import os
import sys
import subprocess
import tempfile
import unicodedata
import xml.etree.ElementTree as ET
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.oxml import OxmlElement
from docx.oxml.ns import nsmap, qn
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.shared import Twips, RGBColor

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "work"
CORPUS = WORK / "corpus"
OUT = ROOT / "output"
PAGES = WORK / "_cache/pages"
REF = ROOT / "sources/references/花海咲季_ロールプレイ資料_完成版.docx"
TITLE = "有村麻央 ロールプレイ資料"
MD = OUT / "有村麻央_ロールプレイ資料.md"
WORD = MD.with_suffix(".docx")
TEXT = OUT / "別冊1_行ID付き原文"
RULINGS = OUT / "別冊2_裁定全件表.md"
CHAPTERS = ("ch0", "ch1", "ch2", "ch3", "ch4", "ch5", "appA", "appB")
BRACKET = re.compile(r"〔[^〔〕\n]*〕")
LID = re.compile(r"([A-Z]+-l[0-9]{5})(?:〜([0-9]{5}))?")
LEAK = re.compile(r"work/|sources/|\.jsonl|\.tsv|\.md\b|tools/")

# 読者が実際に引ける欄に限定する。別冊1には空段落・画像・個別のpidはない。
REPLACE = {
    "話法集計（work/analysis/stats/README.md、lines・first_person・second_person・names各表）":
        "話法集計（原文は別冊1「行ID付き原文」の各略号、話者と用例の採否は別冊2「裁定全件表」R027〜R092・R225〜R335）",
    "`sources/primary/` の": "一次資料の",
    "`work/corpus/units.tsv` の `uid` で範囲を、`heading_lid` と `heading_pid` で見出しを引く。前後は `work/corpus/text/` の略号と同名のMarkdownで読む。":
        "本節の表で `UID` と段落・行の範囲を引く。別冊1「行ID付き原文」の同じ略号のファイルで、見出しの行IDと前後の原文を読む。",
    "`work/corpus/corpus.jsonl` で `lid` を引くと `file` と `pid` が分かる。逆にその組からも行を探せる。行全体は `text`、台詞・心内文の中身は `utterance` で照合する。":
        "原典ファイル名とpidの範囲は本節の表で照合する。行全体や台詞・心内文は別冊1の行IDに続く原文で確かめる。",
    "VISの画像段落は `work/corpus/vis_paragraphs.jsonl` の `paragraph_id` で引く。":
        "VISの画像段落は本節のVIS表の画像欄で引き、同じUIDの解説を別冊1のVISで読む。",
    " `work/analysis/00-rulings.md` の対象lid欄と末尾の一覧、または `work/corpus/rulings.jsonl` の `lids` で調べる。`evidence` は根拠である。":
        "別冊2「裁定全件表」の対象lid欄と末尾の一覧で調べる。根拠lid欄は比較先を含む。",
    " `work/analysis/00-worldlines.md` ": "本体0.2・第1章と別冊2の「話の位置・進行順」",
    " `work/analysis/00-commander-decisions.md` を": "別冊2の「追加裁定」を",
    "話法集計のlines.tsv、MAINの直接発話": "4.0のMAINの直接発話（原文は別冊1のMAIN、判定は別冊2のR421）",
    "`rulings.jsonl` の `branches` で選択番号 `no` と表示行 `choice_lid` を合わせ、`start_lid` から `end_lid` までを採る。両端が `null` ならその案だけの本文はない。`common_start_lid` は復帰標識の次に読む行で、`null` ならそのUID内に共通再開を置かない。":
        "別冊2の「選択肢と本文・共通再開」で選択番号と表示行を合わせ、矢印の右の個別本文を採る。「応答の収録なし」ならその案だけの本文はない。共通再開欄で復帰標識の次に読む行を確かめ、「なし」ならそのUID内に共通再開を置かない。",
    "話法集計（`work/analysis/stats/README.md`、`lines.tsv` の接頭辞別）":
        "話法集計（4.0の接頭辞別の表、原文は別冊1、話者と用例の採否は別冊2のR027〜R092・R225〜R335）",
    " `work/analysis/00-rulings.md` である": "別冊2「裁定全件表」である",
    "`work/corpus/rulings.jsonl` でそのlidを `lids` に含む全件を引く":
        "別冊2でそのlidを対象範囲に含む全件を引く",
}


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def read(path):
    return path.read_bytes().decode("utf-8")


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data.encode("utf-8") if isinstance(data, str) else data)
    print(f"{path.relative_to(ROOT)}  {path.stat().st_size:,} bytes")


def label(row):
    prefix, uid, scene = (row[k] for k in ("prefix", "uid", "scene"))
    parents = json.loads(row["parents"])
    if prefix == "AFF":
        return scene.replace("有村麻央親愛度コミュ", "親愛度").split("（")[0]
    if prefix == "PRD":
        kind = parents[0]
        if kind == "育成":
            kind = {"定期公演『初』": "『初』", "NEXT IDOL AUDITION": "N.I.A",
                    "Hatsuboshi IDOL FESTIVAL": "H.I.F"}[parents[1]]
        elif kind == "オープニング":
            kind = "その他"
        return kind + ("・" if kind.isascii() else "") + uid
    if prefix == "SUP":
        return f"【{parents[0]}】{uid}"
    if prefix in ("PID", "EVT"):
        return parents[-1] + scene
    if prefix == "MAIN":
        return "初星" + parents[0].split("-")[0] + scene
    if prefix == "VIS":
        return scene.removeprefix("有村麻央の").removeprefix("頭部・顔　")
    raise ValueError(uid)


def index():
    names = {}
    by_line = {}
    with (CORPUS / "units.tsv").open(encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            uid = row["uid"]
            require(uid not in names, uid)
            names[uid] = label(row)
            start, end = (int(row[k][-5:]) for k in ("lid_start", "lid_end"))
            require(end - start + 1 == int(row["lines"]), uid)
            for n in range(start, end + 1):
                lid = f"{row['prefix']}-l{n:05d}"
                require(lid not in by_line, lid)
                by_line[lid] = uid
    require(len(set(names.values())) == len(names), "原典名が重複")
    print(f"索引 {len(names)}場面 {len(by_line)}行")
    return names, by_line


def assemble(original, names, by_line):
    for old, new in REPLACE.items():
        require(original.count(old) == 1 and new not in original, f"差し替え箇所を確認: {old}")
        original = original.replace(old, new)
    require(not LEAK.search(original), [s for s in original.splitlines() if LEAK.search(s)])
    require(original.count("〔") == original.count("〕") == len(BRACKET.findall(original)),
            "出典括弧の対応を確認")
    stats = Counter()

    def cite(bracket):
        last = None

        def insert(match):
            nonlocal last
            lid, tail = match.groups()
            first = by_line[lid]
            end = by_line[lid[:-5] + tail] if tail else first
            require(not tail or tail >= lid[-5:], match[0])
            group = (first, end)
            stats["行ID"] += 1
            if last == group:
                stats["連続省略"] += 1
                return match[0]
            last = group
            name = names[first]
            if first != end:
                stats["場面跨ぎ"] += 1
                name += "〜" + names[end]
            stats["原典名"] += 1
            return name + " " + match[0]

        return LID.sub(insert, bracket[0])

    body = BRACKET.sub(cite, original)
    print("出典", dict(stats), "置換", len(REPLACE))
    return "# " + TITLE + "\n\n" + body


def check_md(original, body, names, by_line):
    """完成品に実在する名前を読み、逆引きしたUIDと照合してから消す。"""
    lookup = {v: k for k, v in names.items()}
    token = "(?:" + "|".join(map(re.escape, sorted(lookup, key=len, reverse=True))) + ")"
    pattern = re.compile(f"(?:({token})(?:〜({token}))? )?" + LID.pattern)

    def strip(bracket):
        previous = None

        def verify(m):
            nonlocal previous
            left, right, lid, tail = m.groups()
            expected = (by_line[lid], by_line[lid[:-5] + (tail or lid[-5:])])
            actual = (lookup[left], lookup[right or left]) if left else previous
            require(expected == actual, f"原典名: {bracket[0]}")
            previous = actual
            return lid + ("〜" + tail if tail else "")

        require(len(pattern.findall(bracket[0])) == bracket[0].count("-l"), bracket[0])
        return pattern.sub(verify, bracket[0])

    restored = BRACKET.sub(strip, body.removeprefix("# " + TITLE + "\n\n"))
    for old, new in reversed(REPLACE.items()):
        require(restored.count(new) == 1, new)
        restored = restored.replace(new, old)
    require(restored == original and not LEAK.search(body), "原稿との不一致")
    print(f"原稿復元一致 {len(original):,}字、出典括弧 {len(BRACKET.findall(body))}組")


def additions(source):
    # 対象欄と根拠・引用を原文から採り、進行管理・執筆指示を除く。
    rows = [line.split(" | ")[1:] for line in source.splitlines()
            if line.startswith(("| 高 ", "| 中 ", "| 低 "))]
    tags = ("仮説｜A｜おでかけ｜担当", "解釈｜A・C・UNKNOWN｜名義とSide｜—",
            "未確認｜A｜同名場面｜—", "未確認｜A｜『初』・N.I.A｜—",
            "未確認｜UNKNOWN｜時系列・行事｜—", "解釈｜A・C・UNKNOWN｜表記｜—",
            "仮説｜A｜親愛度第25話｜月花", "解釈｜A｜親愛度第16〜20話｜—",
            "解釈｜A｜親愛度第17・30話｜莉波", "解釈｜A｜親愛度第6話｜担当・ことね")
    require(len(rows) == len(tags), "追加裁定の項目を確認")
    result = ["## 追加裁定", ""]
    for i, ((subject, decision), tag) in enumerate(zip(rows, tags)):
        note = decision.removesuffix(" |")
        if i == 0:
            note = "選択肢1に継続・負傷、選択肢2に中止を対応させるのは仮説。分岐ごとの結末は原典から確定できない。"
        elif i == 1:
            note = note.removeprefix("P2 の分離を承認する。")
        elif i == 3:
            note = "『初』の最終試験と模擬演習（R406）、N.I.Aの最終合格と大会続行（R403）は、それぞれ両方の記述を残す。どちらかを誤記とは決めない。"
        elif i == 4:
            note = "保留中の時系列・行事は未確認。"
        elif i == 5:
            note = "前者は同一系列と解釈する。後者の対応は〈仮説〉で、検索に限って使う。原文の表記は訂正しない。"
        elif i == 6:
            note = note.split("とし、置くとき")[0] + "にとどまる〔AFF-l01738〜01744、AFF-l01870〜01957〕。"
        elif i == 7:
            note = note.replace("書かれていないため、本文で使うときはその旨を添える", "書かれていない")
        require("P2 " not in note and "各章" not in note, note)
        result.extend([f"〈{tag}〉**{subject}**　{note}", ""])
        if i == 5:
            main = source.split("## 世界線 D（初星コミュ）の扱い\n\n")[1].split("\n")[0]
            result.extend(["〈解釈｜D｜初星コミュ｜—〉**世界線 D**　" + main, ""])
    return "\n".join(result)


def supplements(by_line):
    ids = []
    for src in sorted((CORPUS / "text").glob("*.md")):
        guide = (f"本体の出典から `{src.stem}-l` で始まる行IDを探す。範囲は両端を含む。  \n"
                 "見出しには場面ID（UID）がある。本文の行IDに続く「｜」の右が原文。  \n"
                 "タブ以降は付記。話者・分岐・伝達の判定は別冊2「裁定全件表」で確かめる。\n\n")
        dest = TEXT / src.name
        raw = read(src)
        write(dest, guide + raw)
        require(read(dest).removeprefix(guide) == raw, src)
        ids.extend(re.findall(r"^([A-Z]+-l\d{5})｜", raw, re.M))
    require(sorted(ids) == sorted(by_line), "別冊1と索引の行ID不一致")

    base = read(WORK / "analysis/00-rulings.md")
    extra = additions(read(WORK / "analysis/00-commander-decisions.md"))
    intro = ("# 別冊2　裁定全件表\n\n"
             "〈解釈｜UNKNOWN｜参照時｜—〉本体0.2と第1章で世界線と場面を選び、"
             "R番号で対象と根拠を引く。対象は適用行、根拠は前後・比較先を含む。"
             "範囲は両端を含む。引用は別冊1「行ID付き原文」で確かめる。"
             "判断に更新があるときは追加裁定を優先する。\n\n")
    base = intro + base.split("\n", 4)[4]
    base = re.sub(r"〈解釈｜UNKNOWN｜JSONL｜.*\n\n", "", base)
    for old, new in {
        "JSONLのtype": "分類記号", "00-worldlines": "本体第1章",
        "as_mao が true の2行": "R027・R028の2行",
        "原配置は source_empty_choice_lids、共通標識の直後は source_common_start_lid に残す。下表と branches は":
            "原配置は別冊1で確認する。下表は",
        "同じ no の result": "同じ番号の結果",
        "三案に共通する途中の返答は extra_common_lids。": "途中に三案共通の返答がある（R100）。",
        "P1の全心内文": "全心内文", "麻央名義のspeech ": "麻央名義の直接発話",
        "P3の抽出｜—〉kind が speech かつ is_mao または as_mao が真の行":
            "用例の範囲｜—〉麻央の直接発話（R027・R028を含む）",
        "P3の照合": "受聴の照合",
    }.items():
        base = base.replace(old, new)
    section = "## 多数行に適用する裁定の対象・根拠"
    require(base.count(section) == 1, section)
    result = base.replace(section, extra + "\n" + section)
    require(not LEAK.search(result), "別冊2に内部参照")
    require(sorted(re.findall(r"^\| (R\d{3}) ", result, re.M)) ==
            [f"R{i:03}" for i in range(1, 422)], "R番号の過不足")
    write(RULINGS, result)
    print("別冊2 421件＋追加", extra.count("\n〈"), "項目")


# この原稿のMarkdown。空行は区切り、表は1行1レコード、セル内の全角縦線は本文。
def blocks(body):
    for table, lines in itertools.groupby(body.splitlines(), lambda s: s.startswith("|")):
        if table:
            rows = [[x.strip(" ") for x in line[1:-1].split("|")] for line in lines]
            require(all(len(row) == len(rows[0]) for row in rows) and
                    all(re.fullmatch(":?-+:?", x) for x in rows[1]), rows[0])
            del rows[1]
            yield "table", rows
            continue
        for line in lines:
            if not line:
                continue
            head = re.match(r"^(#{1,4}) ", line)
            if head:
                value = line[head.end():]
                if value == TITLE:
                    yield "Title", value
                elif value == "目次":
                    yield "目次題", value
                else:
                    yield f"Heading {len(head[1])}", value
            elif line.startswith("- "):
                yield "List Bullet", line[2:]
            elif line.startswith("  - "):
                yield "List Bullet 2", line[4:]
            elif re.match(r"\d+\. ", line):
                yield "List Number", line
            else:
                yield "生成例" if line.startswith("【生成例】") else "Normal", line


def element(tag, **attrs):
    node = OxmlElement("w:" + tag)
    for key, val in attrs.items():
        node.set(qn("w:" + key), str(val))
    return node


def document():
    # 本文、メタデータ、関連ファイルは継承しない。使う段落・表スタイルだけを取り出す。
    doc = Document()
    ref = Document(REF)
    for name in ("Title", "Normal", "Heading 1", "Heading 2", "Heading 3", "Heading 4",
                 "List Bullet", "List Bullet 2", "List Number", "Table Grid",
                 "目次題", "目次章", "目次節", "表本文", "生成例"):
        if name in doc.styles:
            doc.styles[name].delete()
        doc.styles.element.append(deepcopy(ref.styles[name].element))
    section = doc.sections[0]._sectPr
    for tag in ("pgSz", "pgMar"):
        old = section.find(qn("w:" + tag))
        section.replace(old, deepcopy(ref.sections[0]._sectPr.find(qn("w:" + tag))))
    code = doc.styles.add_style("コード", WD_STYLE_TYPE.CHARACTER)
    code.font.name = "Consolas"
    code.font.color.rgb = RGBColor.from_string("302C34")
    props = doc.core_properties
    props.title = TITLE
    props.author = props.last_modified_by = props.comments = ""
    return doc


def link(p, run, target, internal=False):
    el = element("hyperlink")
    if internal:
        el.set(qn("w:anchor"), target)
    else:
        rid = p.part.relate_to(target, RT.HYPERLINK, is_external=True)
        el.set(qn("r:id"), rid)
        run.font.color.rgb = RGBColor.from_string("245782")
        run.underline = True
    el.append(run._r)
    p._p.append(el)


INLINE = re.compile(r"\*\*([^*]+)\*\*|`([^`]+)`|\[([^\]]+)\]\((https://[^)]+)\)")


def inline(p, s, header=False):
    pos = 0
    for match in INLINE.finditer(s):
        if match.start() > pos:
            run = p.add_run(s[pos:match.start()])
            if header:
                run.bold = True
        bold, code, title, url = match.groups()
        run = p.add_run(bold or code or title)
        if bold or header:
            run.bold = True
        if code:
            run.style = "コード"
        if url:
            link(p, run, url)
        pos = match.end()
    if pos < len(s):
        run = p.add_run(s[pos:])
        if header:
            run.bold = True


def plain(s):
    return re.sub(r"\[(.*?)\]\(https://[^)]+\)", r"\1", s.replace("**", "").replace("`", ""))


def widths(rows, total):
    # 全角換算の上位四分位で長文列を優先。索引はIDと数字が過度に折れないよう調整。
    def length(s):
        return sum(0.56 if unicodedata.east_asian_width(c) in "NaH" else 1 for c in plain(s))

    head = rows[0]
    n = len(head)
    if head[1] == "UID":
        weights = {5: [18, 12, 30, 13, 27], 6: [16, 11, 17, 16, 12, 28],
                   7: [15, 9, 18, 11, 24, 14, 9]}[n]
        if "話" in head:
            weights = [16, 11, 23, 8, 12, 30]
    elif "× 誤り" in head[1]:
        weights = [23, 17, 21, 39]
    else:
        weights = []
        for col in zip(*rows):
            data = sorted(map(length, col[1:]))
            typical = data[len(data) * 3 // 4]
            score = max(typical, min(12, length(col[0])), data[-1] * .25)
            weights.append(2 + score ** .62)
    result = [round(total * w / sum(weights)) for w in weights]
    result[-1] += total - sum(result)
    return result


def add_table(doc, rows, total):
    sizes = widths(rows, total)
    table = doc.add_table(rows=len(rows), cols=len(sizes))
    table.style = "Table Grid"
    table.autofit = False
    for col, size in zip(table.columns, sizes):
        col.width = Twips(size)
    pad = element("tblCellMar")
    for side in ("left", "right"):
        pad.append(element(side, w=60 if len(sizes) >= 5 else 90, type="dxa"))
    prop = table._tbl.tblPr
    prop.insert_element_before(pad, "w:tblLook")
    for i, (tr, values) in enumerate(zip(table.rows, rows)):
        # 短い行では誤答と訂正や索引のIDを同じページに保つ。長文行は分割可能。
        if all(len(s) * 180 <= 18 * (size - 180) for size, s in zip(sizes, values)):
            tr._tr.get_or_add_trPr().append(element("cantSplit"))
        if i == 0:
            tr._tr.get_or_add_trPr().append(element("tblHeader"))
        for cell, size, s in zip(tr.cells, sizes, values):
            cell.width = Twips(size)
            p = cell.paragraphs[0]
            p.style = "表本文"
            if i == 0:
                p.paragraph_format.keep_with_next = True
            inline(p, s, header=i == 0)


def new_numbering(doc):
    # python-docxの標準テンプレートのList Numberをリストごとに1から再開。
    numbering = doc.part.numbering_part.element
    abstract = numbering.num_having_numId(5).abstractNumId.val
    num = numbering.add_num(abstract)
    num.add_lvlOverride(ilvl=0).add_startOverride(1)
    return num.numId


def build_word(body):
    doc = document()
    section = doc.sections[0]
    width = section.page_width.twips - section.left_margin.twips - section.right_margin.twips
    targets = {s: f"section_{i}" for i, (kind, s) in enumerate(blocks(body))
               if kind in ("Heading 1", "Heading 2")}
    toc = False
    prev_section = None
    number = 0
    for kind, s in blocks(body):
        if kind == "table":
            add_table(doc, s, width)
            continue
        if kind == "Heading 1":
            toc = False
        if toc:
            name = plain(s)
            style = "目次節" if kind == "List Bullet" else "目次章"
            p = doc.add_paragraph(style=style)
            if style == "目次節" and prev_section is not None:
                prev_section.paragraph_format.keep_with_next = True
            prev_section = p if style == "目次節" else None
            link(p, p.add_run(name), targets[name], internal=True)
            continue
        p = doc.add_paragraph(style=kind)
        if kind == "目次題":
            toc = True
        if kind == "Title":
            p.paragraph_format.space_before = Twips(2778)
        if kind == "List Number":
            index, s = s.split(". ", 1)
            if index == "1":
                list_id = new_numbering(doc)
                number = 0
            number += 1
            require(number == int(index), s)
            num = p._p.get_or_add_pPr().get_or_add_numPr()
            num.get_or_add_ilvl().val = 0
            num.get_or_add_numId().val = list_id
        if kind in ("Heading 1", "Heading 2"):
            target = targets[s]
            ident = target.split("_")[1]
            p._p.append(element("bookmarkStart", id=ident, name=target))
            inline(p, s)
            p._p.append(element("bookmarkEnd", id=ident))
        else:
            inline(p, s)
    buf = BytesIO()
    doc.save(buf)
    # ZIPエントリーの現在時刻を除く。テンプレートの固定日時を含むXMLはそのまま。
    final = BytesIO()
    with ZipFile(buf) as src, ZipFile(final, "w") as dest:
        for name in sorted(src.namelist()):
            dest.writestr(ZipInfo(name), src.read(name), compress_type=ZIP_DEFLATED)
    write(WORD, final.getvalue())


def check_word(body):
    """ZIPから再読込。表も文書順に展開し、段落境界・行境界・セル境界を照合。"""
    with ZipFile(WORD) as package:
        root = ET.fromstring(package.read("word/document.xml"))
        props = ET.fromstring(package.read("docProps/core.xml"))
        require(not any(el.text for el in props if el.tag.endswith(("}creator", "}lastModifiedBy"))),
                "文書の作成者")
    w = {"w": nsmap["w"]}
    expected = []
    for kind, val in blocks(body):
        if kind == "table":
            expected.append([[plain(s) for s in row] for row in val])
        else:
            expected.append(plain(re.sub(r"^\d+\. ", "", val)))
    actual = []
    anchors, links = {}, {}
    counts = Counter()

    def content(p):
        return "".join(t.text or "" for t in p.iter(qn("w:t")))

    for node in root.find("w:body", w):
        if node.tag == qn("w:p"):
            s = content(node)
            counts["本文段落"] += 1
            for mark in node.findall("w:bookmarkStart", w):
                anchors[mark.get(qn("w:name"))] = s
            for link_node in node.findall("w:hyperlink", w):
                key = link_node.get(qn("w:anchor"))
                if key:
                    links[key] = content(link_node)
                    counts["目次"] += 1
                else:
                    counts["外部リンク"] += 1
            actual.append(s)
        elif node.tag == qn("w:tbl"):
            require(node.find("w:tr/w:trPr/w:tblHeader", w) is not None, "表頭の繰り返し")
            rows = [[content(cell) for cell in row.findall("w:tc", w)]
                    for row in node.findall("w:tr", w)]
            counts["表"] += 1
            counts["行"] += len(rows)
            counts["セル"] += sum(map(len, rows))
            actual.append(rows)
    require(links == anchors and len(links) == counts["目次"] > 0, "目次と見出しの不一致")
    for i, (a, b) in enumerate(itertools.zip_longest(actual, expected), 1):
        require(a == b, f"段落または表 {i} がMarkdownと不一致")
    require(len(root.findall(".//w:p", w)) == counts["セル"] + counts["本文段落"], "全段落数")
    text = content(root)
    require("**" not in text and "`" not in text and "](https://" not in text, "Markdown記号")
    print(f"Word本文一致 {len(text):,}字", dict(counts))


def kit_convert(source, target, profile):
    """soffice単体を起動できない環境用。LibreOfficeKitの公開C APIで同じWriterを使う。"""
    import ctypes as c
    program = Path(shutil.which("soffice")).resolve().parent
    lib = c.CDLL(str(program / "libmergedlo.so"), mode=c.RTLD_GLOBAL)
    ptr, string = c.c_void_p, c.c_char_p
    hook = lib.libreofficekit_hook_2
    hook.argtypes = [string, string]
    hook.restype = ptr

    # LibreOfficeKit / LibreOfficeKitDocumentの安定版の先頭3フィールド。
    class Office(c.Structure):
        _fields_ = [("size", c.c_size_t), ("destroy", c.CFUNCTYPE(None, ptr)),
                    ("load", c.CFUNCTYPE(ptr, ptr, string))]

    class Writer(c.Structure):
        _fields_ = [("size", c.c_size_t), ("destroy", c.CFUNCTYPE(None, ptr)),
                    ("save", c.CFUNCTYPE(c.c_int, ptr, string, string, string))]

    def api(obj, interface):
        if not obj:
            raise RuntimeError(interface.__name__)
        return c.cast(obj, c.POINTER(c.POINTER(interface))).contents.contents

    office = hook(bytes(program), profile.as_uri().encode())
    app = api(office, Office)
    doc = app.load(office, source.as_uri().encode())
    writer = api(doc, Writer)
    if not writer.save(doc, target.as_uri().encode(), b"pdf", None):
        raise RuntimeError("PDF export")
    writer.destroy(doc)
    app.destroy(office)


def export_pdf():
    pdf = PAGES / WORD.with_suffix(".pdf").name
    PAGES.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp)
        env = dict(os.environ, HOME=tmp, SAL_USE_VCLPLUGIN="svp")
        command = ["soffice", "-env:UserInstallation=" + (home / "profile").as_uri(),
                   "--headless", "--convert-to", "pdf", "--outdir", tmp, str(WORD)]
        proc = subprocess.run(command, env=env, capture_output=True, timeout=240)
        fresh = home / pdf.name
        if proc.returncode or not fresh.exists():
            print(f"soffice 終了値 {proc.returncode}、LibreOfficeKitで再試行", flush=True)
            # Kitの終了時にPythonと共有ライブラリの解放順が衝突しうるため専用プロセスで実行。
            subprocess.run([sys.executable, str(Path(__file__).resolve()), "--kit", tmp],
                           env=env, check=True, timeout=240)
        shutil.copyfile(fresh, pdf)
    return pdf


def check_pages(body):
    if not shutil.which("soffice"):
        print("soffice が見つからないためPDFと紙面画像は未確認")
        return
    pdf = export_pdf()
    if not shutil.which("pdftotext") or not shutil.which("pdftoppm"):
        print("PDF作成済み。紙面の特定・画像化にはpdftotextとpdftoppmが必要")
        return
    pages = subprocess.check_output(["pdftotext", "-layout", str(pdf), "-"]).decode().split("\f")
    if not pages[-1].strip():
        pages.pop()

    def compact(s):
        return re.sub(r"\s+", "", s)

    page_text = {n: compact(s) for n, s in enumerate(pages, 1)}
    print(f"PDF {pdf.stat().st_size:,} bytes {len(pages)}ページ")
    selected = {1}
    headings = [s for kind, s in blocks(body) if kind == "Heading 1"]
    tables = [t for kind, t in blocks(body) if kind == "table"]
    longest = max(tables, key=len)
    widest = max(tables, key=lambda t: len(t[0]))
    print(f"最長 {len(longest)}行、最多 {len(widest[0])}列")
    for title in ["目次"] + headings:
        hits = [n for n, s in page_text.items() if s.startswith(compact(title))]
        require(hits, title + " がPDFに見つからない")
        selected.add(hits[-1])
        if title == "目次":
            selected.add(hits[-1] + 1)
        print(title, hits[-1])

    # 見出し行の折り返しを避けるため、先頭の短い欄の連続で特定する。
    for title, header in [
        ("最多列", "".join(widest[0][:3])), ("最長", "".join(longest[0][:4])),
        ("VIS", "札・世界線UID解説の見出し"), ("生成例", "生成例　× 誤り"),
        ("生成例・三往復", "生成例　麻央の返答"),
    ]:
        hits = [n for n, s in page_text.items() if compact(header) in s]
        require(hits, title + " の表がPDFに見つからない")
        selected.update(hits)
        print(title, hits)
    for n in sorted(selected):
        subprocess.run(["pdftoppm", "-png", "-r", "120", "-singlefile", "-f", str(n),
                        "-l", str(n), str(pdf), str(PAGES / f"page-{n:03}")], check=True)
    for old in PAGES.glob("page-[0-9][0-9][0-9].png"):
        if int(old.stem[5:]) not in selected:
            old.unlink()
    print(f"紙面画像 {len(selected)}枚 {PAGES.relative_to(ROOT)}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="原稿と照合し、PDF・確認用画像を作る")
    parser.add_argument("--kit", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.kit:
        kit_convert(WORD, args.kit / WORD.with_suffix(".pdf").name, args.kit / "kit")
        os._exit(0)  # 文書とOfficeを明示的に解放済み。C++の終了処理を二重に走らせない。
    original = "\n".join(read(WORK / "drafts" / (name + ".md")) for name in CHAPTERS)
    names, by_line = index()
    body = assemble(original, names, by_line)
    write(MD, body)
    supplements(by_line)
    build_word(body)
    if args.check:
        body = read(MD)
        check_md(original, body, names, by_line)
        check_word(body)
        check_pages(body)


if __name__ == "__main__":
    main()

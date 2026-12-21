"""麻央名義の表記・文末・隣接話者を集計する。Python 3.10+、外部依存なし。"""
import csv
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "work"
DATA = ROOT / "corpus"
OUT = ROOT / "analysis/stats"
PREFIXES = ("AFF", "PRD", "SUP", "PID", "EVT", "MAIN")
P = "プロデューサー"


def read_jsonl(path):
    with path.open(encoding="utf-8") as f:
        return [json.loads(s) for s in f if s.strip()]


def write(name, header, rows):
    with (OUT / (name + ".tsv")).open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, delimiter="\t", lineterminator="\n")
        w.writerow(header.split())
        w.writerows(rows)


def rulings(records):
    additions, excluded = set(), set()
    for r in records:
        lids = r.get("lids") or r.get("lid", [])
        if isinstance(lids, str):
            lids = [lids]
        if r["type"] == "exclude_from_speech_examples" or r.get("exclude_from_speech_examples") is True:
            excluded.update(lids)
        if r["type"] == "speaker" and r.get("as_mao", r.get("speaker") == "麻央") is True:
            additions.update(lids)
    return additions, excluded


def alternatives(words):
    return "|".join(map(re.escape, sorted(set(words), key=lambda w: (-len(w), w))))


FIRST = re.compile(
    r"ボク(?!ササイズ|サー|シング)|ぼく|僕|わたくし|わたし|ワタシ|私(?!服|生活|財|物|立)|"
    r"あたし|アタシ|あたい|俺|おれ|(?<!フェ)オレ|おいら|オイラ|(?<![らわ])わし(?!い|て)|拙者|小生|"
    r"我々|われわれ|我ら|われら|(?<!怪)我(?=[がはもをのに])|余(?=[がはもをのに])"
)
SECOND = re.compile(r"キミ|きみ|(?<!暴)君(?!子)|あなた|アナタ|貴方|貴女|お前|おまえ|オマエ|"
                    r"あんた|アンタ|そなた|貴様|諸君|お主")
SELF = re.compile(r"自分|我ながら|(?:有村|悪村)?麻央(?:ちゃん先輩|ちゃん|さん|様)?")
NAMES = """ことね 莉波 黒井 四音 リーリヤ 撫子 月花 燕 星南 咲季 千奈 広 美鈴 佑芽
愁佳 おぼろ 芹菜 手毬 清夏 カナ 優 あさり先生 十王社長 学園長 アザッシー 花海咲季""".split()
ALIASES = "白草四音 白草月花 十王星南 姫崎 はつみ 龍月真希 土方 フランソワ".split()
TITLES = """プロデューサー プロ先輩 トレーナー 先生 生徒会長 副会長 会長 社長 先輩 後輩
お姫様 子猫ちゃん お嬢様 皆さん 皆様 みなさん みんな お母さん お父さん お姉ちゃん お姉さん
ママ お客さん メイドさん 店員さん お内裏様 お雛様""".split()


def address_pattern():
    with (DATA / "speakers.tsv").open(encoding="utf-8") as f:
        speakers = {r["speaker"] for r in csv.DictReader(f, delimiter="\t")}
    names = alternatives((speakers & (set(NAMES) - {"優", "広"})) | set(ALIASES))
    if "優" in speakers:
        names += r"|(?<!女)(?<!俳)優(?!勝|秀|雅|し)"
    if "広" in speakers:
        names += r"|広(?!い|がっ|報)"
    return re.compile(
        rf"(?P<name>{names})(?P<suffix>お嬢様|さん|ちゃん|くん|君|先輩|先生|会長|様|さま)?"
        rf"|(?P<title>{alternatives(TITLES)})(?!科|抱っこ)(?:さん|くん|ちゃん|先輩)?"
    )


VOCAB = re.compile(
    r"(?:カッコ|かっこ|格好)(?:いい|イイ|良い|よかった|よく|よさ|悪かった|悪い|悪く|つけ)|"
    r"(?:可愛|かわい)(?:い|く|かった|さ|すぎ)|カワイイ|王子(?:様|さま)?|プリンス|"
    r"王女様|お姫様|寮長|憧れ|理想|素のボク|ボクらし[いくさ]|一番星|ヒーロー|紳士|スマート|エスコート"
)
PAUSES = re.compile("…+|―+|っ|ッ")
EDGE = r"、。！？!?…―～♪☆『』()　\s"
REACT = re.compile(
    rf"(?:^|(?<=[{EDGE}]))(あ?はは+っ?|ふふ+っ?|フフ+ッ?|[あうえぇおん]+っ?|"
    rf"ふっ|はっ|はあ+っ?|へえ+|ふう+ん?|ふん|うわっ?|はいっ?|よし|ええ?っと|やあ|あれ|あの|おや)"
    rf"(?=$|[{EDGE}])"
)


def words(u, address):
    for item, pattern in (("一人称", FIRST), ("自己関連候補", SELF), ("二人称", SECOND),
                          ("語彙", VOCAB), ("感動詞・笑い", REACT)):
        for m in pattern.finditer(u):
            yield item, m[0], m.start(), m.end(), ""
    for m in address.finditer(u):
        form = "役職・集団等" if m["title"] else m["suffix"] or "敬称なし"
        yield "呼称", m[0], m.start(), m.end(), form
    for m in PAUSES.finditer(u):
        mark = m[0][0]
        value = mark * 2 if mark in "…―" and len(m[0]) >= 2 else mark
        yield "間・促音", value, m.start(), m.end(), str(len(m[0]))


STOP = re.compile(r"[。！？!?]+")
TRIM = "　 \t\n()。！？!?…―～♪☆"
POLITE = re.compile(
    r"(ませんでした|ません|ましょう|ました|ます|でした|でしょう|です|ください|下さい)"
    r"(?:けれども?|けど|から|もん|もの|し|が|ので|っけ|か)?(?:よね|よ|ね)?[ぁあぇえー]*$"
)
PLAIN = """じゃないか ではないか ないか じゃない だろうね だろう だろ かい だい たまえ
だよね だよ だね だな だぞ だって だっけ かな かなぁ よね ね よ さ だ なぁ な
じゃないの のか とか しか かも か ぞ の から けど って たい ない しよう と思う てる だった だろうか
のは けれど けれども ので ても なくて くて ていて
ないで なんて のに に を は が で と て も し る た う い""".split()
PLAIN_END = re.compile(r"(" + alternatives(PLAIN) + r")$")
NOUN = re.compile(r"(?:[一-龠々]+|[ァ-ヺ][ァ-ヺー]+|[0-9A-Za-z]+|こと|もの|ところ|つもり|はず|わけ|とき|ため|ひとり)$")
REACTION = re.compile(r"(?:う+ん?|あ+|え+|ん+|ふ+|あ?は+|はい|やあ|そう|どう|あれ|おや|よし|ありがとう|よろしく|ごめん|おはよう|こんにちは|お疲れ様|大丈夫|なるほど|ほんと|本当|もちろん|まさか|ただ|まね|まだ|嫌|好き|楽しみ|素敵|綺麗|失礼|さすが|あの|ほら|まあ|ちょっと|へえ|ふん|ううん|へぇ|そっか|そんなばかな|その|あのさあ|ごめんなさい|おやすみなさい|いえ|ええっと|えっと|こほん|はぁ|わあ|ねえ)")


def sentences(u):
    # 『』内の記号は外側の文を切らない。位置は常に未加工の utterance 基準。
    start = 0
    for m in STOP.finditer(u):
        if u.count("『", 0, m.start()) != u.count("』", 0, m.start()):
            continue
        yield start, m.end()
        start = m.end()
    if u[start:].strip("() 　"):
        yield start, len(u)


def ending(sentence, address):
    s = sentence.strip(TRIM)
    if not s.strip("、"):
        return "記号のみ", "", ""
    tail = ""
    head, sep, last = s.rpartition("、")
    if sep and head.strip(TRIM) and (address.fullmatch(last.strip(TRIM)) or last == "キミ"):
        s, tail = head.rstrip(TRIM), last
    if s.endswith("、"):
        return "読点止め", "", tail
    s = s.rstrip("っッ").rstrip(TRIM)
    if not s:
        return "っ", "", tail
    if m := POLITE.search(s):
        return m[0], "依頼" if m[1] in ("ください", "下さい") else "丁寧", tail
    part = re.split("[、…―　 ]+", s)[-1]
    if address.fullmatch(part) or part in ("キミ", "ボク", "あなた"):
        return "呼称・人称", "", tail
    if s.endswith("どうぞ"):
        return "どうぞ", "", tail
    if REACTION.fullmatch(part):
        return "応答・感動等", "", tail
    if s.endswith(("お母さ", "お父さ")):
        return "中断", "", tail
    if NOUN.search(s):
        return "体言止め候補", "", tail
    if m := PLAIN_END.search(s):
        return m[0], "", tail
    return "その他", "", tail


def context(rows, i, step):
    row = rows[i]
    j = i + step
    while 0 <= j < len(rows):
        other = rows[j]
        if (row["uid"] != other["uid"] or row["branch"] != other["branch"]
                or other["kind"] not in ("speech", "monologue")):
            break
        if other["kind"] == "speech" and not other["is_mao"]:
            return other["speaker"], other["lid"]
        j += step
    return "", ""


def target(before, after, u, address):
    if not before and not after:
        return "不明", "なし"
    if before and after and before != after:
        return "不明", "前後相違"
    who = before or after
    if who == "？？？":
        return "不明", "匿名"
    confidence = "前後一致" if before and after else "前のみ" if before else "後のみ"
    if who.endswith("トレーナー"):
        who = "トレーナー"
    elif who in ("クラス全員", "生徒たち"):
        who = "一同"
    elif who.startswith(("新入生", "1年生")):
        who = "後輩"
    # 名指しが別人なら、隣接だけから宛先を決めない。
    for m in address.finditer(u):
        name = m["name"] or m["title"]
        if name not in NAMES + [P] or name == who:
            continue
        left, right = u[:m.start()], u[m.end():]
        if (not left or left[-1] in "、。！？…―　 ") and (
                not right or right[0] in "、。！？" or right.startswith("は、どう思")):
            return "不明", "呼称相違"
    return who, confidence


def scopes(r):
    return (("prefix", r["prefix"]), ("file", r["file"]), ("uid", r["uid"]))


TABLES = {"行": "lines", "一人称": "first_person", "自己関連候補": "first_person",
          "二人称": "second_person", "呼称": "names", "語彙": "vocabulary",
          "間・促音": "reactions", "感動詞・笑い": "reactions",
          "文末": "endings", "末尾促音": "endings", "推定宛先": "addressees"}


INDEX = "item value lid kind prefix uid file branch_group branch_no target confidence start end detail style"
EXAMPLE = INDEX + " tail previous previous_lid next next_lid match utterance"
TARGET = INDEX.split().index("target")
STYLE = INDEX.split().index("style")
CONFIDENCE = INDEX.split().index("confidence")


def collect(rows, excluded):
    address = address_pattern()
    counts = defaultdict(Counter)
    first = {}
    rates = defaultdict(Counter)
    examples = defaultdict(list)
    omitted = []
    for i, r in enumerate(rows):
        if not r["is_mao"] or r["kind"] not in ("speech", "monologue"):
            continue
        lid, u, kind = r["lid"], r["utterance"], r["kind"]
        eligible = lid not in excluded
        before = after = ("", "")
        who, certainty = "心内", "対象外"
        if kind == "speech":
            before, after = context(rows, i, -1), context(rows, i, 1)
            who, certainty = target(before[0], after[0], u, address)
        branch = r["branch"]
        common = [lid, kind, r["prefix"], r["uid"], r["file"],
                  branch["group"] if branch else "", branch["no"] if branch else "",
                  who, certainty]

        def add(item, value, start=0, end=len(u), detail="", style="", tail=""):
            for scope in scopes(r):
                key = (*scope, item, value)
                counts[key][kind] += 1
                first.setdefault((key, kind), lid)
                if eligible:
                    counts[key]["example_" + kind] += 1
                    first.setdefault((key, "example_" + kind), lid)
            row = [item, value, *common, start, end, detail, style]
            if eligible:
                examples[TABLES[item]].append([*row, tail, *before, *after, u[start:end], u])
            else:
                omitted.append(row)

        add("行", "全行")
        if kind == "speech":
            add("推定宛先", who, detail=certainty)
        for hit in words(u, address):
            add(*hit)
        for start, end in sentences(u):
            sentence = u[start:end]
            value, style, tail = ending(sentence, address)
            add("文末", value, start, end, style=style, tail=tail)
            if m := re.search(r"[っッ]([！？!?。]+)?[) 　]*$", sentence):
                add("末尾促音", m[0].rstrip(") 　"), start, end)
            if kind != "speech" or value == "記号のみ":
                continue
            for scope in scopes(r):
                c = rates[(*scope, who)]
                c["sentences"] += 1
                c["polite"] += style == "丁寧"
                c["request"] += style == "依頼"
                if eligible:
                    c["examples"] += 1
                    c["example_polite"] += style == "丁寧"
                    c["example_request"] += style == "依頼"
    return counts, first, rates, examples, omitted


def pct(a, b):
    return f"{100 * a / b:.2f}" if b else ""


def export(rows, counts, first, rates, examples, omitted):
    order = dict.fromkeys(s for r in rows for s in scopes(r))
    rank = {s: i for i, s in enumerate(order)}
    tables = defaultdict(list)
    for key in sorted(counts, key=lambda k: (k[0], rank[k[:2]], k[2], -counts[k]["speech"], k[3])):
        c = counts[key]
        cols = ("speech", "monologue", "example_speech", "example_monologue")
        tables[TABLES[key[2]]].append([*key, *(c[t] for t in cols), *(first.get((key, t), "") for t in cols)])
    for scope in order:
        if (*scope, "行", "全行") not in counts:
            tables["lines"].append([*scope, "行", "全行", 0, 0, 0, 0, "", "", "", ""])
    for name in sorted(set(TABLES.values())):
        write(name, "scope key item value speech monologue example_speech example_monologue "
              "speech_lid monologue_lid example_speech_lid example_monologue_lid", tables[name])
        write("examples_" + name, EXAMPLE, examples[name])
    write("excluded_index", INDEX, omitted)
    by_target = Counter()
    leads = {}
    for table in examples.values():
        for row in table:
            item, value, lid, kind, prefix = row[:5]
            if kind == "speech" and item != "推定宛先":
                key = (prefix, row[TARGET], item, value)
                by_target[key] += 1
                leads.setdefault(key, lid)
    write("by_target", "prefix target item value example_speech example_speech_lid",
          ([*key, n, leads[key]] for key, n in sorted(by_target.items())))

    data = []
    for key, c in rates.items():
        data.append([*key, c["sentences"], c["polite"], c["request"], pct(c["polite"], c["sentences"]),
                     c["examples"], c["example_polite"], c["example_request"], pct(c["example_polite"], c["examples"])])
    write("politeness", "scope key target sentences polite requests percent examples example_polite "
          "example_requests example_percent", data)


def report(counts, first, rates, examples, loaded, added):
    def key(s, item, value):
        return ("prefix" if s in PREFIXES else "uid", s, item, value)

    def number(s, item, value, column="speech"):
        return counts.get(key(s, item, value), {}).get(column, 0)

    def total(item, value, column="speech"):
        return sum(number(p, item, value, column) for p in PREFIXES)

    def cite(s, item, value, column="example_speech"):
        return first.get((key(s, item, value), column), "—")

    def table(header, lines):
        return "\n".join("| " + " | ".join(map(str, row)) + " |"
                         for row in [header, ["---"] * len(header), *lines])

    def summary(fields):
        return table(["区分", *(value for _, value in fields)],
                     [[p, *(number(p, *f) for f in fields)] for p in PREFIXES])

    def comparison(item, value, groups):
        result = []
        for s in groups:
            n = number(s, item, value)
            count = number(s, item, value, "example_speech")
            ref = cite(s, item, value) if count else cite(s, item, value, "speech")
            result.append(f"{s} {n}件（用例{count}件）" + (f"〔{ref}〕" if n else ""))
        return f"| {item}・{value} | " + " → ".join(result) + " |"

    line = ("行", "全行")
    volume = [[s, *(number(s, *line, t) for t in ("speech", "monologue", "example_speech")),
               *(number(s, item, value) for item, value in
                 (("一人称", "ボク"), ("二人称", "キミ"), ("二人称", "あなた"), ("呼称", P)))]
              for s in PREFIXES]
    volume.append(["合計", *map(sum, zip(*(row[1:] for row in volume)))])
    switches = []
    for p, who in (("AFF", P), ("AFF", "莉波"), ("PRD", P), ("SUP", "莉波"),
                   ("SUP", "ことね"), ("PID", P), ("EVT", "莉波"), ("MAIN", "ことね")):
        c = rates.get(("prefix", p, who), Counter())
        n, d = c["example_polite"], c["examples"]
        lead = next((x[2] for x in examples["endings"]
                     if x[0] == "文末" and x[4] == p and x[TARGET] == who and x[1] != "記号のみ"
                     and (not n or x[STYLE] == "丁寧")), "—")
        switches.append([p, who, n, d, pct(n, d) if d else "—", lead])
    speech, eligible = total(*line), total(*line, "example_speech")
    confidence = Counter(row[CONFIDENCE] for row in examples["addressees"])
    unknown = total("推定宛先", "不明", "example_speech")
    status = ("裁定を適用。追加 " + str(len(added)) + " 行" +
              ("〔" + "、".join(sorted(added)) + "〕" if added else "")) if loaded else "裁定ファイルなし。用例は全件暫定"
    differences = [
        ("呼称", P, ["PRD", "SUP"]),
        ("文末", "かい", ["PRD", "SUP", "EVT"]),
        ("語彙", "王子様", ["AFF", "SUP"]),
        ("二人称", "あなた", ["AFF-01", "AFF-04", "AFF-19", "AFF-24", "AFF-25"]),
        ("二人称", "キミ", ["AFF-22", "AFF-23", "AFF-24", "AFF-25"]),
        ("一人称", "ボク", ["AFF-32", "AFF-33"]),
        ("語彙", "王子様", ["AFF-03", "AFF-15", "AFF-16"]),
    ]
    text = f"""# 有村麻央の話法集計

リポジトリ直下で `python3 tools/speech_stats.py` を実行。Python 3.10 以上の標準ライブラリのみ。UTF-8、LF。README も再生成する。

## 1　収録量と主な表記

〈事実｜UNKNOWN｜収録順｜—〉{status}。直接発話 {speech} 行のうち、用例欄に収録したのは {eligible} 行、除外は {speech - eligible} 行。心内文は {total(*line, 'monologue')} 行で、直接発話に含めない。以下の語・文末は特記がない限り**直接発話全体の延べ出現数**。表頭の語は検索値。です・ますの列は完全一致で、ですね等は別集計。各値の初出 lid は対応する集計表に収録。

{table(["接頭辞", "発話行", "心内行", "用例発話行", "ボク", "キミ", "あなた", P + "（敬称なし）"], volume)}

〈事実｜UNKNOWN｜—｜—〉一人称候補のうちボクは全発話で {total('一人称', 'ボク')} 件、用例で {total('一人称', 'ボク', 'example_speech')} 件。ほかに俺 {total('一人称', '俺')} 件〔SUP-l00846〕、わたし {total('一人称', 'わたし')} 件〔PID-l00819〕を検出。前者は直後に役名が出る〔SUP-l00847〜SUP-l00849〕。後者は母との場面〔PID-l00818〜PID-l00822〕。両表記の用例欄は計 {sum(total('一人称', v, 'example_speech') for v in ('俺', 'わたし'))} 件。呼称のプロデューサーくんは {total('呼称', P+'くん')} 件〔AFF-l02542、PID-l00584〕、プロデューサーさんは {total('呼称', P+'さん')} 件〔EVT-l02910、EVT-l02932、EVT-l02988、EVT-l03057〕。

{summary([("語彙", v) for v in "カッコいい カッコイイ かっこいい 可愛い かわいい カワイイ 王子様 プリンス".split()])}

{summary([("文末", v) for v in "さ だろう かい たまえ だよ だね かな よね です ます".split()])}

{summary([("感動詞・笑い", v) for v in "ふふ ふふっ あはは えっ う あ".split()] + [("間・促音", v) for v in ("……", "――", "っ")])}

### 原典と話数で差が出る箇所

〈事実｜UNKNOWN｜接頭辞・話別｜—〉矢印は比較順。各区分の代表 lid を一つずつ示す。0件は当該区分にその表記がない。分量、場面、分岐数が異なるので、恒久的な口調の変化や人物の同一性は推定しない。

| 検索値 | 直接発話の件数（うち用例）と代表 lid |
| --- | --- |
{chr(10).join(comparison(*d) for d in differences)}

### 推定宛先別の丁寧語

〈仮説｜UNKNOWN｜—｜隣接話者〉**用例発話だけ**の抜粋。全 {eligible} 行のうち前後一致 {confidence['前後一致']} 行、前のみ {confidence['前のみ']} 行、後のみ {confidence['後のみ']} 行、不明 {unknown} 行。不明には前後相違・匿名・隣接なし・呼称相違を含む。

分母には応答、呼称だけの文、言いさしも含む。代表 lid は丁寧語があればその先頭、0件なら分母の先頭。接頭辞内の別カード・Side の相手が同一とは限らない。

{table(["接頭辞", "推定宛先", "丁寧語文", "対象文", "割合 (%)", "代表 lid"], switches)}

## 2　件数を用例までたどる

〈解釈｜UNKNOWN｜集計手順｜—〉`work/corpus/corpus.jsonl` の6接頭辞から、is_mao が真の speech と monologue を分けて読む。`rulings.jsonl` があれば type=speaker で as_mao=true の対象 lids を集合で加える。type=exclude_from_speech_examples の対象は例示から外す。evidence の行を対象に加えない。他の裁定による再掲・回想・分岐の解釈は自動反映しない。**用例欄も文脈の確認が必要**。引用前に `work/corpus/text/` と裁定、世界線は [00-worldlines.md](../00-worldlines.md) を参照する。

| 集計 TSV | 数える単位 |
| --- | --- |
| lines | 行。該当なしの UID も0行として収録 |
| first_person / second_person / names | 一人称・自己関連候補 / 二人称 / 人名・役職等の表記 |
| vocabulary / reactions | 自己像関連の語彙 / 感動詞・笑い、間・促音 |
| endings | 文末で1文1件。末尾促音は別項目で併記 |
| addressees | 直接発話1行につき宛先候補一つ |
| by_target | 用例発話を接頭辞・推定宛先・項目・値で集計 |
| politeness | 推定宛先別の丁寧語文数・対象文数・割合と依頼形の文数 |

- 基本表の scope と key は prefix（接頭辞）、file（原典ファイル）、uid（話・場面）の三通り。同じ出現を各粒度で数える。粒度をまたいで合算しない。PRD は7ファイル、AFF は10.5話と幕間を含む39区分。語彙の推移は vocabulary.tsv の uid を units.tsv の収録順で読む。該当する値の行がなければ0件。分岐はすべて収録順で数え、選択肢自体は対象外。
- speech / monologue は全件、example_speech / example_monologue は用例収録分。各列の _lid は最初の該当行。全件列の lid には用例除外分もある。原文の引用には用例列を使う。
- 例として、second_person.tsv の scope=uid、key=AFF-23 の二人称・キミを調べるには、examples_second_person.tsv を uid=AFF-23、kind=speech、item=二人称、value=キミで絞る。各行が1件。同一 lid の反復も位置で分ける。by_target.tsv は該当項目の examples 表で prefix と target も絞る。
- examples_*.tsv の utterance は空白・括弧・記号を保持。match はその中の start 以上 end 未満（0始まりの文字位置）。branch_group / branch_no はコーパスの分岐。除外分は本文を出さず excluded_index.tsv に同じキーと位置だけを残す。全件は両者を合わせて検算できる。
- politeness.tsv は examples_endings.tsv の item=文末、kind=speech、value が記号のみ以外を対象にする。examples が分母、style=丁寧 が example_polite、style=依頼 が example_requests。example_percent は丁寧語文数÷対象文数×100、小数第2位まで、分母0は空欄。sentences / polite / requests / percent は除外分込み。文のない組は省略。

"""
    (OUT / "README.md").write_text(text + RULES + REVIEW, encoding="utf-8", newline="\n")


RULES = """## 3　検出と分類の規則

〈解釈｜UNKNOWN｜機械分類｜—〉表記を正規化せず、項目ごとに正規表現で左から非重複検索する。異なる項目間では同一箇所が重なり得る。原文から抜いた文や発話には必ず同じ行の lid を併記する。

### 人称・呼称・語彙

- 一人称はボク・ぼく・僕、私・わたし・わたくし・ワタシ、あたし系、俺・おれ・オレ、おいら系、わし・拙者・小生・我々・我ら・我・余など。複数や派生形でも基部を1件とする。ボクササイズ等〔PRD-l00611〕、私服〔AFF-l00287〕・私生活〔SUP-l01435〕・私財〔SUP-l00108〕、カフェオレ〔AFF-l00449〕、紛らわしい〔PRD-l01769〕、ふわふわしてる〔PID-l00050〕、怪我〔AFF-l00861〕などを前後の文字で除く。うちは所属・時間の用法〔AFF-l00354、AFF-l00556〕があり採らない。自分・我ながら・麻央を含む名乗り等は指示対象が一定しないので自己関連候補に分ける。
- 二人称はキミ・きみ・君、あなた系、お前系、あんた系、そなた・貴様・諸君・お主。君子〔AFF-l01996〕と暴君〔PRD-l00572〕は除く。キミたちもキミに1件。劇や朗読の表記も全件には残る。
- 呼称は speakers.tsv の話者名とスクリプトの固有名・役職候補 NAMES の共通部分を基に、白草四音・白草月花・十王星南・姫崎など原文中の姓名、姓、話者欄にない名前を補う。長い表記から照合し、さん・ちゃん・くん・君・先輩・先生・会長・様・さま・お嬢様を結合。detail は付加した敬称、敬称なし、または役職・集団等。プロデューサー科〔PID-l00562〕、広い・広がっ・広報、女優・俳優・優勝・優秀・優雅・優し、お姫様抱っこを除外。**敬称なしは表記上の分類**。他人の話題、名詞の一部、集団への言及も含み、本人への呼び捨てとは限らない。
- 語彙はカッコ・かっこ・格好に続くいい／イイ／良い／よく／よかった／よさ／悪い等、可愛・かわいの活用とカワイイ、王子様・王子さま・王子、プリンス、憧れ・理想・寮長・一番星・ボクらしさ等を表記別に検索。複合語も含む。作品名や他人の形容も入るため、本人の自己評価の件数には使わない。

### 文末・間

- 発話ごとに『』の外の句点・感嘆符・疑問符（半角 ! ? を含む）の連続で区切り、残りも1文とする。心内文の外側の括弧だけが残ったときは捨てる。省略符、ダッシュ、読点では分割せず、行またぎの接続もしない。文末判定のときだけ両端の空白・括弧・句点・疑問符・感嘆符・…・―・～・♪・☆を外す。
- 記号だけ、読点止め、単独の促音を区別。最後の読点後が呼称またはキミだけなら tail に分け、前の部分を判定〔AFF-l00068〕。末尾のっ・ッを外して語尾を見る一方、発話上のっ！等は item=末尾促音 に記号列ごと記録する。
- 丁寧語はです・でした・でしょう・ます・ました・ません・ませんでした・ましょうに、けど・から・し・が・ので・っけ・か等と、よね・よ・ね等を伴う末尾。連続する語尾を保持し、ですよねをねやですに重複計上しない。ください・下さい系は丁寧な依頼として別計上。丁寧語率はです・ます系に限る。文中の敬語・尊敬語・謙譲語・倒置・特殊な伸ばしは拾いきれず、残りすべてを常体とはみなせない。
- 呼称・人称、どうぞ、応答・感動等、中断（お母さ等）を先に分ける。体言止め候補は末尾が漢字、片仮名2字以上（長音を含む）、英数字、こと・もの・つもり等。形態素解析を行わず、形容動詞語幹や言いさしも入り得る。残りはじゃないか／ないか、かい、だろう、だよね／だね／だ、さ、たまえ等を長い順に判定。単独の文字も表記として分類し、不一致はその他。語尾から役柄や意図は決めない。
- 感動詞・笑いは行端・空白・句読点・…・―・括弧等に挟まれた候補を数える。ふふ／ふふっ、あはは／はは、えっ／ええっ等を区別。う・あには言い直しの断片も含む。…と―は同じ記号の連続を1件とし、2文字以上は……・――に集約、実長は detail。っ・ッは各1文字を1件とし、語中の促音も含む。発声の回数は推定しない。

### 宛先の近似

〈仮説｜UNKNOWN｜発話行ごと｜—〉同一 UID・同じ branch 内で前後の最寄りの他者の直接発話を見る。麻央の連続発話と心内文を飛ばし、地の文、見出し、分岐表示、復帰標識で止める。previous / next と各 lid に根拠を残す。

- confidence は前後一致を最も強い手掛かり、前のみ・後のみを片側の手掛かりとする。前後相違、なし、匿名は不明。新入生・1年生は後輩、各種トレーナーはトレーナー、クラス全員・生徒たちは一同に寄せる。一般生徒等の学年は補わない。
- 区切り位置に別の登録名またはプロデューサーがあり、直後が句読点・行末・「は、どう思」に相当する問い〔AFF-l00398〕なら呼称相違として不明に戻す。呼称だけから別人を宛先に指定しない。心内文は対象外。
- 〈未確認｜UNKNOWN｜—｜—〉複数人での会話、独り言、回想・再掲、途中での相手変更、選択肢への返答では外れ得る。前後一致も確率や受聴の証明ではない。推定が不明でも発話そのものの表記は数える。

"""

REVIEW = """## 4　目視確認の記録

〈事実｜UNKNOWN｜初回検証時｜—〉裁定適用後の examples 表を項目別に生成順のまま並べ、Python の random.Random(20261221) 一つで次の表の順に sample を実行。計20件を無作為抽出し、原文・一致箇所、宛先は前後の発話も読んだ。以下は検証時の固定記録。再実行後の別コーパスや新しい裁定に対する再確認を意味しない。

| 項目 | 件数 | lid と確認結果 |
| --- | ---: | --- |
| 一人称 | 2 | AFF-l00458、EVT-l00707 ともボク |
| 二人称 | 2 | AFF-l00821、SUP-l00042 ともキミ |
| 呼称 | 3 | AFF-l01607 はプロデューサー、SUP-l00146、SUP-l00186 は莉波。最後は助詞の前の人名 |
| 語彙 | 2 | AFF-l00623、AFF-l00239 とも王子様 |
| 感動詞・笑い | 2 | AFF-l02375 は最初のはあ、PRD-l00211 ははい |
| 文末 | 6 | EVT-l02290 第1文はどうぞ、EVT-l02859 はって、PID-l00583 はでしたからね、PID-l00839 は体言止め候補、PRD-l00539 はますよ、EVT-l01215 第2文はかな |
| 推定宛先 | 3 | AFF-l02120 は前後のプロデューサー〔AFF-l02118、AFF-l02124〕、PRD-l00079 は前のみ同話者〔PRD-l00075〕、EVT-l02845 は前後の燕〔EVT-l02844、EVT-l02846〕 |

〈解釈｜UNKNOWN｜検証時｜—〉初回は「どうぞ。」〔EVT-l02290〕の末字を終助詞ぞに誤分類した1件を確認。どうぞを優先する規則に変え、同形の7件と抽出20件を再確認。修正後は20件とも判定規則と整合。宛先3件は隣接条件との一致を確認したもので、EVT-l02845 の独話の可能性等は残る。この小標本から全体の精度は推計しない。
"""


def main():
    rows = [r for r in read_jsonl(DATA / "corpus.jsonl") if r["prefix"] in PREFIXES]
    path = DATA / "rulings.jsonl"
    loaded = path.exists()
    additions, excluded = rulings(read_jsonl(path) if loaded else [])
    added = []
    for row in rows:
        if row["lid"] in additions and not row["is_mao"] and row["kind"] in ("speech", "monologue"):
            row["is_mao"] = True
            added.append(row["lid"])
    counts, first, rates, examples, omitted = collect(rows, excluded)
    OUT.mkdir(parents=True, exist_ok=True)
    export(rows, counts, first, rates, examples, omitted)
    report(counts, first, rates, examples, loaded, added)


if __name__ == "__main__":
    main()

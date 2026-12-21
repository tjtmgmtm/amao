"""P1 は読み取り専用。P2 の裁定データと人向けの表を同じレコードから生成する。"""

import json
import re
import sys
from collections import Counter
from pathlib import Path

sys.dont_write_bytecode = True
import p2_aff_prd
import p2_branches
import p2_others

WORK = Path(__file__).resolve().parents[1] / "work"
TITLES = {
    "unit_order": "話の位置・進行順",
    "duplicate_scene": "重複場面と出現条件",
    "notation": "表記と照合キー",
    "speaker": "話者が疑問符の行",
    "branch_scope": "選択肢と本文・共通再開",
    "exclude_from_speech_examples": "通常の対人話法から外す行",
    "not_heard_by_mao": "麻央の非聴取・聴取保留",
    "other": "再掲・場面限定・食い違いなど",
}


def world(row):
    p = row["prefix"]
    if p == "PID":
        return "A" if row["uid"] <= "PID-030" else "C"
    if p == "EVT":
        return "UNKNOWN" if row["uid"] < "EVT-041" else "A" if row["uid"] <= "EVT-043" else "C"
    return {"AFF": "A", "PRD": "A", "SUP": "B", "MAIN": "D", "VIS": "UNKNOWN"}[p]


def ids(prefix, *items):
    return [f"{prefix}-l{n:05d}" for item in items
            for n in (range(item[0], item[1] + 1) if isinstance(item, tuple) else [item])]


def speaker_rulings(rows):
    result = []

    def decide(uid, evidence, note, label="解釈", *, include=False, subset=None):
        prefix = uid.split("-")[0]
        context = ids(prefix, *evidence)
        for row in rows:
            if row["uid"] != uid or row["speaker"] != "？？？":
                continue
            if subset is not None and int(row["lid"][-5:]) not in subset:
                continue
            verb = "麻央の発話として扱う。" if include else "麻央の発話として扱わない。"
            result.append(dict(type="speaker", lids=[row["lid"]], label=label, as_mao=include,
                               evidence=context, decision=verb + note, applies="話者・話法・集計"))

    decide("AFF-01", [(9, 17), 24, 1539, 1544],
           "腕をひねった相手を生徒が麻央と呼び、そのまま本人が制止を続ける。第21話にも麻央名義で同じ二句。原話者欄は維持。",
           include=True)
    decide("AFF-13", [(978, 985)], "来訪側の気配。麻央の問いと四音の登場だけでは、無言の一行の話者を絞れない。", "未確認")
    decide("AFF-16", [(1243, 1246), 1315, 1324],
           "四音の敗北を外から見た側。後の月花の来訪理由と符合するが、固有名は保留。", "仮説")
    decide("AFF-18", [(1312, 1316)], "四音を叱る声を月花名義が引き継ぎ、四音が姉と呼ぶ。")
    decide("AFF-21", [(1538, 1549), 1553], "寮で麻央が制止する相手。攻撃をかわし、直後に社長が名乗る。")
    decide("AFF-23", [(1702, 1708)], "支払えず慌てる相手を麻央が四音と呼び、四音が答える。")
    decide("AFF-37-EX", [(2856, 2859)], "愁佳が芹菜と呼び、芹菜名義で注意を続ける。", subset={2856})
    decide("AFF-37-EX", [(2865, 2874)], "新しい一番星を見ている側。末尾の呼びかけの主と宛先の身元は未確認。", "未確認",
           subset=range(2871, 2875))
    for uid, evidence in (
        ("PID-037", [(1646, 1650), (1657, 1660), (1672, 1676)]),
        ("PID-038", [(1686, 1698), 1700, 1704, 1712, 1713, 1717, 1733]),
        ("PID-039", [(1729, 1734), 1748]),
    ):
        decide(uid, evidence, "莉波の夢の中で発見され、記憶を取り戻して名乗る側の声。麻央は別の立場で登場する。")
    decide("EVT-002", [(134, 141)], "注文を受ける声に麻央が気付き、店側の清夏を呼ぶ。")
    decide("EVT-020", [(1445, 1452)], "直後に麻央と星南それぞれの叫び。先行する声は二人のどちらとも、他の声とも確定しない。", "未確認")
    decide("EVT-039", [(2594, 2600), (2605, 2610)], "莉波が案内する相手。星南の父と気付き、社長名義に移る。")
    decide("EVT-042", [(2762, 2768)], "燕が麻央を起こし、別表示の掛け声に麻央が応じる。声の主の特定は保留。", "未確認")
    decide("EVT-046", [(3030, 3037)], "直後に燕と麻央が襲われた女性に気付く。悲鳴の主を名指す根拠はない。", "未確認")
    decide("MAIN-001", [(19, 30)], "入学式に遅れた本人が佑芽と名乗る。")
    decide("MAIN-002", [(99, 103)], "佑芽が姉と呼び、咲季が応じる。")
    decide("MAIN-003", [(195, 205), 211], "事務所で待っていたことねと手毬が名乗りなしに話し始める。二人の声の切れ目を話法集計に使わない。")
    decide("MAIN-011", [(709, 721), (2986, 2990)], "手毬が思い返す仲間の言葉。呼称だけで各行の個人名を補わない。", "未確認")
    decide("MAIN-013", [(856, 864), 2987], "手毬の胸をよぎる以前の約束。呼称だけで話者確定はしない。", "未確認")
    decide("MAIN-021", [(1486, 1496), (2986, 2990)], "ことねの回想。手毬が解散したユニットの相手を示唆。")
    decide("MAIN-033", [(2310, 2320)], "迷っている担当に声をかけた本人が莉波と名乗る。")
    return result


def editorial(rows):
    out = []

    def add(kind, label, target, evidence, decision, applies):
        out.append(dict(type=kind, label=label, lids=target, evidence=evidence,
                        decision=decision, applies=applies))

    def order(prefix, target, evidence, decision, label="解釈"):
        add("unit_order", label, ids(prefix, *target), ids(prefix, *evidence), decision,
            "00-worldlines・時点と既往")

    order("AFF", [733], [732, 733, 736, 742, 750, 753, 764, 765],
          "AFF-10.5を独立話として採用。第10話の自己受容を受け、大型大会を予告する第11話前の橋渡し。大会名の提示は第11話。")
    order("AFF", [2851, 2852], [2748, 2750, 2792, 2829, 2851, 2852, 2859, 2866, 2869],
          "AFF-37-EXを独立幕間として採用。第37話の後に掲載。優勝ライブ直後の授与式舞台裏で、36〜37話周辺。37話末より後とは決めず、会話の正確な先後は未確認。")
    for prefix, count, note in (
        ("AFF", 37, "整数話は1〜37が各一回。この順を維持し、二つの追加見出しで繰り下げない。"),
        ("PID", 51, "17カードごとに第1〜3話。カードごとに番号を読み直す。"),
        ("EVT", 46, "冒頭8イベントは各1〜5話、末尾のユニットイベントはSideをまたいで1〜6話の通し番号。掲載後の欠落は未確認。"),
        ("MAIN", 66, "4章の各章内で第1話から連番。章ごとに14・15・12・25話を収録。"),
    ):
        headings = [r["lid"] for r in rows if r["prefix"] == prefix and r["kind"] == "heading"
                    and re.search(r"第[0-9]+話$", r["text"]) and r["uid"] != "AFF-10.5"]
        if len(headings) != count:
            raise ValueError(f"{prefix} の整数話見出しを再照合")
        add("unit_order", "事実", headings, headings, note, "話番号・原典の位置")

    order("AFF", [75, 112, 151, 154], [72, 73, 75, 98, 112, 149, 151, 154, 156, 1946],
          "第2話に一週間前とその翌日のスカウト前の場面。話末のメモを挟み、第3話で動機の説明と面識を覚えていない旨の返答。目撃と麻央の知得を分ける。")
    order("AFF", [1110, 1129], [1079, 1110, 1113, 1127, 1129, 1204],
          "莉波敗退後の会話を数日前として挿入。当日のQUARTETに戻るのはAFF-l01129。")
    order("AFF", [(2030, 2046)], [2003, 2013, 2022, 2029, 2030, 2034, 2046, 2047, 2052],
          "夏の敗北を先に見せ、夏前の社長との交渉を挿入。AFF-l02047で本番後に戻ると読む。第26話の宣言の対象が冬と判明するのは第27話。")
    order("EVT", [2712, 2713, 2880, 2881], [2735, 2759, 2876, 2899, 2910, 2913, 2927, 3053],
          "第1〜3話と第4〜6話は別の入口。担当・打診される人・滞在先が変わる。麻央Sideの命名案を燕Sideでの合意にしない。")
    order("PID", [1643, 1747, 1748], [1645, 1733, 1748, 1753, 1756, 1763],
          "莉波が夢を語ったことが第3話で判明。夢の中と覚醒後をPID-l01748で分ける。")
    order("MAIN", [(2997, 2999), (3002, 3004)], [2997, 2999, 3002, 3004, 3007, 3008],
          "第3章末の挑戦を第4章冒頭で再生。別の対バン申し込みに数えない。")
    order("PRD", [880, 672, 640, 1130, 1069, 1173, 1159, 1153, 1138],
          [672, 640, 880, 886, 935, 973, 1070, 1133, 1139, 1154, 1161, 1175],
          "育成はUID順に進めない。『初』は028から中間、最終へ。N.I.Aは045から最初の審査へ。H.I.Fは049から選抜へ。選抜敗退と本戦当日は別経路。")
    add("notation", "解釈", ids("VIS", 101, 102) + ids("PID", 354, 1479),
        ids("VIS", 101, 102) + ids("PID", 362, 363, 367, 369, 390, 1488, 1495, 1499) + ids("SUP", 1201),
        "campus mode!! と Campus mode!! は同名の曲・衣装系列として検索。麻央の衣装にアレンジがあり、莉波にも専用衣装。現物・着用者・公演は統合しない。", "衣装・曲・検索")
    add("notation", "仮説", ids("VIS", 183, 184) + ids("PID", 1) + ids("AFF", 628, 2364),
        ids("VIS", 183, 184) + ids("PID", 1, 22, 25, 26) + ids("AFF", 628, 631, 2364),
        "fluolite と Fluorite は麻央の衣装名として同じものを指す可能性が高い。AFFの衣装名・曲とPIDの曲名・蛍石の説明から検索上は対応付ける。VISの綴りは残し、同一仕様の断定は保留。", "衣装・曲・検索")
    add("notation", "解釈", ids("AFF", 2112, 2115, 2116) + ids("PRD", 1180),
        ids("AFF", 2107, 2112, 2115, 2116, 2122) + ids("PRD", 1175, 1180),
        "P.M.R、プリンス麻央革命、プリンス麻央レヴォリューションは冬の作戦の別表現。N.I.Aの作戦とは分ける。", "大会・作戦")
    add("notation", "解釈", ids("AFF", 765, 778, 2749) + ids("PRD", 934, 1137),
        ids("AFF", 765, 778, 2749) + ids("PRD", 934, 1111, 1137, 1139, 1154),
        "NEXT IDOL AUDITION と N.I.A、Hatsuboshi IDOL FESTIVAL と H.I.F は各々同じ大会名の長短。年度・季節・審査回を別キーにする。", "大会名・検索")
    def detail(label, target, evidence, decision, applies="記憶の照合"):
        add("other", label, target, evidence, decision, applies)

    detail("解釈", ids("AFF", 62, 63, 251, 1502, 1503),
           ids("AFF", 62, 63, 250, 251, 254, 1502, 1503, 1504, 1787),
           "第20話で自己受容の約束を初日と回顧。第1話の理想を守る約束、第4話の自己受容の約束は発言の位置を分け、話数差を経過日数にしない。")
    detail("未確認", ids("AFF", 1983, 1984, 2470) + ids("PID", 108, 200, 201, 202) + ids("SUP", 741, 745),
           ids("AFF", 1637, 1983, 1984, 1985, 2470) + ids("PID", 106, 108, 113, 200, 201, 202) + ids("SUP", 741, 742, 745),
           "寮の歓迎パーティーの回顧と夏企画に流しそうめん等が重なる。ただしPIDは入寮歓迎会を先行行事とする。SUPのたこ焼きフォンデュも含め、同一開催と断定しない。")
    detail("解釈", ids("AFF", 2468, 2469) + ids("PID", 700, 761, 791) + ids("EVT", 1491, 1492),
           ids("AFF", 2465, 2468, 2469) + ids("PID", 700, 761, 791) + ids("EVT", 1491, 1492, 1494),
           "大阪ライブとお好み焼きはAFFとPIDの両方で確認できる。写真の店、家族の同席、EVTの引率公演の同一性は保留。")
    detail("未確認", ids("PID", 375) + ids("SUP", 882) + ids("EVT", 765),
           ids("PID", 369, 370, 374, 375) + ids("SUP", 881, 882, 883) + ids("EVT", 762, 765, 812),
           "入学を三年前と語るPIDと、二年前に遡るSUP・EVT。年数は各証言のまま保ち、同じ日付・学年の補正に使わない。")
    detail("解釈", ids("EVT", 2046, 2447, 2448) + ids("AFF", 2034, 2819),
           ids("EVT", 2046, 2424, 2446, 2447, 2448) + ids("AFF", 2013, 2014, 2034, 2819),
           "夏を最後の機会と見る心境、9月の所属審査の予定、冬の勝利を条件にした交渉は別々に保持。受験・合格を先取りしない。")
    detail("解釈", ids("PID", 975, 990, 993, 1218) + ids("EVT", 2742, 2904),
           ids("PID", 975, 989, 990, 993, 1218, 1227) + ids("EVT", 2742, 2751, 2904, 2910, 2913),
           "一年時のドリンクバーと二年時のソフトクリームは別件。燕を候補から外す回、内諾済みの回、燕が初耳の回をつないで一度の打診にしない。")
    detail("解釈", ids("AFF", 1282, 1287) + ids("SUP", 172, 182),
           ids("AFF", (1282, 1288)) + ids("SUP", 172, 173, 179, 181, 182, 183),
           "桜をめぐる莉波との会話が対応。AFFで担当に伝わるのは麻央の語った範囲。SUPの雪化粧の比喩まで伝達済みとはしない。")
    detail("未確認", ids("AFF", 2448) + ids("SUP", 607, 609),
           ids("AFF", (2448, 2454)) + ids("SUP", (607, 619)),
           "燕の袖の刺繍は比較候補。AFFの会話だけでSUPの柄や経緯まで知っていることにはしない。")
    detail("解釈", ids("PRD", 1110, 1126, 1129), ids("PRD", 1110, 1111, 1126, 1128, 1129) + ids("AFF", 1423),
           "最終合格という見出しと大会続行の発言を両方残す。Normal Endを決勝優勝や大会終了の通知に変えない。", "N.I.Aの結末")
    detail("解釈", ids("AFF", 2574, 2580, 2582), ids("AFF", 2574, 2578, 2580, 2582, 2583, 2584),
           "表題案3での文字の並べ替えは麻央自身が不成立を指摘するやりとり。綴りを訂正せず、案1・2にツッコミを流用しない。", "分岐・引用")
    detail("未確認", ids("EVT", 3062, 3063), ids("EVT", 3032, 3033, 3040, 3042, 3044, 3062, 3063),
           "目撃したのは熊の着ぐるみのひったくり。翌日の噂を根拠に実物の熊を倒したとしない。噂の伝播経路は不明。")
    # SUP等と同じ基準で、既に場面別の理由がある行も集合として扱う。
    for p in ("AFF", "PRD"):
        subset = [r for r in rows if r["prefix"] == p]
        for note, applies, test in (
            ("話者のない地の文・場面表示。台詞として読まない。", "話法・聞知",
             lambda r: r["kind"] == "narration"),
            ("一同の声は麻央個人の台詞に配分しない。", "話者・集計",
             lambda r: r["speaker"] == "一同"),
            ("記号だけの反応。間の分析には残し、語彙・語尾の標本から外す。", "話法・集計",
             lambda r: r["is_mao"] and r["kind"] == "speech"
             and re.fullmatch("[…、。ー－！？―～　 ]+", r["utterance"])),
        ):
            lids = [r["lid"] for r in subset if test(r)]
            if lids:
                add("exclude_from_speech_examples", "事実", lids, [lids[0], lids[-1]], note, applies)
    return out


def combine(rows):
    index = {r["lid"]: r for r in rows}
    entries = (editorial(rows) + speaker_rulings(rows) + p2_branches.rulings(rows)
               + p2_aff_prd.rulings(rows) + p2_others.rulings(rows))
    entries.sort(key=lambda e: list(TITLES).index(e["type"]))
    for i, e in enumerate(entries, 1):
        for key in ("lids", "evidence"):
            e[key] = list(dict.fromkeys(e[key]))
        worlds = {world(index[lid]) for lid in e["lids"]}
        e["world"] = "・".join(w for w in ("A", "B", "C", "D", "UNKNOWN") if w in worlds)
        if e["type"] == "branch_scope":
            e["source_scope"] = index[e["branches"][0]["choice_lid"]]["branch_scope"]
        yield {"id": f"R{i:03d}", **e}


def main():
    rows = [json.loads(s) for s in (WORK / "corpus/corpus.jsonl").read_text(encoding="utf-8").splitlines()]
    entries = list(combine(rows))
    data = "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in entries)
    md = render(entries, rows)
    (WORK / "corpus/rulings.jsonl").write_text(data, encoding="utf-8", newline="\n")
    (WORK / "analysis/00-rulings.md").write_text(md, encoding="utf-8", newline="\n")
    print(len(entries), Counter(e["type"] for e in entries))


def compact(lids):
    """同じ接頭辞の連続部分だけをまとめる。"""
    groups = []
    for lid in lids:
        p, n = lid.split("-l")
        if groups and groups[-1][0] == p and int(n) == groups[-1][2] + 1:
            groups[-1][2] += 1
        else:
            groups.append([p, int(n), int(n)])
    return [f"{p}-l{a:05d}" + (f"〜{p}-l{b:05d}" if b != a else "")
            for p, a, b in groups]


def render(entries, rows):
    lines = [
        "# P2　原典の読み方と裁定表",
        "",
        "〈解釈｜UNKNOWN｜参照時｜—〉まず [世界線・段階](00-worldlines.md) と場面を選び、次に本表で枝・話者・伝達の有無を確認する。"
        "P1の本文・話者・暫定属性は保存し、裁定は別に重ねる。R番号は work/corpus/rulings.jsonl の同じ裁定に対応する。"
        "対象は適用行、根拠は前後・比較先を含む。範囲は両端を含む。文中の要旨は引用に使わず原文の text または utterance に戻る。",
        "",
        "〈解釈｜UNKNOWN｜凡例｜—〉〈事実・解釈・仮説・未確認の別｜世界線｜場面または時点｜相手〉。"
        "札は裁定の確度。複数の記号を並べた行は各区分に別々に適用する。同じ記憶であることを表さない。"
        "確定した記載と残る不明点を同じ行に示すときは、本文でも不明点を明記した。"
        "一つの行に複数の裁定がある場合は、話者・時点・用例・受聴を別々に照合する。",
        "",
        "| 裁定の種類 | JSONLのtype | ID | 件数 |",
        "|---|---|---|---:|",
    ]
    grouped = {k: [e for e in entries if e["type"] == k] for k in TITLES}
    for k, selected in grouped.items():
        lines.append(f"| {TITLES[k]} | `{k}` | {selected[0]['id']}〜{selected[-1]['id']} | {len(selected)} |")
    lines += [f"| **合計** | | | **{len(entries)}** |", ""]
    index = {r["lid"]: r for r in rows}
    long_lists = []

    def reference(e, key):
        values = compact(e[key])
        if len(values) <= 10:
            return "、".join(values)
        tag = e["id"] + "-" + key
        long_lists.append((tag, values))
        return f"{values[0]} ほか [全{len(e[key])}行](#{tag.lower()})"

    def lid_set(kind):
        return {lid for e in grouped[kind] for lid in e["lids"]}

    omitted = lid_set("exclude_from_speech_examples")
    unheard = lid_set("not_heard_by_mao")
    secret = {lid for e in grouped["speaker"] if e["as_mao"] for lid in e["lids"]}
    speech = {r["lid"] for r in rows if r["is_mao"] and r["kind"] == "speech"}
    thoughts = [r for r in rows if r["kind"] == "monologue"]
    for k, selected in grouped.items():
        lines += ["## " + TITLES[k], ""]
        if k == "speaker":
            lines += [
                f"〈解釈｜UNKNOWN｜判定時｜—〉疑問符の{len(selected)}行を各1件で採否判定。"
                f"as_mao が true の{len(secret)}行だけを麻央名義に準じて引く。個人名の推定だけで話者欄を書き換えない。"
                "とくにEVT-l01445は麻央名義のEVT-l01447・星南名義のEVT-l01448と分ける。", ""]
        elif k == "branch_scope":
            lines += [
                "〈解釈｜UNKNOWN｜分岐｜—〉各欄は番号・選択肢の表示lid → 本文の先頭〜末尾。選択肢・共通標識は本文に含めない。"
                "復帰は標識の次に読む最初の本文。記載のない発言・応答を補わず、同じ文でも各案に載るものは各案で読む。"
                "条件不明なら個別の結果を保留。共通の記述があっても、その場の全員に聞こえたとは限らない。",
                "",
                "〈解釈｜UNKNOWN｜JSONL｜—〉groupはP1の群、source_scopeは原区分。branchesの各要素は no、choice_lid、"
                "start_lid、end_lid を持つ。個別本文なしは両端とも null。common_start_lid が null なら同じUID内の共通再開を採らない。"
                "lids は選択表示から復帰本文の先頭または群末までの照合範囲。経路を選ぶ際は branches を使う。",
                "",
                "〈仮説｜A｜PRD-078・080｜担当〉選択肢1直後に応答の収録なし。原配置は source_empty_choice_lids、"
                "共通標識の直後は source_common_start_lid に残す。下表と branches は会話の対応候補だけを示す。"
                "同じ no の result は排他的で、選択番号だけでは採用しない。原標識どおりの一律負傷も前提にしない"
                "〔PRD-l01795〜PRD-l01810、PRD-l01827〜PRD-l01841〕。",
                "",
                "〈事実｜A｜AFF-33｜担当〉三案に共通する途中の返答は extra_common_lids。再分岐の番号併記と表題の三択を一群に数える"
                "〔AFF-l02572〜AFF-l02586〕。", ""]
            selected = sorted(selected, key=lambda e: e["source_scope"] != "heuristic")
        elif k == "exclude_from_speech_examples":
            lines += [
                f"〈事実｜UNKNOWN｜集計｜—〉P1の全心内文{len(thoughts)}行（麻央{sum(r['is_mao'] for r in thoughts)}行）を除外。"
                f"除外対象は異なるlidで{len(omitted)}行。麻央名義のspeech {len(speech)}行のうち{len(speech & omitted)}行が該当。"
                f"採用した疑問符を加えると、通常話法の再確認候補は{len((speech | secret) - omitted)}行。", "",
                "〈解釈｜UNKNOWN｜P3の抽出｜—〉kind が speech かつ is_mao または as_mao が真の行だけを出発点にし、"
                "この表の対象lidの和集合を引く。選択表示、語り、集団、他人の台詞は拾わない。"
                "公演・告知・取材・回想内の対人発話は当時の相手と用途に限り別集計。再掲は初出、営業の同文は通常版に寄せる。"
                "版別の引用はその版の原文を使う。演技・稽古・暗唱・歌・寝言・独話や一行内の混在は通常会話へ戻さない。", "",
                "〈解釈｜UNKNOWN｜残る候補の点検｜—〉UIDの冒頭・話者交替・入退場・電話・収録・舞台への移行ごとに宛先を確認。"
                "発声の練習、引用の導入と直後の種明かし、役への呼びかけ、同文の初出も前後から確認する。"
                "不明なら未確認で保留。王子らしい言い回しだけで日常の助言を演技扱いしない。候補数は採用確定数ではない。", ""]
        elif k == "not_heard_by_mao":
            pending = {lid for e in selected if e["label"] == "未確認" for lid in e["lids"]}
            lines += [
                f"〈解釈｜UNKNOWN｜受聴｜—〉非聴取と保留を合わせて{len(unheard)}行。うち未確認の対象は{len(pending)}行。"
                "未確認は本人が聞けなかったとの断定を避け、伝達の根拠が出るまで既知にしない。全他者心内文のほか、"
                "担当の記録、場面外の会話、個人発話のないUID、主要な入退場境界を拾った。", "",
                "〈解釈｜UNKNOWN｜P3の照合｜—〉一覧外の全台詞の受聴は未確定。同一UIDでも同行・同席の継続を確かめ、"
                "返答、名指し、直後の動作、後日知らされた箇所を別に記録する。"
                "画面上の選択肢・場面見出しは音声扱いしない。離席・別室・寝ている間・他者の回想は内容を補わない。"
                "逆方向の伝達も同じ手順で、麻央の独語や内心を担当の知識にしない。", ""]
        elif k == "notation":
            lines += ["〈解釈｜UNKNOWN｜検索時｜—〉対応は検索用。引用時に大文字・小文字、記号、異綴りを統一しない。", ""]

        last_scope = None
        for i, e in enumerate(selected):
            branch = k == "branch_scope"
            if branch and last_scope != e["source_scope"]:
                last_scope = e["source_scope"]
                n = sum(r["source_scope"] == last_scope for r in selected)
                title = "復帰標識なし" if last_scope == "heuristic" else "復帰標識あり（対応に異論のある2群を含む）"
                lines += ["", f"### {title}　{n}群", "",
                          "| ID・札・群 | 選択表示 → 個別本文 | 共通再開 | 裁定・根拠 | 適用先 |",
                          "|---|---|---|---|---|"]
            if not branch and i == 0:
                lines += ["| ID・札・裁定 | 対象lid | 根拠lid | 適用先 |", "|---|---|---|---|"]
            uids = list(dict.fromkeys(index[lid]["uid"] for lid in e["lids"]))
            location = e.get("group", "・".join(uids) if len(uids) <= 3 else "複数場面")
            tag = f"{e['id']} 〈{e['label']}｜{e['world']}｜{location}｜—〉"
            if branch:
                cells = []
                for b in e["branches"]:
                    span = "応答の収録なし"
                    if b["start_lid"]:
                        span = b["start_lid"]
                        if span != b["end_lid"]:
                            span += "〜" + b["end_lid"]
                    cells.append(f"{b['no']}{b.get('result', '')}・{b['choice_lid']} → {span}")
                resume = e["common_start_lid"] or ("未確認" if e["label"] == "仮説" else "なし")
                if e.get("extra_common_lids"):
                    resume = "途中 " + "、".join(e["extra_common_lids"]) + "<br>再開 " + resume
                if e.get("source_common_start_lid"):
                    resume += "<br>標識直後 " + e["source_common_start_lid"]
                values = [tag, "<br>".join(cells), resume, e["decision"] + "〔" + reference(e, "evidence") + "〕", e["applies"]]
            else:
                target = reference(e, "lids")
                evidence = "対象と同じ" if e["evidence"] == e["lids"] else reference(e, "evidence")
                values = [tag + e["decision"], target, evidence, e["applies"]]
            lines.append("| " + " | ".join(values) + " |")
        lines.append("")
    lines += ["## 多数行に適用する裁定の対象・根拠", "",
              "lids は対象、evidence は根拠。各見出しのR番号は上表と共通。", ""]
    for tag, values in long_lists:
        lines += [f"### {tag}", ""]
        for i in range(0, len(values), 8):
            lines.append("- " + "、".join(values[i:i + 8]))
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""P2 の全参照と分岐の整合性を読み取り専用で検査する。Python 3.10 以上。"""

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

CORPUS = Path(__file__).resolve().parents[1] / "work" / "corpus"
TYPES = {
    "branch_scope", "speaker", "exclude_from_speech_examples", "not_heard_by_mao",
    "unit_order", "duplicate_scene", "notation", "other",
}
LABELS = {"事実", "解釈", "仮説", "未確認"}
REFERENCE = re.compile(r"([A-Za-z]+)-l([0-9]+)(?:[〜～]([0-9]{5}))?")
# 復帰の標識と発話の流れが一致しない2群。採用した仮説と原文上の区切りを別々に検査。
# 数値は順に選択肢1、選択肢2、共通標識、負傷場面の末尾、場面末尾。
OUTINGS = {
    "PRD-078#1": (1795, 1796, 1802, 1806, 1810),
    "PRD-080#1": (1827, 1828, 1834, 1838, 1841),
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def records(path):
    with path.open(encoding="utf-8") as stream:
        for line_no, line in enumerate(stream, 1):
            try:
                record = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path.name} 第{line_no}行のJSON不正 {exc}") from exc
            require(isinstance(record, dict), f"{path.name} 第{line_no}行がオブジェクトでない")
            yield record


def check_references(value, index, key=""):
    """既知の参照欄は値全体、任意の追加欄と文中は lid の出現ごとに照合。"""
    if isinstance(value, dict):
        for field, child in value.items():
            check_references(field, index)
            check_references(child, index, field)
    elif isinstance(value, list):
        for child in value:
            check_references(child, index, key)
    elif key in ("lids", "evidence", "lid") or key.endswith(("_lid", "_lids")):
        if value is None and key in {"start_lid", "end_lid", "common_start_lid"}:
            return
        require(isinstance(value, str) and value in index, f"{key} の参照が不正 {value!r}")
    elif isinstance(value, str):
        for prefix, number, short_end in REFERENCE.findall(value):
            for suffix in (number, short_end):
                if suffix:
                    lid = f"{prefix}-l{suffix}"
                    require(lid in index, f"文中の参照が不正 {lid}")


def check_record(rule, index):
    require(rule.get("type") in TYPES, "type が不正")
    require(rule.get("label") in LABELS, "label が不正")
    require(isinstance(rule.get("decision"), str) and rule["decision"].strip(), "decision が空")
    for key in ("lids", "evidence"):
        values = rule.get(key)
        require(isinstance(values, list) and values and all(isinstance(v, str) for v in values),
                f"{key} は空でない lid 配列が必要")
    check_references(rule, index)


def check_coverage(rows, rules):
    """P1 から機械的に列挙できる候補の取りこぼしも検出する。"""
    unknown = {row["lid"] for row in rows if row["speaker"] == "？？？"}
    speakers = [r for r in rules if r["type"] == "speaker"]
    require(all(len(r["lids"]) == 1 and type(r.get("as_mao")) is bool for r in speakers),
            "話者裁定は1行ずつ、as_mao の真偽値が必要")
    require(Counter(r["lids"][0] for r in speakers) == Counter(unknown),
            "話者未確定行と裁定が一対一に対応していない")
    headings = defaultdict(list)
    for row in rows:
        if row["prefix"] == "PRD" and row["kind"] == "heading" and row["text"].startswith("・"):
            headings[tuple(row["path"])].append(row["lid"])
    expected = Counter(frozenset(v) for v in headings.values() if len(v) > 1)
    actual = Counter(frozenset(r["lids"]) for r in rules if r["type"] == "duplicate_scene")
    require(expected == actual, "PRD の同名場面と裁定が一致しない")
    omitted = {lid for r in rules if r["type"] == "exclude_from_speech_examples" for lid in r["lids"]}
    unheard = {lid for r in rules if r["type"] == "not_heard_by_mao" for lid in r["lids"]}
    thoughts = [row for row in rows if row["kind"] == "monologue"]
    for row in thoughts:
        lid = row["lid"]
        require(lid in omitted, f"{lid} 心内文の除外がない")
        require(row["is_mao"] or lid in unheard, f"{lid} 他者の心内文に非聴取の指定がない")
    print(f"OK　話者 {len(unknown)} 行、同名場面 {len(expected)} 組、心内文 {len(thoughts)} 行を照合。")


def source_layout(group, rule, rows, positions, index):
    """選択肢の位置から各本文に必要な行を復元する。P1 の本文側の暫定属性には依存しない。"""
    if group in OUTINGS:
        a, b, marker, injury_end, end = [index[f"PRD-l{n:05d}"] for n in OUTINGS[group]]
        require(positions == [a, b] and b == a + 1, "連続した選択肢を再確認")
        require(rows[marker]["text"] == "【ここから共通】", "原文の復帰標識が不一致")
        require(rule.get("source_common_start_lid") == rows[marker + 1]["lid"]
                and rule.get("source_empty_choice_lids") == [rows[a]["lid"]],
                "原文の復帰位置または直後が空の選択肢が不一致")
        require(rule["label"] == "仮説", "選択肢と結果の対応は仮説")
        # (番号, 選択行, 結果名) → 個別本文の閉区間。添字は corpus 全体の通し位置。
        return {
            (1, a, "継続"): (b + 1, marker - 1),
            (1, a, "負傷"): (marker + 1, injury_end),
            (2, b, "中止"): (injury_end + 1, end),
        }, None, end

    require("source_common_start_lid" not in rule and "source_empty_choice_lids" not in rule,
            "原文と異なる位置を別記できるのは PRD-078・080 のみ")
    if group == "AFF-33#1":
        a, b, c, both, third = positions
        require([rows[i]["lid"] for i in positions] == [
            "AFF-l02572", "AFF-l02573", "AFF-l02574", "AFF-l02577", "AFF-l02578",
        ], "選択肢または再分岐の位置が不一致")
        require(rows[both]["branch"]["no"] == [1, 2] and rows[third]["branch"]["no"] == 3,
                "再分岐の番号が不一致")
        require(rows[c + 1]["text"] == "【共通の返答】" and
                rule.get("extra_common_lids") == [rows[c + 2]["lid"]], "途中の共通返答が不一致")
        marker = index["AFF-l02585"]
        require(rows[marker]["text"] == "【ここから共通】", "最終の復帰標識が不一致")
        return {
            (1, a, None): (None, None), (2, b, None): (None, None),
            (3, c, None): (third + 1, marker - 1),
        }, marker + 1, marker + 1

    expected = {}
    for no, pos in enumerate(positions, 1):
        require(rows[pos]["branch"]["no"] == no, "原文の選択肢番号が不連続")
        stop = pos + 1
        while stop < len(rows) and rows[stop]["uid"] == rows[pos]["uid"] and (
            rows[stop]["kind"] in {"speech", "monologue"}
        ):
            stop += 1
        expected[no, pos, None] = (pos + 1, stop - 1) if stop > pos + 1 else (None, None)
    if stop < len(rows) and rows[stop]["uid"] == rows[pos]["uid"]:
        require(rows[stop]["text"] == "【ここから共通】", "群末に想定外の行")
        return expected, stop + 1, stop + 1
    return expected, None, stop - 1


def check_group(rule, rows, index, positions, occupied):
    group = rule["group"]
    first = positions[0]
    uid = rows[first]["uid"]
    require(rule.get("source_scope") == rows[first]["branch_scope"], f"{group} P1 の分岐分類と不一致")
    if group != "AFF-33#1":
        require("extra_common_lids" not in rule, "途中の共通返答は AFF-33 のみ")
    expected, common, last = source_layout(group, rule, rows, positions, index)
    require("common_start_lid" in rule and rule["common_start_lid"] == (
        rows[common]["lid"] if common is not None else None
    ), f"{group} 共通再開が不一致")
    if common is not None:
        require(rows[common]["kind"] in {"speech", "monologue"}, "共通再開が本文でない")
    target = rows[first:last + 1]
    require(all(r["uid"] == uid for r in target), "群が UID を越えている")
    require(rule["lids"] == [r["lid"] for r in target], "lids が選択肢から群末までの範囲と不一致")
    require(isinstance(rule.get("branches"), list), "branches が配列でない")
    body = set()
    for branch in rule["branches"]:
        require(isinstance(branch, dict) and {"no", "choice_lid", "start_lid", "end_lid"} <= branch.keys(),
                "枝の必須キーが不足")
        no = branch["no"]
        choice = index[branch["choice_lid"]]
        key = (no, choice, branch.get("result"))
        require(type(no) is int and key in expected and rows[choice]["branch"]["no"] == no,
                f"{group} 選択行・番号・結果が不正または重複 {branch}")
        start, end = branch["start_lid"], branch["end_lid"]
        require((start is None) == (end is None), f"{no} 本文片端だけが null")
        actual = (None, None)
        if start is not None:
            left, right = index[start], index[end]
            require(choice < left <= right and (common is None or right < common),
                    f"{no} 端点の前後または復帰との関係が不正")
            for pos in range(left, right + 1):
                row = rows[pos]
                require(row["uid"] == uid and row["kind"] in {"speech", "monologue"},
                        f"{row['lid']} が別 UID または本文外")
                require(pos not in body and pos not in occupied, f"{row['lid']} 本文が重複")
                body.add(pos)
            actual = (left, right)
        require(actual == expected.pop(key), f"{group} 選択肢{no} の本文範囲が不一致 {start}〜{end}")
    require(not expected, f"{group} 枝が不足")
    # 選択肢、標識、再開行も含めて、別の群が同じ箇所を占めていないか確認する。
    require(occupied.isdisjoint(range(first, last + 1)), f"{group} 他群との範囲重複")
    occupied.update(range(first, last + 1))
    return len(body)


def check(path):
    rows = list(records(CORPUS / "corpus.jsonl"))
    index = {row["lid"]: i for i, row in enumerate(rows)}
    require(len(index) == len(rows), "corpus の lid が重複")
    positions = defaultdict(list)
    for i, row in enumerate(rows):
        if row["kind"] == "branch":
            positions[row["branch"]["group"]].append(i)
    require(len(positions) == 132, "P1 の分岐群数が変化。裁定を再確認")
    seen, occupied = set(), set()
    counts = Counter()
    rules = list(records(path))
    for n, rule in enumerate(rules, 1):
        rid = f"R{n:03d}"
        try:
            require(rule.get("id") == rid, f"id 連番不一致 {rule.get('id')!r}")
            check_record(rule, index)
            counts["rules"] += 1
            if rule["type"] == "branch_scope":
                group = rule.get("group")
                require(group in positions and group not in seen, f"未知または重複する群 {group}")
                seen.add(group)
                counts["body"] += check_group(rule, rows, index, positions[group], occupied)
                counts[rows[positions[group][0]]["branch_scope"]] += 1
        except (KeyError, ValueError, TypeError, IndexError) as exc:
            raise ValueError(f"{path.name} 第{n}行 {rid} {exc}") from exc
    missing = positions.keys() - seen
    require(not missing, "未裁定の群 " + "、".join(sorted(missing)))
    check_coverage(rows, rules)
    print(f"OK　裁定 {counts['rules']} 件の全 lid を原典 {len(rows)} 行と照合。"
          f"分岐 {len(seen)} 群（heuristic {counts['heuristic']}、explicit {counts['explicit']}）、"
          f"個別本文 {counts['body']} 行。参照不明・範囲矛盾・重複なし。")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rulings", type=Path, default=CORPUS / "rulings.jsonl", help="検査する JSONL")
    args = parser.parse_args()
    try:
        check(args.rulings)
    except (OSError, ValueError) as exc:
        print(f"NG　{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

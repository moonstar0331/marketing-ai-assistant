"""Aggregate paired marketing pilot records into a report without row-level notes."""
import argparse
import csv
from collections import defaultdict
from pathlib import Path
from statistics import median

FIELDS = (
    "pair_id", "method", "work_type", "channel", "minutes_to_review", "minutes_to_export",
    "revisions", "fact_errors", "format_errors", "source_reused", "ad_experiments", "conditions", "issues", "collaboration",
)
MEASURES = ("minutes_to_review", "minutes_to_export", "revisions", "fact_errors", "format_errors", "ad_experiments")
METHODS = ("baseline", "app")


def read_pairs(path):
    groups = defaultdict(dict)
    with path.open(encoding="utf-8-sig", newline="") as source:
        records = csv.DictReader(source)
        if not set(FIELDS) <= set(records.fieldnames or []):
            raise ValueError("CSV 열이 맞지 않습니다. --template으로 빈 양식을 생성해 주세요.")
        for number, row in enumerate(records, 2):
            row = {field: (row[field] or "").strip() for field in FIELDS}
            key = (row["pair_id"], row["work_type"], row["channel"])
            method = row["method"]
            if not all(key) or not row["conditions"] or method not in METHODS or method in groups[key]:
                raise ValueError(f"{number}행의 비교 ID, 업무, 채널, 조건 또는 측정 방법을 확인해 주세요.")
            try:
                values = {name: int(row[name]) for name in MEASURES}
                reuse = int(row["source_reused"])
            except ValueError:
                raise ValueError(f"{number}행의 측정값을 정수로 입력해 주세요.") from None
            if min(values.values()) < 0 or reuse not in {0, 1}:
                raise ValueError(f"{number}행의 측정값은 0 이상이며 자료 재사용은 0 또는 1이어야 합니다.")
            groups[key][method] = values | {"source_reused": reuse, "issues": bool(row["issues"]),
                                            "collaboration": bool(row["collaboration"])}
    return groups


def summarize(groups, synthetic):
    complete = {key: pair for key, pair in groups.items() if set(pair) == set(METHODS)}
    by_work = defaultdict(list)
    campaigns = defaultdict(lambda: defaultdict(dict))
    for (identifier, work, channel), pair in complete.items():
        by_work[(work, channel)].append(pair)
        for method, record in pair.items():
            channels = campaigns[identifier][method]
            channels[channel] = channels.get(channel, False) or bool(record["source_reused"])

    heading = "가상 데이터 집계 검증" if synthetic else "업무 파일럿 집계"
    lines = [f"# {heading}", "", f"완성된 비교 {len(complete)}쌍 · 한쪽 기록만 있는 비교 {len(groups) - len(complete)}쌍", ""]
    if not complete:
        return "\n".join(lines + ["두 방법의 기록을 모두 입력한 항목부터 집계합니다.", ""])

    lines += [
        "시간은 중앙값(분), 수정·오류·실험은 합계를 표시합니다. 표의 각 셀은 **기존 → 앱** 순서입니다.", "",
        "| 업무 | 채널 | 비교 수 | 자료 확인→검토 요청 | 첫 초안→내보내기 | 수정 | 사실 오류 | 규격 오류 | 광고 실험 |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for (work, channel), pairs in sorted(by_work.items()):
        cells = []
        for name in MEASURES:
            aggregate = median if name.startswith("minutes") else sum
            before, after = (aggregate([pair[method][name] for pair in pairs]) for method in METHODS)
            cells.append(f"{before:g} → {after:g}")
        lines.append("| " + " | ".join([work.replace("|", "\\|"), channel.replace("|", "\\|"), str(len(pairs)), *cells]) + " |")
    lines += ["", "## 자료 재사용과 협업", ""]
    for method, label in zip(METHODS, ("기존 업무", "앱 사용"), strict=True):
        eligible = [methods[method] for methods in campaigns.values() if len(methods[method]) >= 2]
        reused = sum(sum(channels.values()) >= 2 for channels in eligible)
        incidents = sum(pair[method]["issues"] for pair in complete.values())
        collaboration = sum(pair[method]["collaboration"] for pair in complete.values())
        rate = f"{reused / len(eligible):.1%} ({reused}/{len(eligible)})" if eligible else "비교 대상 없음"
        lines.append(f"- {label} · 두 채널 이상에서 확인 자료 재사용 {rate} · 문제 기록 {incidents}건 · 협업 수요 기록 {collaboration}건")
    return "\n".join(lines + [""])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, nargs="?")
    parser.add_argument("--template", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--synthetic", action="store_true")
    args = parser.parse_args()
    try:
        if args.template:
            with args.template.open("x", encoding="utf-8-sig", newline="") as output:
                csv.writer(output).writerow(FIELDS)
            return
        if not args.input:
            parser.error("CSV 또는 --template을 지정해 주세요.")
        report = summarize(read_pairs(args.input), args.synthetic)
        if args.output:
            with args.output.open("x", encoding="utf-8") as output:
                output.write(report)
        else:
            print(report)
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()

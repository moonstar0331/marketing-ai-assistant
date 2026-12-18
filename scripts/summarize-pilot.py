"""Aggregate paired marketing pilot records into a report without row-level notes."""
import argparse
import csv
from collections import defaultdict
from pathlib import Path
from statistics import median

LEGACY_FIELDS = (
    "pair_id", "method", "work_type", "channel", "minutes_to_review", "minutes_to_export",
    "revisions", "fact_errors", "format_errors", "source_reused", "ad_experiments", "conditions", "issues", "collaboration",
)
MEASURES = ("minutes_to_review", "minutes_to_export", "revisions", "fact_errors", "format_errors")
LAUNCH_MEASURES = ("minutes_to_handoff", "book_title_errors", "release_date_errors", "numeric_errors")
STAGES = {
    "minutes_checking": "자료·사실 확인",
    "minutes_drafting": "초안 작성",
    "minutes_revising": "피드백·수정",
    "minutes_packaging": "검토 전달 준비",
}
REUSE_FIELDS = ("reused_approved_source", "reused_approved_copy")
OPTIONAL = (*LAUNCH_MEASURES, *STAGES, *REUSE_FIELDS, "ad_experiments")
FIELDS = (*LEGACY_FIELDS, *OPTIONAL[:-1])
METHODS = ("baseline", "app")


def read_pairs(path):
    groups = defaultdict(dict)
    with path.open(encoding="utf-8-sig", newline="") as source:
        records = csv.DictReader(source)
        required = set(LEGACY_FIELDS) - {"ad_experiments"}
        if not required <= set(records.fieldnames or []):
            raise ValueError("CSV 열이 맞지 않습니다. --template으로 빈 양식을 생성해 주세요.")
        for number, row in enumerate(records, 2):
            row = {field: (row.get(field) or "").strip() for field in FIELDS}
            key = (row["pair_id"], row["work_type"], row["channel"])
            method = row["method"]
            if not all(key) or not row["conditions"] or method not in METHODS or method in groups[key]:
                raise ValueError(f"{number}행의 비교 ID, 업무, 채널, 조건 또는 측정 방법을 확인해 주세요.")
            try:
                values = {name: int(row[name]) for name in MEASURES}
                values.update({name: int(row[name]) if row[name] else None for name in OPTIONAL})
                reuse = int(row["source_reused"])
            except ValueError:
                raise ValueError(f"{number}행의 측정값을 정수로 입력해 주세요.") from None
            if (any(value is not None and value < 0 for value in values.values()) or reuse not in {0, 1}
                    or any(values[name] not in {None, 0, 1} for name in REUSE_FIELDS)):
                raise ValueError(f"{number}행의 측정값은 0 이상이며 자료 재사용은 0 또는 1이어야 합니다.")
            groups[key][method] = values | {"source_reused": reuse, "issues": bool(row["issues"]),
                                            "collaboration": bool(row["collaboration"])}
    return groups


def paired_measure(pairs, measure, aggregate):
    matched = [pair for pair in pairs if all(pair[method][measure] is not None for method in METHODS)]
    if not matched:
        return "기록 없음"
    before, after = [aggregate([pair[method][measure] for pair in matched]) for method in METHODS]
    return f"{before:g} → {after:g} ({len(matched)}쌍)"


def launch_summary(complete):
    pairs = list(complete.values())
    lines = ["", "## 출간 업무와 개선 우선순위", "",
             "추가 지표는 두 방식 모두 값을 기록한 쌍만 집계합니다. 빈칸은 측정하지 않은 항목입니다.", "",
             "| 지표 | 기존 → 앱 |", "| --- | --- |"]
    for measure, label in zip(LAUNCH_MEASURES, ("자료 수신 → 요청서 전달 (분)", "교재명 오류", "출간일 오류", "수치·단위 오류"), strict=True):
        lines.append(f"| {label} | {paired_measure(pairs, measure, median if measure.startswith('minutes') else sum)} |")
    for measure, label in STAGES.items():
        lines.append(f"| {label} (분) | {paired_measure(pairs, measure, median)} |")
    for measure, label in zip(REUSE_FIELDS, ("승인 자료 재사용", "승인 문구 재사용"), strict=True):
        matched = [pair for pair in pairs if all(pair[method][measure] is not None for method in METHODS)]
        rates = [f"{sum(pair[method][measure] for pair in matched) / len(matched):.1%}" for method in METHODS] if matched else []
        comparison = " → ".join(rates) + f" ({len(matched)}쌍)" if rates else "기록 없음"
        lines.append(f"| {label} | {comparison} |")
    ranked = []
    for measure, label in STAGES.items():
        matched = [pair for pair in pairs if all(pair[method][measure] is not None for method in METHODS)]
        if matched:
            ranked.append((median(pair["app"][measure] for pair in matched), label, len(matched)))
    if ranked:
        longest = max(value for value, _, _ in ranked)
        labels = ", ".join(f"{label} ({count}쌍)" for value, label, count in ranked if value == longest)
        lines.extend(["", f"앱에서 중앙값이 가장 긴 단계는 {labels}이며 {longest:g}분입니다. 표본 수와 오류 기록을 함께 확인해 다음 개선 대상을 정합니다."])
    return lines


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
        cells.append(paired_measure(pairs, "ad_experiments", sum))
        lines.append("| " + " | ".join([work.replace("|", "\\|"), channel.replace("|", "\\|"), str(len(pairs)), *cells]) + " |")
    lines += ["", "## 자료 재사용과 협업", ""]
    for method, label in zip(METHODS, ("기존 업무", "앱 사용"), strict=True):
        eligible = [methods[method] for methods in campaigns.values() if len(methods[method]) >= 2]
        reused = sum(sum(channels.values()) >= 2 for channels in eligible)
        incidents = sum(pair[method]["issues"] for pair in complete.values())
        collaboration = sum(pair[method]["collaboration"] for pair in complete.values())
        rate = f"{reused / len(eligible):.1%} ({reused}/{len(eligible)})" if eligible else "비교 대상 없음"
        lines.append(f"- {label} · 두 채널 이상에서 확인 자료 재사용 {rate} · 문제 기록 {incidents}건 · 협업 수요 기록 {collaboration}건")
    return "\n".join(lines + launch_summary(complete) + [""])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, nargs="?")
    parser.add_argument("--template", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--synthetic", action="store_true")
    args = parser.parse_args()
    try:
        if args.template:
            args.template.parent.mkdir(parents=True, exist_ok=True)
            with args.template.open("x", encoding="utf-8-sig", newline="") as output:
                csv.writer(output).writerow(FIELDS)
            return
        if not args.input:
            parser.error("CSV 또는 --template을 지정해 주세요.")
        report = summarize(read_pairs(args.input), args.synthetic)
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            with args.output.open("x", encoding="utf-8") as output:
                output.write(report)
        else:
            print(report)
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()

"""생성된 명세를 NPU 서버 전송용 묶음으로 내보낸다.

결과 (data/export/):
  units.jsonl    기능 명세 한 줄에 하나. embeddingText를 임베딩하고 unitId로 결과를 되돌려 붙인다.
  embedding_input.jsonl  임베딩 입력만 뽑은 파일 (unitId, embeddingText=명세+원본 코드, specText=명세만)
  students.json  학생 -> 기능(unitId, 작성 비율) 색인. 전체 클러스터 결과를 학생별로 다시 모을 때 쓴다.
  manifest.json  버전, 건수, 분류 체계
사용: python step6_export.py [--with-names] [--include-noncore]
"""
import argparse
import json
from collections import Counter, defaultdict
from datetime import datetime, timezone

from config import EXPORT_DIR, TARGETS_FILE
from spec_schema import (FEATURE_CATEGORIES, PROMPT_VERSION, SCHEMA_VERSION, SIDE_EFFECTS, LLMUnitSpec,
                         MAX_EMBED_CODE_CHARS, embedding_text, spec_text)
from step5_generate_specs import is_current_spec, jobs, spec_path

EMBEDDING_MODEL = "qwen3-embedding-0.6b"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--with-names", action="store_true", help="students.json에 학생 이름 포함")
    ap.add_argument("--include-noncore", action="store_true")
    args = ap.parse_args()
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)

    student_info = {}
    for c in json.loads(TARGETS_FILE.read_text()):
        for s in c["students"]:
            info = student_info.setdefault(s["student_id"], {"githubId": s["github_id"], "name": s["name"], "courses": []})
            info["courses"].append({"courseId": c["course_id"], "name": c["name"], "year": c["year"], "semester": c["semester"]})

    # 현재 선정 결과(step4)에 들어 있고 코드가 바뀌지 않은 명세만 내보낸다
    records, skipped = [], Counter()
    for unit, data, _, _ in jobs(None):
        f = spec_path(unit, data)
        if not is_current_spec(f, unit):
            skipped["missing-or-stale"] += 1
            continue
        rec = json.loads(f.read_text())
        if rec["meta"]["verification"]["status"] == "failed":
            skipped["verification-failed"] += 1
            continue
        if not rec.get("isCoreFeature", True) and not args.include_noncore:
            skipped["non-core"] += 1
            continue
        spec = LLMUnitSpec(**{k: rec[k] for k in LLMUnitSpec.model_fields})
        rec["specText"] = spec_text(spec)
        rec["embeddingText"] = embedding_text(spec, rec["code"])
        records.append(rec)

    by_student = defaultdict(list)
    for rec in records:
        for c in rec["authorship"]["contributors"]:
            for sid in c["studentIds"]:
                by_student[sid].append({"unitId": rec["unitId"], "lineShare": c["lineShare"], "lines": c["lines"],
                                        "featureCategory": rec["featureCategory"], "title": rec["title"]})

    with (EXPORT_DIR / "units.jsonl").open("w") as f:
        for rec in records:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    with (EXPORT_DIR / "embedding_input.jsonl").open("w") as f:
        for rec in records:
            f.write(json.dumps({"unitId": rec["unitId"], "embeddingText": rec["embeddingText"],
                                "specText": rec["specText"]}, ensure_ascii=False) + "\n")

    students = {}
    for sid, info in student_info.items():
        entry = {"githubId": info["githubId"], "courses": info["courses"],
                 "units": sorted(by_student.get(sid, []), key=lambda u: -u["lines"])}
        if args.with_names:
            entry["name"] = info["name"]
        students[sid] = entry
    (EXPORT_DIR / "students.json").write_text(json.dumps(students, ensure_ascii=False, indent=1))

    manifest = {
        "createdAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "schemaVersion": SCHEMA_VERSION, "promptVersion": PROMPT_VERSION,
        "embedding": {"model": EMBEDDING_MODEL, "inputField": "embeddingText", "altInputField": "specText",
                      "idField": "unitId", "maxCodeChars": MAX_EMBED_CODE_CHARS,
                      "note": "embeddingText는 명세 요약 + 원본 코드, specText는 코드를 뺀 명세 요약이다. "
                              "문서 쪽은 instruction 없이 그대로 임베딩한다. "
                              "검색 질의를 임베딩할 때만 Qwen3-Embedding 권장 형식(Instruct: ...\\nQuery: ...)을 쓴다."},
        "counts": {"units": len(records), "codebases": len({r["source"]["codebaseId"] for r in records}),
                   "studentsWithUnits": sum(1 for s in students.values() if s["units"]),
                   "studentsTotal": len(students), "skipped": dict(skipped),
                   "byCategory": dict(Counter(r["featureCategory"] for r in records).most_common())},
        "featureCategories": FEATURE_CATEGORIES, "sideEffects": SIDE_EFFECTS,
    }
    (EXPORT_DIR / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1))
    print(json.dumps(manifest["counts"], ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()

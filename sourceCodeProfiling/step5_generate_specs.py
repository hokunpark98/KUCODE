"""선정된 단위마다 LLM으로 기능 명세 JSON을 만든다.

결과: data/specs/<codebase_id>/<unit hash>.json
사용:
  python step5_generate_specs.py [--only <codebase_id>...] [--limit N]
  python step5_generate_specs.py --consistency 3 --sample 10   # 같은 단위를 반복 생성해 일관성 측정
"""
import argparse
import hashlib
import json
import random
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from itertools import combinations

from config import DATA, LLM_MODEL, REPOS_DIR, SELECTIONS_DIR, SPECS_DIR, UNITS_DIR
from llm import parse
from spec_schema import (FEATURE_CATEGORIES, PROMPT_VERSION, SIDE_EFFECTS, LLMUnitSpec, build_record,
                         normalize_tech, verify)

MAX_CODE_LINES_FOR_LLM = 400
MAX_HEADER_LINES = 60

SYSTEM = f"""너는 소스코드를 읽고 '기능 단위 명세'를 작성하는 시니어 개발자다. 명세는 여러 학생의 코드를 기능별로 묶고
학생별 구현 역량을 분석하는 데 쓰인다. 주어진 함수/메서드/컴포넌트 하나에 대해서만 작성한다.

작성 규칙
- 모든 서술은 한국어로 쓴다. 식별자, 라이브러리 이름은 원문 그대로 쓴다.
- title: 일반적인 기능 이름으로 쓴다 (예: "JWT 액세스 토큰 재발급"). 서비스 고유명사는 넣지 않는다.
- purpose: 무엇을 왜 하는지 한 문장, "~한다"로 끝낸다. 서비스 맥락은 필요한 만큼만 넣는다.
- inputs, keyVariables의 name은 코드에 실제로 있는 식별자를 철자 그대로 쓴다. 없는 이름을 만들지 않는다.
  매개변수가 없으면 inputs는 빈 배열이다. 컴포넌트는 props 이름을 쓴다.
- coreLogic: 실제 처리 순서대로 2~7개의 짧은 명사구. 코드에 없는 단계를 추측해 넣지 않는다.
  변수명·함수명·테이블명 같은 코드 식별자와 괄호는 쓰지 않고, 무엇을 하는지 일반적인 말로 쓴다
  (나쁜 예: "vec_results와 kw_results의 rank로 rrf_scores 누적", 좋은 예: "벡터·키워드 검색 순위를 RRF로 융합").
- techStack: 이 코드(또는 함께 주어진 파일 import)에서 직접 사용한 외부 프레임워크/라이브러리/외부 서비스를
  모듈 경로가 아닌 제품명으로 쓴다 (예: React, Next.js, FastAPI, Django, Spring Boot, SQLAlchemy, Prisma,
  OpenAI API, Gemini API, LangChain, PyTorch, Unity, Flutter). 프로그래밍 언어, 표준 라이브러리(json, asyncio,
  System.IO 등), 프로젝트 내부 모듈(app.*, src.* 등)은 넣지 않는다.
- skillSignals: 이 구현에서 드러나는 구현 기법을 다른 학생의 코드와 비교 가능한 일반적 명사구로 1~4개 쓴다.
  각 20자 안팎, 코드 식별자·괄호·구체적 수치는 쓰지 않는다
  (좋은 예: "비동기 병렬 요청 처리", "재시도와 지수 백오프", "하이브리드 검색 순위 융합", "커스텀 훅으로 상태 로직 분리").
- featureCategory는 아래 분류 중 가장 핵심적인 하나, secondaryCategories는 해당될 때만 최대 2개.
- sideEffects는 코드에서 확인되는 것만 고른다. 없으면 ["none"].
- complexity: low(단순 처리), medium(여러 단계·분기), high(알고리즘·동시성·복잡한 상태).
- limitations: 코드에서 실제로 확인되는 한계만 0~3개 (예외 처리 누락, 하드코딩된 값, 보안 위험 등).
- 단순 위임, 보일러플레이트, 설정 코드이면 isCoreFeature=false로 표시하고 나머지는 간단히 채운다.

featureCategory 분류
{chr(10).join(f'- {k}: {v}' for k, v in FEATURE_CATEGORIES.items())}

분류 판단 예시 (헷갈리기 쉬운 경우)
- AES 등 암호화/복호화 헬퍼 → auth-security
- 게임의 오브젝트 풀, 행동 트리 노드, 스킬/투사체 처리 → game-logic
- 앱/게임 클라이언트에서 서버 API를 호출하고 응답을 파싱 → external-integration
- 저장된 데이터를 DB에 upsert/조회하는 함수 → data-access, 그 데이터를 가공·집계하는 함수 → data-processing
- LLM을 호출하는 것이 핵심인 함수 → llm-integration, LLM 결과를 받아 업무 규칙을 적용하는 것이 핵심 → domain-logic
- 여러 단계를 순서대로 호출하는 오케스트레이션 → 그 파이프라인이 수행하는 기능의 분류 (LLM 파이프라인이면 llm-integration)

sideEffects 값
{chr(10).join(f'- {k}: {v}' for k, v in SIDE_EFFECTS.items())}"""


def unit_file_id(unit_key):
    return hashlib.sha1(unit_key.encode()).hexdigest()[:16]


def file_header(src_lines, first_unit_line):
    """import 등 파일 상단 맥락. 파일의 첫 함수/메서드가 시작하기 전까지만."""
    end = min(first_unit_line - 1, MAX_HEADER_LINES)
    return "\n".join(src_lines[:end])


def build_user_prompt(unit, project_summary, src_lines, first_unit_line):
    code_lines = src_lines[unit["startLine"] - 1:unit["endLine"]]
    truncated = len(code_lines) > MAX_CODE_LINES_FOR_LLM
    shown = "\n".join(code_lines[:MAX_CODE_LINES_FOR_LLM])
    note = f"\n(이하 {len(code_lines) - MAX_CODE_LINES_FOR_LLM}줄 생략)" if truncated else ""
    return (f"# 프로젝트 요약\n{project_summary or '(없음)'}\n\n"
            f"# 위치\n파일: {unit['path']}\n언어: {unit['language']}\n이름: {unit['qualifiedName']} ({unit['kind']})\n\n"
            f"# 파일 상단 (import 등)\n```\n{file_header(src_lines, first_unit_line)}\n```\n\n"
            f"# 분석 대상 코드 ({unit['startLine']}~{unit['endLine']}줄)\n```\n{shown}{note}\n```")


def generate(unit, data, project_summary, reason, tag):
    repo_dir = REPOS_DIR / str(data["codebase"]["primary_repo_id"])
    src_lines = (repo_dir / unit["path"]).read_bytes().decode("utf-8", "replace").splitlines()
    code = "\n".join(src_lines[unit["startLine"] - 1:unit["endLine"]])
    if hashlib.sha256(code.encode()).hexdigest() != unit["codeHash"]:
        raise RuntimeError(f"원본 코드가 추출 시점과 다릅니다: {unit['unitKey']}")
    first_unit_line = min(u["startLine"] for u in data["units"] if u["path"] == unit["path"])
    user = build_user_prompt(unit, project_summary, src_lines, first_unit_line)
    file_text = "\n".join(src_lines)
    spec = parse(SYSTEM, user, LLMUnitSpec, tag=tag)
    verification = verify(spec, code, file_text)
    if verification["status"] == "failed":
        feedback = (f"{user}\n\n# 이전 답변의 문제\n{json.dumps(verification['failed'], ensure_ascii=False)} "
                    f"{json.dumps([c for c in verification['checks'] if not c['ok']], ensure_ascii=False)}\n"
                    f"규칙에 맞게 다시 작성하라.")
        spec = parse(SYSTEM, feedback, LLMUnitSpec, tag=tag + ":retry")
        verification = verify(spec, code, file_text)
        verification["retried"] = True
    spec.techStack = normalize_tech(spec.techStack)
    record = build_record(unit=unit, codebase=data["codebase"], spec=spec, verification=verification, code=code,
                          model=LLM_MODEL, project_summary=project_summary, selection_reason=reason)
    record["isCoreFeature"] = spec.isCoreFeature
    return record


def jobs(only=None):
    for sel_file in sorted(SELECTIONS_DIR.glob("*.json")):
        if only and sel_file.stem not in only:
            continue
        sel = json.loads(sel_file.read_text())
        data = json.loads((UNITS_DIR / sel_file.name).read_text())
        by_key = {u["unitKey"]: u for u in data["units"]}
        for p in sel["picks"]:
            if p["unitKey"] not in by_key:
                print(f"  [stale-selection] {p['unitKey']} (step4를 다시 실행하세요)")
                continue
            yield by_key[p["unitKey"]], data, sel["projectSummary"], p["reason"]


def spec_path(unit, data):
    return SPECS_DIR / data["codebase"]["codebase_id"] / f"{unit_file_id(unit['unitKey'])}.json"


def is_current_spec(path, unit):
    """같은 코드·같은 프롬프트 버전으로 만든 명세만 재사용한다."""
    if not path.exists():
        return False
    meta = json.loads(path.read_text())["meta"]
    return meta.get("codeHash") == unit["codeHash"] and meta.get("promptVersion") == PROMPT_VERSION


def run(args):
    todo = []
    for unit, data, summary, reason in jobs(args.only):
        out = spec_path(unit, data)
        if args.force or not is_current_spec(out, unit):
            todo.append((unit, data, summary, reason, out))
    if args.limit:
        todo = todo[:args.limit]
    print(f"생성할 명세 {len(todo)}개")

    def work(job):
        unit, data, summary, reason, out = job
        try:
            rec = generate(unit, data, summary, reason, tag=f"spec:{unit['unitKey']}")
        except Exception as e:
            return unit["unitKey"], f"error: {e}"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(rec, ensure_ascii=False, indent=2))
        return unit["unitKey"], rec["meta"]["verification"]["status"]

    stats = Counter()
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        for key, status in pool.map(work, todo):
            stats[status.split(":")[0]] += 1
            if status not in ("passed",):
                print(f"  [{status}] {key}")
    print(dict(stats))


def reverify(args):
    """LLM 호출 없이 저장된 명세의 검증만 다시 수행한다 (검증 규칙을 바꿨을 때)."""
    from config import CODEBASES_FILE
    repo_of = {cb["codebase_id"]: cb["primary_repo_id"] for cb in json.loads(CODEBASES_FILE.read_text())["codebases"]}
    fields = set(LLMUnitSpec.model_fields)
    stats = Counter()
    for f in sorted(SPECS_DIR.glob("*/*.json")):
        rec = json.loads(f.read_text())
        spec = LLMUnitSpec(**{k: rec[k] for k in fields})
        file_text = (REPOS_DIR / str(repo_of[rec["source"]["codebaseId"]]) / rec["source"]["path"]).read_bytes() \
            .decode("utf-8", "replace")
        verification = verify(spec, rec["code"], file_text)
        verification["retried"] = rec["meta"]["verification"].get("retried", False)
        rec["meta"]["verification"] = verification
        f.write_text(json.dumps(rec, ensure_ascii=False, indent=2))
        stats[verification["status"]] += 1
    print(dict(stats))


def jaccard(a, b):
    a, b = {x.lower() for x in a}, {x.lower() for x in b}
    return len(a & b) / len(a | b) if a | b else 1.0


def consistency(args):
    pool_jobs = list(jobs(args.only))
    random.Random(42).shuffle(pool_jobs)
    sample = pool_jobs[:args.sample]
    report = []
    for unit, data, summary, reason in sample:
        with ThreadPoolExecutor(max_workers=args.consistency) as ex:
            recs = list(ex.map(lambda i: generate(unit, data, summary, reason, tag=f"consistency:{i}"),
                               range(args.consistency)))
        pairs = list(combinations(recs, 2))
        row = {
            "unitId": unit["unitKey"],
            "categoryAgreement": max(Counter(r["featureCategory"] for r in recs).values()) / len(recs),
            "coreFeatureAgreement": max(Counter(r["isCoreFeature"] for r in recs).values()) / len(recs),
            "techStackJaccard": round(sum(jaccard(a["techStack"], b["techStack"]) for a, b in pairs) / len(pairs), 2),
            "sideEffectsJaccard": round(sum(jaccard(a["sideEffects"], b["sideEffects"]) for a, b in pairs) / len(pairs), 2),
            "verification": [r["meta"]["verification"]["status"] for r in recs],
            "titles": [r["title"] for r in recs],
            "categories": [r["featureCategory"] for r in recs],
            "skillSignals": [r["skillSignals"] for r in recs],
        }
        report.append(row)
        print(json.dumps({k: row[k] for k in ("unitId", "categoryAgreement", "techStackJaccard", "titles")},
                         ensure_ascii=False))
    summary = {k: round(sum(r[k] for r in report) / len(report), 3)
               for k in ("categoryAgreement", "coreFeatureAgreement", "techStackJaccard", "sideEffectsJaccard")}
    summary["verificationPassRate"] = round(
        sum(s == "passed" for r in report for s in r["verification"]) / (len(report) * args.consistency), 3)
    print("summary", summary)
    (DATA / "consistency_report.json").write_text(
        json.dumps({"model": LLM_MODEL, "runs": args.consistency, "summary": summary, "units": report},
                   ensure_ascii=False, indent=1))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--consistency", type=int)
    ap.add_argument("--sample", type=int, default=10)
    ap.add_argument("--reverify", action="store_true")
    args = ap.parse_args()
    if args.reverify:
        reverify(args)
    elif args.consistency:
        consistency(args)
    else:
        run(args)


if __name__ == "__main__":
    main()

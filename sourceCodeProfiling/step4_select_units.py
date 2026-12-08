"""코드베이스별로 LLM이 후보 단위 중 핵심 기능 구현을 고른다.

결과: data/selections/<codebase_id>.json
사용: python step4_select_units.py [--only <codebase_id>...] [--dry-run]
"""
import argparse
import hashlib
import json
import math
from concurrent.futures import ThreadPoolExecutor

from config import LLM_MODEL, REPOS_DIR, SELECTIONS_DIR, UNITS_DIR
from llm import parse
from spec_schema import Selection

MIN_CANDIDATE_LINES = 8
MAX_LISTED = 400
STUDENT_MIN_SHARE = 0.05
STUDENT_GUARANTEE = 3

SYSTEM = """너는 대학 소프트웨어 프로젝트의 소스코드를 검토해 학생들의 구현 역량을 파악하는 시니어 개발자다.
후보 목록에서 이 프로젝트의 기능을 '실제로 구현한' 함수/메서드/컴포넌트를 고른다.

선정 기준
1. 서비스의 기능이나 기술적 도전을 직접 구현한 코드를 우선한다 (알고리즘, 데이터 처리, 외부 연동, 핵심 화면, API 처리 등).
2. 서로 다른 기능이 고루 포함되도록 한다. 같은 기능의 비슷한 함수를 여러 개 고르지 않는다.
3. 다음은 고르지 않는다: 단순 getter/setter, 생성자, 설정·초기화 보일러플레이트, 다른 함수를 그대로 호출만 하는 래퍼,
   테스트, 자동 생성 코드, 프레임워크 템플릿을 그대로 둔 코드.
4. 최대 {k}개까지, 중요한 순서대로 고른다. 후보가 빈약하면 더 적게 골라도 된다.
index는 후보 목록의 [번호]를 그대로 쓴다."""


def readme(repo_dir, limit=3000):
    for p in sorted(repo_dir.glob("*")):
        if p.is_file() and p.name.lower().startswith("readme"):
            return p.read_text(errors="replace")[:limit]
    return "(README 없음)"


def candidates(data):
    return [u for u in data["units"]
            if not u["isTest"] and not u["duplicateOf"] and u["loc"] >= MIN_CANDIDATE_LINES]


def fingerprint(data, cands):
    """후보 목록이 바뀌었는지 판단하는 값. 같으면 이전 선정 결과를 그대로 쓴다."""
    items = sorted(f"{u['unitKey']}:{u['codeHash']}" for u in cands)
    return hashlib.sha256("\n".join([data["head"], *items]).encode()).hexdigest()


def is_up_to_date(cb_file):
    out = SELECTIONS_DIR / cb_file.name
    if not out.exists():
        return False
    data = json.loads(cb_file.read_text())
    return json.loads(out.read_text()).get("fingerprint") == fingerprint(data, candidates(data))


def top_author(u):
    return u["authorship"][0]["githubId"] if u["authorship"] else "?"


def pick_budget(n):
    return min(30, max(3, round(math.sqrt(n) * 1.5)))


def build_prompt(data, cands):
    listed = sorted(cands, key=lambda u: -u["loc"])[:MAX_LISTED]
    listed.sort(key=lambda u: (u["path"], u["startLine"]))
    lines = [f"[{i}] {u['path']}::{u['qualifiedName']} ({u['kind']}, {u['loc']}줄, 주 작성자 {top_author(u)}) {u['signature'][:120]}"
             for i, u in enumerate(listed)]
    cb = data["codebase"]
    user = (f"# 프로젝트\n저장소: {cb['primary_url']}\n수업: {', '.join(c['name'] for c in cb['courses'])}\n\n"
            f"# README (앞부분)\n{readme(REPOS_DIR / str(cb['primary_repo_id']))}\n\n"
            f"# 후보 목록 ({len(listed)}개)\n" + "\n".join(lines))
    return listed, user


def guarantee_students(data, cands, picked_keys):
    """기여 비율이 일정 이상인 학생마다 본인이 주로 작성한 단위를 최소 몇 개 포함시킨다."""
    added = []
    for author in data["authors"]:
        if not author["studentIds"] or author["share"] < STUDENT_MIN_SHARE:
            continue
        own = [u for u in cands if u["authorship"] and u["authorship"][0]["githubId"] == author["githubId"]
               and u["authorship"][0]["share"] >= 0.5]
        have = sum(1 for u in own if u["unitKey"] in picked_keys)
        for u in sorted(own, key=lambda u: -u["loc"]):
            if have >= STUDENT_GUARANTEE:
                break
            if u["unitKey"] not in picked_keys:
                picked_keys.add(u["unitKey"])
                added.append({"unitKey": u["unitKey"], "reason": f"학생 커버리지 보장 ({author['githubId']})",
                              "by": "coverage"})
                have += 1
    return added


def select(cb_file, dry_run=False):
    data = json.loads(cb_file.read_text())
    cb = data["codebase"]
    cands = candidates(data)
    out = SELECTIONS_DIR / cb_file.name
    if not cands:
        result = {"codebaseId": cb["codebase_id"], "projectSummary": "", "picks": [], "note": "후보 없음",
                  "fingerprint": fingerprint(data, cands)}
        out.write_text(json.dumps(result, ensure_ascii=False, indent=1))
        return result
    k = pick_budget(len(cands))
    listed, user = build_prompt(data, cands)
    if dry_run:
        return {"codebaseId": cb["codebase_id"], "candidates": len(cands), "listed": len(listed), "k": k,
                "promptChars": len(SYSTEM) + len(user)}

    sel = parse(SYSTEM.format(k=k), user, Selection, tag=f"select:{cb['codebase_id']}")
    picks, keys = [], set()
    for p in sel.picks[:k]:
        if 0 <= p.index < len(listed) and listed[p.index]["unitKey"] not in keys:
            keys.add(listed[p.index]["unitKey"])
            picks.append({"unitKey": listed[p.index]["unitKey"], "reason": p.reason, "by": "llm"})
    picks += guarantee_students(data, cands, keys)
    result = {"codebaseId": cb["codebase_id"], "model": LLM_MODEL, "projectSummary": sel.projectSummary,
              "candidates": len(cands), "budget": k, "picks": picks, "fingerprint": fingerprint(data, cands)}
    out.write_text(json.dumps(result, ensure_ascii=False, indent=1))
    return result


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()
    SELECTIONS_DIR.mkdir(parents=True, exist_ok=True)
    files = sorted(UNITS_DIR.glob("*.json"))
    if args.only:
        files = [f for f in files if f.stem in args.only]
    if not args.force and not args.dry_run:
        files = [f for f in files if not is_up_to_date(f)]
    # 더 이상 없는 코드베이스의 선정 결과는 step5·6이 읽지 않도록 지운다
    if not args.only and not args.dry_run:
        current = {f.name for f in UNITS_DIR.glob("*.json")}
        for stale in SELECTIONS_DIR.glob("*.json"):
            if stale.name not in current:
                stale.unlink()
    with ThreadPoolExecutor(max_workers=6) as pool:
        for f, res in zip(files, pool.map(lambda f: select(f, args.dry_run), files)):
            if args.dry_run:
                print(res)
            else:
                n_cov = sum(p["by"] == "coverage" for p in res["picks"])
                print(f"{f.stem}: picks={len(res['picks'])} (coverage +{n_cov}) {res['projectSummary'][:60]}")


if __name__ == "__main__":
    main()

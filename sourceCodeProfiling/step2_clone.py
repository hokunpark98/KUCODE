"""targets.json의 저장소를 전체 히스토리와 함께 내려받고, 커밋이나 파일 내용을 공유하는 fork/복사본을 하나의 코드베이스로 묶는다.

결과: data/repos/<repo_id>/ (git 저장소), data/codebases.json
"""
import base64
import json
import os
import shutil
import signal
import subprocess
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor

from config import CODEBASES_FILE, REPOS_DIR, TARGETS_FILE, github_token

SAME_CODEBASE_JACCARD = 0.5
SAME_CONTENT_JACCARD = 0.8
# 이보다 많은 저장소에 들어 있는 blob(빈 파일, LICENSE 등)은 비교 후보를 찾는 데 쓰지 않는다
COMMON_BLOB_REPOS = 50
# 수업 템플릿에 큰 바이너리가 들어 있어 1GB가 넘는 저장소가 있다 (약 1MB/s)
CLONE_TIMEOUT = int(os.getenv("SCP_CLONE_TIMEOUT", "3600"))
FETCH_TIMEOUT = int(os.getenv("SCP_FETCH_TIMEOUT", "1800"))


def git(*args, cwd=None, check=True):
    return subprocess.run(["git", *args], cwd=cwd, check=check, capture_output=True, text=True).stdout


def auth_env():
    # 토큰을 명령 인자로 넘기면 ps에 보이므로 환경변수로 git 설정을 넘긴다.
    basic = base64.b64encode(f"x-access-token:{github_token()}".encode()).decode()
    return {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": "http.extraHeader", "GIT_CONFIG_VALUE_0": f"Authorization: Basic {basic}"}


def network_git(*args, cwd=None, timeout):
    """시간 초과 시 fetch-pack 같은 자식 프로세스까지 함께 종료한다."""
    proc = subprocess.Popen(["git", *args], cwd=cwd, env=auth_env(), stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, start_new_session=True)
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        proc.communicate()
        raise
    if proc.returncode:
        raise subprocess.CalledProcessError(proc.returncode, args, out, err)
    return out


def remote_head(dest):
    branch = git("rev-parse", "--abbrev-ref", "origin/HEAD", cwd=dest, check=False).strip()
    return branch if branch and branch != "origin/HEAD" else None


def clone(repo):
    dest = REPOS_DIR / str(repo["id"])
    fresh = False
    try:
        if (dest / ".git").exists():
            network_git("fetch", "--quiet", "--prune", "origin", cwd=dest, timeout=FETCH_TIMEOUT)
            if remote_head(dest) is None:
                try:
                    network_git("remote", "set-head", "origin", "--auto", cwd=dest, timeout=120)
                except subprocess.CalledProcessError:
                    pass
            branch = remote_head(dest)
            if branch is None:
                if not git("for-each-ref", "refs/remotes", cwd=dest).strip():
                    return {"status": "empty"}
                return {"status": "clone_failed", "error": "원격 기본 브랜치를 찾을 수 없음"}
            git("reset", "--quiet", "--hard", branch, cwd=dest)
        else:
            fresh = True
            network_git("clone", "--quiet", repo["url"] + ".git", str(dest), timeout=CLONE_TIMEOUT)
    except subprocess.CalledProcessError as e:
        return {"status": "clone_failed", "error": (e.stderr or "").strip()[-300:]}
    except subprocess.TimeoutExpired:
        # 받다 만 저장소가 남으면 다음 실행에서 fetch 경로로 들어가 깨진 상태로 쓰이므로 지운다
        if fresh:
            shutil.rmtree(dest, ignore_errors=True)
        return {"status": "clone_timeout"}

    head = git("rev-parse", "HEAD", cwd=dest, check=False).strip()
    if not head or head == "HEAD":
        return {"status": "empty"}
    commits = git("rev-list", "--all", cwd=dest).split()
    blobs = {line.split()[2] for line in git("ls-tree", "-r", "HEAD", cwd=dest).splitlines()
             if line.split()[1] == "blob"}
    return {"status": "ok", "head": head, "commit_count": len(commits), "file_count": len(blobs),
            "_commits": set(commits), "_blobs": blobs}


def group_codebases(repos):
    parent = {r["id"]: r["id"] for r in repos}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    ok = [r for r in repos if r["clone"]["status"] == "ok"]

    # 모든 쌍을 비교하면 저장소 수의 제곱이 되므로, 커밋이나 흔하지 않은 blob을 하나라도 공유하는 쌍만 비교한다.
    by_commit, by_blob = defaultdict(set), defaultdict(set)
    for i, r in enumerate(ok):
        for c in r["clone"]["_commits"]:
            by_commit[c].add(i)
        for b in r["clone"]["_blobs"]:
            by_blob[b].add(i)
    pairs = set()
    for index in (by_commit, by_blob):
        for members in index.values():
            if 1 < len(members) <= (COMMON_BLOB_REPOS if index is by_blob else len(ok)):
                ordered = sorted(members)
                pairs.update((x, y) for n, x in enumerate(ordered) for y in ordered[n + 1:])

    for i, j in pairs:
        a, b = ok[i], ok[j]
        ca, cb = a["clone"]["_commits"], b["clone"]["_commits"]
        shared = len(ca & cb)
        same_history = shared and (a["clone"]["head"] in cb or b["clone"]["head"] in ca
                                   or shared / len(ca | cb) >= SAME_CODEBASE_JACCARD)
        ba, bb = a["clone"]["_blobs"], b["clone"]["_blobs"]
        # 히스토리 없이 코드만 복사해 올린 경우
        same_content = ba and bb and len(ba & bb) / len(ba | bb) >= SAME_CONTENT_JACCARD
        if same_history or same_content:
            parent[find(a["id"])] = find(b["id"])

    groups = {}
    for r in ok:
        groups.setdefault(find(r["id"]), []).append(r)
    return list(groups.values())


def main():
    REPOS_DIR.mkdir(parents=True, exist_ok=True)
    courses = json.loads(TARGETS_FILE.read_text())
    repos = {}
    for c in courses:
        for r in c["repos"]:
            r = repos.setdefault(r["id"], {**r, "courses": []})
            r["courses"].append({k: c[k] for k in ("id", "course_id", "name", "year", "semester")})

    with ThreadPoolExecutor(max_workers=8) as pool:
        for repo, result in zip(repos.values(), pool.map(clone, repos.values())):
            repo["clone"] = result
            print(f"[{result['status']}] {repo['url']} "
                  f"commits={result.get('commit_count', '-')} files={result.get('file_count', '-')}")

    codebases = []
    for members in group_codebases(list(repos.values())):
        primary = max(members, key=lambda r: (r["clone"]["commit_count"], r["clone"]["file_count"]))
        all_commits = set().union(*(m["clone"]["_commits"] for m in members))
        codebases.append({
            "codebase_id": f"cb_{primary['id']}",
            "primary_repo_id": primary["id"],
            "primary_url": primary["url"],
            "head": primary["clone"]["head"],
            "commit_count": len(all_commits),
            "courses": list({c["id"]: c for m in members for c in m["courses"]}.values()),
            "member_repos": [{
                "repo_id": m["id"], "url": m["url"], "owner_github_id": m["owner_github_id"],
                "owner_student_ids": m["owner_student_ids"], "head": m["clone"]["head"],
                "contributors": m["contributors"], "courses": m["courses"],
            } for m in members],
        })

    skipped = [{"repo_id": r["id"], "url": r["url"], "owner_github_id": r["owner_github_id"],
                "owner_student_ids": r["owner_student_ids"], **r["clone"]}
               for r in repos.values() if r["clone"]["status"] != "ok"]
    CODEBASES_FILE.write_text(json.dumps({"codebases": codebases, "skipped": skipped},
                                         ensure_ascii=False, indent=2, default=str))
    print(f"\nrepos={len(repos)} codebases={len(codebases)} skipped={len(skipped)} -> {CODEBASES_FILE}")


if __name__ == "__main__":
    main()

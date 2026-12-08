"""코드베이스별로 함수/메서드 후보를 추출하고 git blame으로 학생별 작성 비율을 붙인다.

결과: data/units/<codebase_id>.json
"""
import json
import re
import subprocess
import urllib.request
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor

import psycopg

from config import CODEBASES_FILE, REPOS_DIR, UNITS_DIR, db_conninfo, github_token
from extract import MAX_FILE_BYTES, extract_units, is_source_file, is_test_file

MIN_UNIT_LINES = 5
NOREPLY_RE = re.compile(r"^(?:\d+\+)?([^@]+)@users\.noreply\.github\.com$", re.I)


def git(repo_dir, *args):
    return subprocess.run(["git", *args], cwd=repo_dir, capture_output=True, text=True, errors="replace").stdout


def load_identity_tables(codebases):
    repo_ids = [m["repo_id"] for cb in codebases for m in cb["member_repos"]]
    with psycopg.connect(db_conninfo()) as conn:
        conn.read_only = True
        sha_login = dict(conn.execute(
            "SELECT sha, author_github_id FROM repo_repo_commit WHERE repo_id = ANY(%s) AND author_github_id <> ''",
            (repo_ids,)).fetchall())
        students = defaultdict(list)
        for sid, gh in conn.execute("SELECT id, github_id FROM account_student WHERE github_id <> ''"):
            students[gh.lower()].append(sid)
    return sha_login, dict(students)


def blame(repo_dir, path):
    """줄 번호(1-base) -> (commit sha, author email, author name)"""
    out = git(repo_dir, "blame", "-w", "-M", "--line-porcelain", "HEAD", "--", path)
    lines, cur, line_no, info = {}, None, 0, {}
    for raw in out.splitlines():
        if raw.startswith("\t"):
            line_no += 1
            lines[line_no] = (cur, info.get("author-mail", "").strip("<>").lower(), info.get("author", ""))
            continue
        parts = raw.split(" ")
        if len(parts[0]) == 40 and len(parts) >= 3 and parts[1].isdigit():
            cur, info = parts[0], {}
        else:
            key, _, val = raw.partition(" ")
            info[key] = val
    return lines


class AuthorResolver:
    def __init__(self, sha_login, known_logins, owner, repo):
        self.sha_login = {s: l for s, l in sha_login.items() if l and l.lower() != "unknown"}
        self.known = {l.lower(): l for l in known_logins}
        self.email_login = {}
        self.api_cache = {}
        self.owner, self.repo = owner, repo

    def learn(self, sha, email):
        login = self.sha_login.get(sha)
        if login and email:
            self.email_login.setdefault(email, login)

    def _api_login(self, sha, email):
        if email not in self.api_cache:
            req = urllib.request.Request(
                f"https://api.github.com/repos/{self.owner}/{self.repo}/commits/{sha}",
                headers={"Authorization": f"token {github_token()}", "Accept": "application/vnd.github+json"})
            try:
                data = json.load(urllib.request.urlopen(req, timeout=15))
                self.api_cache[email] = (data.get("author") or {}).get("login")
            except Exception:
                self.api_cache[email] = None
        return self.api_cache[email]

    def resolve(self, sha, email, name):
        login, how = self._resolve(sha, email, name)
        return self.known.setdefault(login.lower(), login), how

    def _resolve(self, sha, email, name):
        if sha in self.sha_login:
            return self.sha_login[sha], "db_commit"
        m = NOREPLY_RE.match(email or "")
        if m:
            return m.group(1), "noreply_email"
        if email in self.email_login:
            return self.email_login[email], "email_learned"
        if name and name.lower() in self.known:
            return self.known[name.lower()], "name_match"
        login = self._api_login(sha, email or name)
        if login:
            return login, "github_api"
        return f"unknown:{email or name}", "unresolved"


def process(args):
    cb, sha_login, students = args
    repo_dir = REPOS_DIR / str(cb["primary_repo_id"])
    known = {c for m in cb["member_repos"] for c in m["contributors"]} | {m["owner_github_id"] for m in cb["member_repos"]}
    owner, repo = cb["primary_url"].rstrip("/").split("/")[-2:]
    # 뒤에 오는 GitHub 표기(대소문자)가 우선한다
    resolver = AuthorResolver(sha_login, [*students, *sorted(known)], owner, repo)
    for line in git(repo_dir, "log", "--all", "--format=%H %ae").splitlines():
        sha, _, email = line.partition(" ")
        resolver.learn(sha, email.lower())

    files = [l for l in git(repo_dir, "ls-files").splitlines() if is_source_file(l)]
    units, file_stats, author_lines, resolution = [], [], Counter(), Counter()
    for path in files:
        fp = repo_dir / path
        if not fp.is_file() or fp.stat().st_size > MAX_FILE_BYTES:
            continue
        src = fp.read_bytes()
        try:
            found = [u for u in extract_units(path, src) if u.loc >= MIN_UNIT_LINES]
        except Exception as e:  # 파서 실패 파일은 건너뛰고 기록만 남긴다
            file_stats.append({"path": path, "error": str(e)[:200]})
            continue
        line_authors = {}
        for no, (sha, email, name) in blame(repo_dir, path).items():
            login, how = resolver.resolve(sha, email, name)
            line_authors[no] = (login, sha)
            resolution[how] += 1
        src_lines = src.decode("utf-8", "replace").splitlines()
        for no, (login, _) in line_authors.items():
            if no <= len(src_lines) and src_lines[no - 1].strip():
                author_lines[login] += 1
        file_stats.append({"path": path, "lines": len(src_lines), "units": len(found)})

        for u in found:
            counter, commits = Counter(), defaultdict(set)
            for no in range(u.start_line, u.end_line + 1):
                if no in line_authors and no <= len(src_lines) and src_lines[no - 1].strip():
                    login, sha = line_authors[no]
                    counter[login] += 1
                    commits[login].add(sha)
            total = sum(counter.values()) or 1
            units.append({
                "unitKey": f"{cb['codebase_id']}:{u.path}::{u.qualified_name}:{u.start_line}",
                "path": u.path, "language": u.language, "kind": u.kind, "name": u.name,
                "qualifiedName": u.qualified_name, "startLine": u.start_line, "endLine": u.end_line,
                "loc": u.loc, "signature": u.signature, "isTest": is_test_file(u.path),
                "codeHash": u.code_hash, "normHash": u.norm_hash,
                "authorship": [{
                    "githubId": login, "studentIds": students.get(login.lower(), []),
                    "lines": n, "share": round(n / total, 3), "commits": len(commits[login]),
                } for login, n in counter.most_common()],
            })

    total_lines = sum(author_lines.values()) or 1
    return {
        "codebase": cb, "head": cb["head"],
        "stats": {"files": len(file_stats), "units": len(units), "blameResolution": dict(resolution)},
        "authors": [{"githubId": l, "studentIds": students.get(l.lower(), []), "lines": n,
                     "share": round(n / total_lines, 3)} for l, n in author_lines.most_common()],
        "files": file_stats, "units": units,
    }


def main():
    UNITS_DIR.mkdir(parents=True, exist_ok=True)
    codebases = json.loads(CODEBASES_FILE.read_text())["codebases"]
    sha_login, students = load_identity_tables(codebases)
    results = []
    with ProcessPoolExecutor(max_workers=12) as pool:
        for res in pool.map(process, [(cb, sha_login, students) for cb in codebases]):
            results.append(res)
            s = res["stats"]
            print(f"{res['codebase']['primary_url'][19:]:45s} files={s['files']:4d} units={s['units']:5d} "
                  f"authors={','.join(a['githubId'] for a in res['authors'][:4])}")

    # 서로 다른 코드베이스에 같은 코드가 있으면 첫 번째만 원본으로 본다 (보일러플레이트, 복사한 라이브러리 등)
    owner_of = {}
    for res in sorted(results, key=lambda r: r["codebase"]["codebase_id"]):
        for u in res["units"]:
            first = owner_of.setdefault(u["normHash"], u["unitKey"])
            u["duplicateOf"] = None if first == u["unitKey"] else first

    for res in results:
        (UNITS_DIR / f"{res['codebase']['codebase_id']}.json").write_text(
            json.dumps(res, ensure_ascii=False, indent=1))
    current = {f"{res['codebase']['codebase_id']}.json" for res in results}
    for stale in UNITS_DIR.glob("*.json"):
        if stale.name not in current:
            stale.unlink()
    total = sum(len(r["units"]) for r in results)
    dup = sum(1 for r in results for u in r["units"] if u["duplicateOf"])
    print(f"\ncodebases={len(results)} units={total} duplicates={dup} -> {UNITS_DIR}")


if __name__ == "__main__":
    main()

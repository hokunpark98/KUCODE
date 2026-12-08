"""실험 대상 수업의 수강생과 프로젝트 저장소 목록을 KUCODE DB에서 읽어 data/targets.json으로 저장한다 (읽기 전용)."""
import json
from collections import defaultdict

import psycopg
from psycopg.rows import dict_row

from config import DATA, TARGET_COURSES, TARGETS_FILE, db_conninfo

COURSE_SQL = """
SELECT id, course_id, year, semester, name, prof
FROM course_course
WHERE replace(name, ' ', '') = replace(%s, ' ', '') AND year = %s AND semester = %s
ORDER BY course_id
"""

ALL_COURSES_SQL = """
SELECT id, course_id, year, semester, name, prof
FROM course_course
ORDER BY year, semester, course_id
"""

STUDENT_SQL = """
SELECT s.id AS student_id, s.name, s.github_id
FROM course_course_registration r JOIN account_student s ON s.id = r.student_id
WHERE r.course_id = %s
ORDER BY s.id
"""

REPO_SQL = """
SELECT r.id, r.url, r.owner_github_id, r.name, r.default_branch, r.github_availability,
       r.forked, r.commit_count, r.contributors, r.language_percentage, r.description
FROM course_course_project p JOIN repo_repository r ON r.id = p.repo_id
WHERE p.course_id = %s
ORDER BY r.owner_github_id
"""


def main():
    DATA.mkdir(parents=True, exist_ok=True)
    courses = []
    with psycopg.connect(db_conninfo(), row_factory=dict_row) as conn:
        conn.read_only = True
        if TARGET_COURSES is None:
            target_rows = conn.execute(ALL_COURSES_SQL).fetchall()
        else:
            target_rows = [row for name, year, semester in TARGET_COURSES
                           for row in conn.execute(COURSE_SQL, (name, year, semester)).fetchall()]
        for course in target_rows:
            students = conn.execute(STUDENT_SQL, (course["id"],)).fetchall()
            by_github = defaultdict(list)
            for s in students:
                if s["github_id"]:
                    by_github[s["github_id"].lower()].append(s["student_id"])
            repos = []
            for r in conn.execute(REPO_SQL, (course["id"],)).fetchall():
                contributors = [c.strip() for c in (r.pop("contributors") or "").split(",") if c.strip()]
                r["contributors"] = contributors
                r["owner_student_ids"] = by_github.get((r["owner_github_id"] or "").lower(), [])
                repos.append(r)
            courses.append({**course, "students": students, "repos": repos})
            print(f"{course['name']} {course['year']}-{course['semester']} {course['course_id']}: "
                  f"students={len(students)} repos={len(repos)}")

    TARGETS_FILE.write_text(json.dumps(courses, ensure_ascii=False, indent=2, default=str))
    print(f"saved {TARGETS_FILE}")


if __name__ == "__main__":
    main()

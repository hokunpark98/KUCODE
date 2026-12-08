"""Shared read-only course matching plan for preview and synchronization."""
import re
from collections import Counter, defaultdict

CODE = r"([A-Z]{2,8}[0-9]{3})[-_ ]?([0-9]{2})"
TERM = r"(20[0-9]{2}|[0-9]{2})([12])"
SUFFIX = re.compile(r"(?=" + CODE + r"$)")
PREFIX = re.compile(r"^" + TERM + r"(?:R|[-_. ]|(?=[A-Z]{2,8}[0-9]{3}[-_ ]?[0-9]{2}$))")
FILE = re.compile(r"^V?" + TERM + r"R?" + CODE + r"(?=$|[-_.\s])")

def make_key(year, semester, code, section):
    return (int(year) if len(year) == 4 else 2000 + int(year), int(semester), code + '-' + section)

def normalized_code(value):
    m = re.fullmatch(CODE, str(value or '').strip().upper())
    return '-'.join(m.groups()) if m else None

def repository_identities(name):
    name = (name or '').strip().upper()
    prefix = PREFIX.match(name)
    if not prefix:
        return []
    return [make_key(*prefix.groups(), *suffix.groups())
            for suffix in SUFFIX.finditer(name, prefix.end())]

def filename_identity(name):
    m = FILE.match((name or '').strip().upper())
    return make_key(*m.groups()) if m else None

def plan_course_matching(courses, repos, prior, scope=None):
    """Return only aggregate diagnostics and proposed inserts; never writes."""
    by_key = defaultdict(set)
    tokens = defaultdict(set)
    metrics = {}
    for pk, year, semester, code, name, token in courses:
        key = (year, semester, normalized_code(code))
        by_key[key].add(pk)
        if (token or '').strip():
            tokens[token.strip().lower()].add(pk)
        if scope is None or scope == key[:2]:
            metrics[pk] = {'course_id': code, 'name': name, 'existing': 0,
                           'legacy': 0, 'new': 0, 'conflicts': 0}
    linked = defaultdict(set)
    for repo_id, course_pk in prior:
        linked[repo_id].add(course_pk)
    insertions = []
    totals = Counter()
    for repo_id, name in repos:
        old = linked.get(repo_id, set())
        identities = repository_identities(name)
        legacy = set()
        normalized = set().union(*(by_key.get(identity, set()) for identity in identities))
        if name:
            lower = name.lower()
            for token, course_pks in tokens.items():
                if token in lower:
                    legacy.update(course_pks)
        proposed = legacy | normalized
        for pk in old & metrics.keys():
            metrics[pk]['existing'] += 1
        if not proposed:
            if identities and (scope is None or identities[0][:2] == scope):
                totals['unmatched'] += 1
            continue
        conflict = len(proposed) > 1 or bool(old and proposed - old)
        if conflict:
            for pk in (proposed | old) & metrics.keys():
                metrics[pk]['conflicts'] += 1
            continue
        if old:
            continue
        pk = next(iter(proposed))
        if pk not in metrics:
            continue
        kind = 'legacy' if pk in legacy else 'new'
        metrics[pk][kind] += 1
        insertions.append((pk, repo_id, name))
    return list(metrics.values()), insertions, totals['unmatched']

def plan_from_db(scope=None):
    from course.models import Course, Course_project
    from repo.models import Repository
    courses = list(Course.objects.order_by('-year', '-semester', 'course_id').values_list(
        'pk', 'year', 'semester', 'course_id', 'name', 'course_repo_name'))
    rows, additions, unmatched = plan_course_matching(
        courses, Repository.objects.values_list('pk', 'name').iterator(),
        Course_project.objects.exclude(repo_id__isnull=True).values_list('repo_id', 'course_id').iterator(),
        scope,
    )
    return {r[0]: (r[1], r[2]) for r in courses}, rows, additions, unmatched

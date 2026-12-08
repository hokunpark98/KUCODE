import os
import urllib.error
import urllib.request
from functools import lru_cache
from pathlib import Path

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
REPOS_DIR = DATA / "repos"
UNITS_DIR = DATA / "units"
SPECS_DIR = DATA / "specs"
TARGETS_FILE = DATA / "targets.json"
CODEBASES_FILE = DATA / "codebases.json"

# 이 폴더가 들어 있는 KUCODE 저장소 (.env, .envs/.local/django.env를 읽는다)
KUCODE_DIR = Path(os.getenv("KUCODE_DIR", ROOT.parent))

# 분석 대상: None이면 DB의 모든 수업, 아니면 (수업명, 연도, 학기) 목록. 분반은 모두 포함한다.
# SCP_TARGET_COURSES="실전SW프로젝트:2026:1,산학캡스톤디자인:2025:1" 형식으로 덮어쓸 수 있다.
TARGET_COURSES = None
if os.getenv("SCP_TARGET_COURSES", "all").strip().lower() != "all":
    TARGET_COURSES = [(name, int(year), int(semester)) for name, year, semester in
                      (item.rsplit(":", 2) for item in os.environ["SCP_TARGET_COURSES"].split(",") if item.strip())]


def _secrets() -> dict:
    values = {}
    values.update(dotenv_values(KUCODE_DIR / ".envs/.local/django.env"))
    values.update(dotenv_values(KUCODE_DIR / ".env"))
    # KUCODE .env의 OpenAI 키는 무효라서, 이 폴더에 .secrets.env가 없으면 원래 위치의 것을 쓴다.
    values.update(dotenv_values(ROOT / ".secrets.env") if (ROOT / ".secrets.env").exists()
                  else dotenv_values(Path(os.getenv("SCP_SECRETS_FILE", "/home/kucode/dev/rohth/sourceCodeProfiling/.secrets.env"))))
    values.update({k: v for k, v in os.environ.items() if k in values or k.startswith("SCP_")})
    return values


SECRETS = _secrets()


def db_conninfo() -> str:
    # KUCODE DB 컨테이너는 포트를 호스트에 공개하지 않으므로 docker 브리지 IP로 직접 붙는다.
    host = os.getenv("SCP_DB_HOST", "172.22.0.2")
    return (
        f"host={host} port=5432 dbname={SECRETS['DB_NAME']} "
        f"user={SECRETS['DB_USER']} password={SECRETS['DB_PASS']} connect_timeout=5"
    )


GITHUB_TOKEN_FILE = Path(os.getenv("SCP_GITHUB_TOKEN_FILE", "/home/kucode/github-restapi-server/GITHUB_TOKEN"))


@lru_cache(maxsize=1)
def github_token() -> str:
    candidates = [os.getenv("SCP_GITHUB_TOKEN")]
    if GITHUB_TOKEN_FILE.exists():
        candidates += GITHUB_TOKEN_FILE.read_text().splitlines()
    candidates.append(SECRETS.get("GITHUB_TOKEN"))
    for token in filter(None, (c.strip() for c in candidates if c)):
        req = urllib.request.Request("https://api.github.com/rate_limit", headers={"Authorization": f"token {token}"})
        try:
            urllib.request.urlopen(req, timeout=10)
            return token
        except urllib.error.HTTPError:
            continue
    raise RuntimeError("유효한 GitHub 토큰이 없습니다")


def openai_api_key() -> str:
    return SECRETS.get("SCP_OPENAI_API_KEY") or SECRETS["OPENAI_API_KEY"]


LLM_MODEL = SECRETS.get("SCP_LLM_MODEL") or "gpt-5.4-nano"
LLM_BASE_URL = SECRETS.get("SCP_LLM_BASE_URL")  # OpenAI 호환 엔드포인트를 쓸 때만 지정
SELECTIONS_DIR = DATA / "selections"
EXPORT_DIR = DATA / "export"

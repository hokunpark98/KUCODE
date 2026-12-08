"""기능 단위 명세(JSON) 스키마.

LLM은 의미 필드(LLMUnitSpec)만 작성하고, 출처·작성자·원본 코드·해시는 프로그램이 채운다.
featureCategory / sideEffects는 전체 학생을 한 번에 클러스터링한 뒤 라벨을 붙이기 쉽도록 고정 어휘를 쓴다.
"""
import re
import sys
from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, Field

SCHEMA_VERSION = "unit-spec-v1"
PROMPT_VERSION = "spec-v4"

FEATURE_CATEGORIES = {
    "auth-security": "로그인·인증·권한, 암호화/복호화, 개인정보 마스킹 등 보안 처리",
    "api-endpoint": "서버의 HTTP/RPC 엔드포인트 핸들러 (클라이언트에서 API를 호출하는 코드는 external-integration 또는 ui-state-management)",
    "data-access": "DB·영속 저장소 조회/저장, ORM/리포지토리, 쿼리 작성 (메모리 캐시·오브젝트 풀은 해당 없음)",
    "data-processing": "데이터 변환·정제·집계·파싱·ETL",
    "ml-model": "머신러닝/딥러닝 모델 학습·추론·특징 추출",
    "llm-integration": "LLM 호출, 프롬프트 구성, 에이전트·RAG·툴 호출",
    "search-recommendation": "검색, 랭킹, 추천, 유사도 계산",
    "realtime-communication": "웹소켓·채팅·푸시 알림·스트리밍",
    "external-integration": "외부 서비스/서드파티 API 연동 (결제·지도·소셜 등, LLM 제외)",
    "file-media-processing": "파일 업로드·이미지·오디오·영상·문서 처리",
    "ui-component": "화면을 그리는 UI 컴포넌트와 상호작용",
    "ui-state-management": "클라이언트 상태 관리, 데이터 패칭 훅, 캐시",
    "navigation-routing": "화면 전환, 클라이언트 라우팅",
    "form-validation": "입력 폼 처리와 유효성 검증",
    "visualization": "차트·그래프·지도 등 데이터 시각화",
    "game-logic": "게임 플레이 규칙, 캐릭터·AI(행동 트리)·물리·애니메이션·이펙트·오브젝트 풀 등 게임 엔진 로직",
    "device-hardware": "센서·카메라·블루투스·위치 등 기기 기능",
    "background-job": "스케줄러, 배치, 큐 기반 비동기 작업",
    "infra-devops": "설정 로딩, 로깅, 배포, 미들웨어, 모니터링",
    "domain-logic": "위 분류에 속하지 않는 서비스 고유의 비즈니스 규칙·계산·워크플로 조율",
    "utility": "도메인과 무관한 범용 헬퍼 함수 (문자열·날짜 변환 등)",
}
FeatureCategory = Literal[tuple(FEATURE_CATEGORIES)]  # type: ignore[valid-type]

SIDE_EFFECTS = {
    "db-read": "DB 조회", "db-write": "DB 쓰기", "network-call": "HTTP 등 네트워크 호출",
    "llm-call": "LLM API 호출", "file-io": "파일 읽기/쓰기", "ui-render": "화면 렌더링/DOM 변경",
    "state-mutation": "전역/공유 상태 변경", "cache": "캐시 읽기/쓰기", "message-queue": "큐/이벤트 발행·구독",
    "device-io": "기기 하드웨어 접근", "auth-session": "세션/토큰 발급·검증", "none": "부수효과 없음(순수 함수)",
}
SideEffect = Literal[tuple(SIDE_EFFECTS)]  # type: ignore[valid-type]


class NamedMeaning(BaseModel):
    name: str = Field(description="코드에 실제로 등장하는 식별자 이름 그대로")
    meaning: str = Field(description="이 값이 업무적으로 의미하는 바 (한국어 한 구절)")


class LLMUnitSpec(BaseModel):
    isCoreFeature: bool = Field(description="프로젝트의 기능을 실제로 구현한 코드이면 true, 단순 위임/보일러플레이트/설정이면 false")
    title: str = Field(description="기능 이름 (한국어, 25자 이내 명사구)")
    purpose: str = Field(description="무엇을 왜 하는지 한 문장 (한국어, ~한다 체)")
    featureCategory: FeatureCategory
    secondaryCategories: list[FeatureCategory] = Field(description="보조 분류 0~2개")
    techStack: list[str] = Field(description="직접 사용한 외부 프레임워크/라이브러리/외부 서비스의 제품명. 표준 라이브러리·언어·프로젝트 내부 모듈 제외")
    inputs: list[NamedMeaning]
    outputs: str = Field(description="반환값 또는 결과물")
    keyVariables: list[NamedMeaning] = Field(description="핵심 변수/상수/상태 0~5개")
    coreLogic: list[str] = Field(description="핵심 처리 단계 2~7개, 각 단계는 30자 안팎의 일반적 명사구. 코드 식별자·괄호 금지")
    sideEffects: list[SideEffect]
    skillSignals: list[str] = Field(description="드러나는 구현 기법 1~4개. 각 20자 안팎의 일반적 명사구, 식별자·괄호·수치 금지 (예: 재시도와 지수 백오프)")
    complexity: Literal["low", "medium", "high"]
    limitations: list[str] = Field(description="코드에서 확인되는 한계나 위험 0~3개")


class Pick(BaseModel):
    index: int
    reason: str = Field(description="선정 이유 (한국어 한 구절)")


class Selection(BaseModel):
    projectSummary: str = Field(description="프로젝트가 무엇을 하는 서비스인지 한두 문장 (한국어)")
    picks: list[Pick]


IDENT_RE = re.compile(r"[A-Za-z_$][\w$]*")
HANGUL_RE = re.compile(r"[가-힣]")
CODE_IDENT_RE = re.compile(r"[A-Za-z]+_[A-Za-z_]+|[a-z]+[A-Z]\w*|[()`]")

TECH_ALIASES = {
    "unityengine": "Unity", "unity": "Unity", "pil": "Pillow", "pillow": "Pillow", "anthropic": "Anthropic API",
    "openai": "OpenAI API", "langgraph": "LangGraph", "langchain": "LangChain", "langchain_core": "LangChain",
    "langchain_community": "LangChain", "langchain_openai": "LangChain", "langchain_google_genai": "LangChain",
    "google.generativeai": "Gemini API", "google.genai": "Gemini API", "gemini": "Gemini API",
    "psycopg2": "psycopg", "psycopg": "psycopg", "torch": "PyTorch", "pytorch": "PyTorch", "sklearn": "scikit-learn",
    "scikit-learn": "scikit-learn", "cv2": "OpenCV", "opencv": "OpenCV", "numpy": "NumPy", "pandas": "pandas",
    "fastapi": "FastAPI", "sqlalchemy": "SQLAlchemy", "celery": "Celery", "playwright": "Playwright",
    "playwright_stealth": "Playwright", "httpx": "httpx", "requests": "requests", "react": "React",
    "next": "Next.js", "nextjs": "Next.js", "transformers": "Hugging Face Transformers", "neo4j": "Neo4j",
    "elasticsearch": "Elasticsearch", "redis": "Redis", "tqdm": "tqdm", "pydantic": "Pydantic",
    "google generative ai": "Gemini API", "google gemini": "Gemini API", "gemini api": "Gemini API",
    "unitywebrequest": "Unity", "unity engine": "Unity", "postgresql": "PostgreSQL", "postgres": "PostgreSQL",
}
NOT_TECH = {"python", "typescript", "javascript", "java", "kotlin", "c#", "csharp", "dart", "swift", "go", "sql",
            "llm", "ai", "api", "rest api", "threadpoolexecutor", "asyncio", "json"}
STDLIB = set(sys.stdlib_module_names) | {"system", "linq"}


def normalize_tech(items: list[str]) -> list[str]:
    out = []
    for raw in items:
        key = raw.strip().lower()
        top = key.split(".")[0]
        if not key or key in NOT_TECH or top in STDLIB or top in ("app", "src", "lib", "core", "utils", "components"):
            continue
        name = TECH_ALIASES.get(key) or TECH_ALIASES.get(top) or raw.strip()
        if name not in out:
            out.append(name)
    return out


def verify(spec: LLMUnitSpec, code: str, file_text: str = "") -> dict:
    """LLM 출력이 원본 코드와 맞는지 기계적으로 확인한다.

    식별자는 같은 파일까지 허용한다 (모듈 상수, 컴포넌트 상태처럼 단위 밖에서 선언되어 안에서 쓰이는 값).
    """
    idents = set(IDENT_RE.findall(code)) | set(IDENT_RE.findall(file_text))
    checks = []

    def names_found(items):
        names = [i.name for i in items]
        missing = [n for n in names if not (set(IDENT_RE.findall(n)) & idents)]
        return names, missing

    names, missing = names_found(spec.inputs)
    checks.append({"check": "inputs-in-code", "ok": not missing, "missing": missing})
    names, missing = names_found(spec.keyVariables)
    checks.append({"check": "keyVariables-in-code", "ok": not missing, "missing": missing})
    checks.append({"check": "coreLogic-length", "ok": 2 <= len(spec.coreLogic) <= 7})
    checks.append({"check": "secondary-length", "ok": len(spec.secondaryCategories) <= 2
                   and spec.featureCategory not in spec.secondaryCategories})
    korean = all(HANGUL_RE.search(t) for t in (spec.title, spec.purpose))
    checks.append({"check": "korean", "ok": korean})
    checks.append({"check": "title-length", "ok": len(spec.title) <= 40})
    noisy = [s for s in spec.skillSignals if len(s) > 35 or CODE_IDENT_RE.search(s)]
    checks.append({"check": "skillSignals-generic", "ok": not noisy, "noisy": noisy})
    noisy = [s for s in spec.coreLogic if len(s) > 45 or CODE_IDENT_RE.search(s)]
    checks.append({"check": "coreLogic-generic", "ok": not noisy, "noisy": noisy})

    hard = {"inputs-in-code", "keyVariables-in-code", "korean"}
    failed = [c["check"] for c in checks if not c["ok"]]
    status = "failed" if set(failed) & hard else "warn" if failed else "passed"
    return {"status": status, "failed": failed, "checks": checks}


MAX_EMBED_CODE_CHARS = 16_000


def embedding_text(spec: LLMUnitSpec, code: str) -> str:
    """임베딩 입력: 기능 명세 요약 + 원본 코드."""
    if len(code) > MAX_EMBED_CODE_CHARS:
        code = code[:MAX_EMBED_CODE_CHARS] + "\n... (이하 생략)"
    return f"{spec_text(spec)}\n코드:\n{code}"


def spec_text(spec: LLMUnitSpec) -> str:
    """코드를 뺀 명세 요약. '무슨 기능을 어떻게 구현했는가'만 담는다."""
    parts = [
        f"기능: {spec.title}",
        f"목적: {spec.purpose}",
        f"분류: {spec.featureCategory} ({re.sub(r' \(.*\)$', '', FEATURE_CATEGORIES[spec.featureCategory])})",
        f"처리 흐름: {' → '.join(spec.coreLogic)}",
        f"기술: {', '.join(spec.techStack) or '없음'}",
        f"구현 역량: {', '.join(spec.skillSignals)}",
    ]
    return "\n".join(parts)


def build_record(*, unit: dict, codebase: dict, spec: LLMUnitSpec, verification: dict, code: str,
                 model: str, project_summary: str, selection_reason: str) -> dict:
    student_share = sum(a["share"] for a in unit["authorship"] if a["studentIds"])
    return {
        "unitId": unit["unitKey"],
        "schemaVersion": SCHEMA_VERSION,
        "kind": unit["kind"],
        "title": spec.title,
        "purpose": spec.purpose,
        "featureCategory": spec.featureCategory,
        "secondaryCategories": spec.secondaryCategories,
        "techStack": spec.techStack,
        "inputs": [i.model_dump() for i in spec.inputs],
        "outputs": spec.outputs,
        "keyVariables": [k.model_dump() for k in spec.keyVariables],
        "coreLogic": spec.coreLogic,
        "sideEffects": spec.sideEffects,
        "skillSignals": spec.skillSignals,
        "complexity": spec.complexity,
        "limitations": spec.limitations,
        "source": {
            "codebaseId": codebase["codebase_id"],
            "repoUrl": codebase["primary_url"],
            "memberRepoUrls": [m["url"] for m in codebase["member_repos"]],
            "commit": codebase["head"],
            "path": unit["path"],
            "qualifiedName": unit["qualifiedName"],
            "startLine": unit["startLine"],
            "endLine": unit["endLine"],
            "language": unit["language"],
            "courses": [{"courseId": c["course_id"], "name": c["name"], "year": c["year"],
                         "semester": c["semester"]} for c in codebase["courses"]],
            "projectSummary": project_summary,
        },
        "authorship": {
            "primaryStudentId": next((a["studentIds"][0] for a in unit["authorship"] if a["studentIds"]), None),
            "contributors": [{"githubId": a["githubId"], "studentIds": a["studentIds"], "lineShare": a["share"],
                              "lines": a["lines"], "commits": a["commits"]} for a in unit["authorship"]],
            "studentLineShare": round(student_share, 3),
        },
        "specText": spec_text(spec),
        "embeddingText": embedding_text(spec, code),
        "meta": {
            "llm": model,
            "promptVersion": PROMPT_VERSION,
            "language": "ko",
            "verification": verification,
            "codeHash": unit["codeHash"],
            "selectionReason": selection_reason,
            "generatedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        },
        "code": code,
    }

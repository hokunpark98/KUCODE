# 소스코드 기능 분석 결과물 구성 (JSON 예시)

> 학생 프로젝트 저장소의 소스코드를 분석해 만든 **기능 단위 명세**와, NPU 서버에 넘기는 파일들의 구성을 예시와 함께 정리한 문서입니다.
> 예시는 실제 결과에서 추출했으며, 학번은 가운데를 가리고(`2024****99`) 긴 값(원본 코드 등)은 앞부분만 남겼습니다.

## 한눈에 보기

| 항목 | 값 |
|---|---|
| 대상 수업 | 실전SW프로젝트 2026-1, 산학캡스톤디자인 2025-1·2025-2·2026-1 |
| 분석 저장소 | 96개 등록 → 76개 다운로드 → fork·복사본을 묶어 **코드베이스 52개** |
| 추출한 함수/메서드 후보 | 10,367개 |
| 최종 기능 명세 | **666개** (코드베이스 47개) |
| 기능이 연결된 학생 | 62명 / 110명 |
| 명세 생성 LLM | gpt-5.4-nano (`promptVersion: spec-v4`) |
| 임베딩 모델 (NPU) | qwen3-embedding-0.6b |

### 처리 흐름

1. DB에서 대상 수업의 학생·저장소 목록 추출
2. 저장소를 전체 커밋 이력과 함께 다운로드하고, 같은 팀 코드(fork·복사본)를 하나로 묶음
3. 함수/메서드 단위로 코드를 추출하고, `git blame`으로 **줄마다 누가 작성했는지** 계산해 학생과 연결
4. LLM이 코드베이스마다 핵심 기능을 선정
5. 선정된 기능마다 LLM이 명세(JSON)를 작성하고, 원본 코드와 맞는지 자동 검증
6. NPU 서버 전송용 파일로 내보내기

### 내보내는 파일

| 파일 | 형식 | 한 줄(항목) 단위 | 용도 |
|---|---|---|---|
| `embedding_input.jsonl` | JSON Lines | 기능 1개 | NPU 임베딩 입력 |
| `units.jsonl` | JSON Lines | 기능 1개 | 기능 명세 전체 (원본 코드 포함) |
| `students.json` | JSON | 학생 1명 | 학생 → 기능 색인 (학생별 분석용) |
| `manifest.json` | JSON | 파일 전체 1개 | 버전·건수·분류 체계 |

모든 파일은 **`unitId`** 로 서로 연결됩니다.

```
embedding_input.jsonl ──unitId──▶ units.jsonl ◀──unitId── students.json
        │                                                     ▲
        └──(NPU) 임베딩·클러스터링 결과도 unitId로 돌려받음 ────┘ 학생별로 다시 집계
```

---

## 1. `embedding_input.jsonl` — 임베딩 입력

NPU 서버에서 임베딩할 텍스트만 담은 파일입니다. 한 줄에 기능 하나입니다.

| 필드 | 설명 |
|---|---|
| `unitId` | 기능 고유 ID. 결과를 돌려받을 때 키로 사용 |
| `embeddingText` | **임베딩 입력.** 기능 명세 요약 + 원본 코드 |
| `specText` | 코드를 뺀 명세 요약 (비교 실험용) |

### 예시 (한 줄)

```json
{
  "unitId": "cb_1199137953:backend/db/database.py::search_fashion_posts:439",
  "embeddingText": "기능: RRF 기반 하이브리드 패션 이미지 검색\n목적: ...\n분류: ...\n처리 흐름: ...\n기술: ...\n구현 역량: ...\n코드:\ndef search_fashion_posts(\n ...",
  "specText": "기능: RRF 기반 하이브리드 패션 이미지 검색\n목적: ...\n...\n구현 역량: ..."
}
```

### `embeddingText` 실제 내용 (줄바꿈을 풀어서 표시)

```
기능: RRF 기반 하이브리드 패션 이미지 검색
목적: 벡터 유사도와 키워드 검색 결과를 RRF로 융합하고 색상 키워드 보정을 적용해 조건에 맞는 패션 게시물을 상위 N개로 반환한다.
분류: search-recommendation (검색, 랭킹, 추천, 유사도 계산)
처리 흐름: 키워드에서 색상 키워드를 추출 → 기간·소스·계정 조건을 조합해 필터를 구성 → 임베딩 기반 벡터 유사도 점수로 후보군을 조회 → caption_ai·caption_meta 대상으로 키워드 검색 점수를 계산해 후보군을 조회 → 두 랭킹을 RRF로 누적하여 문서 점수를 계산 → 색상 키워드 매칭 시 문서 점수를 가중치로 부스트 → 점수 내림차순 정렬 후 이미지 유효성·패션 여부·이미지 중복을 제거하며 limit까지 결과를 구성
기술: PostgreSQL, psycopg
구현 역량: 하이브리드 검색 파이프라인 구성, RRF 기반 순위 융합 구현, 후보군 과다 수집 후 정제, 이미지 유효성 및 중복 제거
코드:
def search_fashion_posts(
    query_embedding: list[float],
    days: int = 60,
    limit: int = 20,
    sources: list[str] | None = None,
    accounts: list[str] | None = None,
    keywords: list[str] | None = None,
) -> list[dict]:
    """RRF 기반 하이브리드(벡터 + 키워드) 패션 이미지 검색."""
…(이하 생략, 원본 107줄)
```

- 길이: 중간값 약 1,700자, 최대 약 16,600자
- 원본 코드는 16,000자까지 넣고 넘으면 잘라냅니다 (666개 중 6개)

---

## 2. `units.jsonl` — 기능 명세 전체

기능 하나에 대한 모든 정보입니다. 필드는 **누가 채우는지**에 따라 두 종류입니다.

- **LLM이 작성:** 코드를 읽고 기능의 의미를 서술하는 필드
- **프로그램이 채움:** 출처·작성자·원본 코드·해시. LLM을 거치지 않으므로 원본 코드나 출처가 바뀔 수 없음

### 필드 구성

| 구분 | 필드 | 설명 |
|---|---|---|
| 식별 | `unitId` | `<코드베이스>:<파일 경로>::<함수 이름>:<시작 줄>` |
| 식별 | `kind` | `function` / `method` / `component` |
| LLM | `title` | 기능 이름 (일반적인 표현, 25자 이내) |
| LLM | `purpose` | 무엇을 왜 하는지 한 문장 |
| LLM | `featureCategory` | 고정 분류 21개 중 하나 (예: `search-recommendation`) |
| LLM | `secondaryCategories` | 보조 분류 0~2개 |
| LLM | `techStack` | 사용한 프레임워크·라이브러리 (표기 통일) |
| LLM | `inputs` / `outputs` | 입력값과 그 의미 / 반환값 |
| LLM | `keyVariables` | 핵심 변수와 그 의미 |
| LLM | `coreLogic` | 처리 단계 2~7개 |
| LLM | `sideEffects` | 고정 값 12개 중 선택 (예: `db-read`, `llm-call`) |
| LLM | `skillSignals` | 드러나는 구현 역량 1~4개 (학생 간 비교 가능한 일반 표현) |
| LLM | `complexity` | `low` / `medium` / `high` |
| LLM | `limitations` | 코드에서 확인되는 한계 0~3개 |
| LLM | `isCoreFeature` | 실제 기능 구현이면 `true` (`false`는 내보내기에서 제외) |
| 프로그램 | `source` | 수업, 저장소, 커밋, 파일 경로, 줄 범위, 언어, 프로젝트 요약 |
| 프로그램 | `authorship` | 학생별 작성 줄 수·비율·커밋 수 |
| 프로그램 | `code` | **원본 코드 그대로** |
| 프로그램 | `specText` / `embeddingText` | 임베딩용 텍스트 |
| 프로그램 | `meta` | 사용 모델, 프롬프트 버전, 자동 검증 결과, 코드 해시, 선정 이유 |

### 예시 (한 줄, 일부 생략)

```json
{
  "unitId": "cb_1199137953:backend/db/database.py::search_fashion_posts:439",
  "schemaVersion": "unit-spec-v1",
  "kind": "function",
  "title": "RRF 기반 하이브리드 패션 이미지 검색",
  "purpose": "벡터 유사도와 키워드 검색 결과를 RRF로 융합하고 색상 키워드 보정을 적용해 조건에 맞는 패션 게시물을 상위 N개로 반환한다.",
  "featureCategory": "search-recommendation",
  "secondaryCategories": ["data-access"],
  "techStack": ["PostgreSQL", "psycopg"],
  "inputs": [
    { "name": "query_embedding", "meaning": "검색 쿼리의 CLIP 임베딩 벡터로, 벡터 유사도 계산에 사용한다" },
    { "name": "days", "meaning": "posted_at 기준으로 최근 기간 필터를 위한 일 수를 지정한다" },
    { "name": "limit", "meaning": "최종 반환할 문서 수의 상한을 지정한다" }
  ],
  "outputs": "조건을 만족하며 중복·부적절 이미지를 제외한 검색 결과 목록(문서 dict 리스트)을 반환한다.",
  "keyVariables": [
    { "name": "color_keys", "meaning": "키워드에서 추출된 색상 관련 키워드 목록으로, RRF 점수에 가중치 부스트 조건으로 사용한다" },
    { "name": "RRF_K", "meaning": "RRF 보정 상수로, 순위 기반 감쇠 폭을 결정한다" },
    { "name": "CANDIDATE_SIZE", "meaning": "벡터/키워드 검색에서 RRF 계산을 위한 후보군의 최대 크기를 결정한다" }
  ],
  "coreLogic": [
    "키워드에서 색상 키워드를 추출",
    "기간·소스·계정 조건을 조합해 필터를 구성",
    "임베딩 기반 벡터 유사도 점수로 후보군을 조회",
    "caption_ai·caption_meta 대상으로 키워드 검색 점수를 계산해 후보군을 조회",
    "두 랭킹을 RRF로 누적하여 문서 점수를 계산",
    "색상 키워드 매칭 시 문서 점수를 가중치로 부스트",
    "점수 내림차순 정렬 후 이미지 유효성·패션 여부·이미지 중복을 제거하며 limit까지 결과를 구성"
  ],
  "sideEffects": ["db-read"],
  "skillSignals": [
    "하이브리드 검색 파이프라인 구성",
    "RRF 기반 순위 융합 구현",
    "후보군 과다 수집 후 정제",
    "이미지 유효성 및 중복 제거"
  ],
  "complexity": "medium",
  "limitations": [
    "keywords가 있을 때 kw_results 조회가 where에 추가 조건을 올바르게 반영하지 않을 수 있음(쿼리 문자열 구성 방식에 의존)",
    "컬러 매칭은 텍스트 포함 여부 기반으로 고정 가중치만 적용해 정교한 스코어링은 제한됨",
    "모든 예외/오류 처리 없이 DB 호출 및 후처리를 직접 수행함"
  ],
  "isCoreFeature": true,
  "source": {
    "codebaseId": "cb_1199137953",
    "repoUrl": "https://github.com/t2easure/261RCOSE45700",
    "memberRepoUrls": [
      "https://github.com/t2easure/261RCOSE45700",
      "https://github.com/xahn0505/261RCOSE45700-1"
    ],
    "commit": "54de676118c0aecf8e97bd81e9efbc9989de9fad",
    "path": "backend/db/database.py",
    "qualifiedName": "search_fashion_posts",
    "startLine": 439,
    "endLine": 545,
    "language": "python",
    "courses": [
      { "courseId": "COSE457-00", "name": "실전SW프로젝트", "year": 2026, "semester": 1 }
    ],
    "projectSummary": "CRAI(Curated Reference AI)는 패션 MD가 인플루언서/브랜드를 수동 모니터링하던 과정을 자동화하기 위해 … (생략)"
  },
  "authorship": {
    "primaryStudentId": "2024****99",
    "contributors": [
      { "githubId": "t2easure", "studentIds": ["2024****99"], "lineShare": 0.609, "lines": 56, "commits": 10 },
      { "githubId": "corothy29", "studentIds": ["2024****41"], "lineShare": 0.391, "lines": 36, "commits": 1 }
    ],
    "studentLineShare": 1.0
  },
  "specText": "(embedding_input.jsonl의 specText와 동일)",
  "embeddingText": "(embedding_input.jsonl의 embeddingText와 동일)",
  "meta": {
    "llm": "gpt-5.4-nano",
    "promptVersion": "spec-v4",
    "language": "ko",
    "verification": { "status": "warn", "failed": ["coreLogic-generic"], "checks": "(검사 항목별 결과, 생략)" },
    "codeHash": "57b823d70ec9e836352cb058eae91c7ca14db8fdad079355ac6439a259e65f0f",
    "selectionReason": "pgvector(코사인 유사도) 기반 벡터 검색과 ts_rank(키워드) 기반 텍스트 검색을 결과 순위로 결합해 RRF 하이브리드 랭킹을 실제로 수행하는 핵심 데이터 처리/랭킹 로직을 포함함.",
    "generatedAt": "2026-11-07T12:03:38+00:00"
  },
  "code": "def search_fashion_posts(\n    query_embedding: list[float],\n    days: int = 60,\n ... (원본 107줄 그대로, 생략)"
}
```

### 읽는 법

- **`source.memberRepoUrls`**: 같은 코드를 가진 저장소들입니다. 이 예시에서는 `xahn0505`의 저장소가 `t2easure` 저장소의 fork라서 하나로 묶였습니다.
- **`authorship`**: 이 함수 107줄 중 실제 코드 줄을 `t2easure`가 61%, `corothy29`가 39% 작성했다는 뜻입니다. 저장소 소유자가 아니라 **줄 단위 작성자** 기준입니다.
  - `studentLineShare: 1.0`이면 모든 줄을 수강생이 작성한 것입니다.
  - AI·봇이 작성한 줄이 있으면 1.0보다 작아집니다.
- **`meta.verification.status`**: 자동 검증 결과입니다.
  - `passed`: 모든 검사 통과
  - `warn`: 표현상 경고만 있음. 위 예시는 `coreLogic`에 `caption_ai` 같은 식별자가 남아 경고가 붙었습니다.
  - `failed`: 내보내기에서 제외됩니다.

---

## 3. `students.json` — 학생 → 기능 색인

학번을 키로, 그 학생이 작성에 참여한 기능 목록을 담습니다. NPU에서 받은 클러스터 결과를 **학생별로 다시 모을 때** 씁니다. 학생 이름은 넣지 않았습니다.

| 필드 | 설명 |
|---|---|
| (키) | 학번 |
| `githubId` | GitHub 계정 |
| `courses` | 대상 수업 중 수강한 수업 |
| `units[].unitId` | 참여한 기능 |
| `units[].lineShare` / `lines` | 그 기능에서 이 학생이 작성한 비율 / 줄 수 |
| `units[].featureCategory`, `title` | 빠르게 보기 위한 요약 |

### 예시 (학생 1명, 기능 3개만 표시)

```json
{
  "2024****99": {
    "githubId": "t2easure",
    "courses": [
      { "courseId": "COSE457-00", "name": "실전SW프로젝트", "year": 2026, "semester": 1 }
    ],
    "units": [
      {
        "unitId": "cb_1199137953:backend/crawlers/brand_scraper.py::scrape_brand:287",
        "lineShare": 1.0,
        "lines": 240,
        "featureCategory": "file-media-processing",
        "title": "브랜드 페이지 크롤링 이미지 수집"
      },
      {
        "unitId": "cb_1199137953:backend/pipeline/multi_agent_pipeline.py::_trend_agent:130",
        "lineShare": 1.0,
        "lines": 171,
        "featureCategory": "search-recommendation",
        "title": "트렌드 클러스터링 및 트렌드명/요약 생성"
      },
      {
        "unitId": "cb_1199137953:backend/crawlers/instagram_playwright.py::collect_account:113",
        "lineShare": 1.0,
        "lines": 142,
        "featureCategory": "data-access",
        "title": "인스타그램 계정 게시물 정밀 수집"
      }
    ]
  }
}
```

- 기능 목록은 작성 줄 수가 많은 순서입니다.
- 학생 1명당 기능 수는 0개부터 최대 42개까지입니다.
- 기능이 0개인 학생이 48명입니다. 대부분 현재 코드에 본인이 작성한 줄이 없거나(30명), 본인 저장소가 비어 있거나 접근할 수 없는 경우(12명)입니다.

### 학생별 분석에 쓰는 방법 (예정)

NPU에서 각 기능이 어느 클러스터에 속하는지 돌려받으면, 학생의 클러스터 점수를 "그 클러스터 기능에서 학생이 작성한 줄 수의 합"으로 계산합니다.
e-profile에는 점수가 높은 클러스터의 라벨과, 근거가 되는 기능의 `title`·`purpose`·원본 코드를 함께 보여주는 방식입니다.

---

## 4. `manifest.json` — 버전·건수·분류 체계

내보낸 파일 묶음 전체에 대한 정보입니다. 결과를 재현하거나, NPU 결과가 어느 입력으로 만들어졌는지 확인할 때 씁니다.

### 예시 (분류 목록 등 일부 생략)

```json
{
  "createdAt": "2026-11-12T06:51:20+00:00",
  "schemaVersion": "unit-spec-v1",
  "promptVersion": "spec-v4",
  "embedding": {
    "model": "qwen3-embedding-0.6b",
    "inputField": "embeddingText",
    "altInputField": "specText",
    "idField": "unitId",
    "maxCodeChars": 16000,
    "note": "embeddingText는 명세 요약 + 원본 코드, specText는 코드를 뺀 명세 요약이다. …"
  },
  "counts": {
    "units": 666,
    "codebases": 47,
    "studentsWithUnits": 62,
    "studentsTotal": 110,
    "skipped": { "non-core": 48, "verification-failed": 1 },
    "byCategory": { "domain-logic": 90, "llm-integration": 80, "data-access": 78, "api-endpoint": 77, "search-recommendation": 62, "…": "(분류별 건수)" }
  },
  "featureCategories": {
    "auth-security": "로그인·인증·권한, 암호화/복호화, 개인정보 마스킹 등 보안 처리",
    "api-endpoint": "서버의 HTTP/RPC 엔드포인트 핸들러 …",
    "data-access": "DB·영속 저장소 조회/저장, ORM/리포지토리, 쿼리 작성 …",
    "…": "(총 21개)"
  },
  "sideEffects": {
    "db-read": "DB 조회",
    "db-write": "DB 쓰기",
    "network-call": "HTTP 등 네트워크 호출",
    "…": "(총 12개)"
  }
}
```

### 기능 분류 분포 (`featureCategory`, 666개)

| 분류 | 건수 | 분류 | 건수 |
|---|---|---|---|
| domain-logic | 90 | background-job | 24 |
| llm-integration | 80 | realtime-communication | 19 |
| data-access | 78 | ui-component | 17 |
| api-endpoint | 77 | game-logic | 16 |
| search-recommendation | 62 | ui-state-management | 13 |
| data-processing | 51 | ml-model | 10 |
| auth-security | 50 | form-validation | 4 |
| external-integration | 34 | utility · infra-devops · navigation-routing | 각 3 |
| file-media-processing | 31 | device-hardware | 1 |

---

## 5. 품질 지표

| 항목 | 결과 |
|---|---|
| 자동 검증 (715개 생성) | 통과 414 · 경고 300 · 실패 1 |
| 반복 생성 일관성: 분류 일치율 | 83% |
| 반복 생성 일관성: 기술 스택 유사도 (Jaccard) | 0.71 |
| 반복 생성 일관성: 부수효과 유사도 (Jaccard) | 0.92 |
| 코드 줄 중 수강생에게 연결된 비율 | 약 88% |

- 일관성은 같은 함수 12개를 각각 3번씩 생성해 비교한 값입니다.
- 경고는 대부분 처리 단계(`coreLogic`)나 구현 역량(`skillSignals`)에 프레임워크·클래스 이름이 들어간 경우입니다.

---

## 6. 알려진 한계

- **학생 연결:** 기능이 하나도 연결되지 않은 학생이 48명입니다. 현재 코드 기준으로 작성자를 판단하기 때문에, 덮어써진 코드나 fork만 한 경우는 기여로 잡히지 않습니다.
- **분류 정확도:** 경량 모델(nano)이라 일부 분류가 어긋납니다 (예: 텍스처 편집 화면 → `data-access`).
- **기술 스택 일관성:** 반복 생성 시 기술 스택 일치도가 0.71로 상대적으로 낮습니다. import 기반 추출로 보완을 검토 중입니다.

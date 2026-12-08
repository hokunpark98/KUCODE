# 소스코드 기능 명세 → NPU 임베딩/클러스터링 인수인계

KUCODE 서버에서 학생 프로젝트 저장소의 소스코드를 분석해 만든 **기능 단위 명세(JSON)** 를 NPU 서버로 넘깁니다.
NPU 쪽에서 할 일은 다음 세 가지입니다.

1. 명세를 `qwen3-embedding-0.6b`로 임베딩한다.
2. **전체 학생의 전체 기능을 한 번에** 클러스터링한다 (학생별 클러스터가 아님).
3. 클러스터마다 사람이 읽을 수 있는 라벨(자연어)을 붙여 돌려준다.

학생별 분석(e-profile)은 KUCODE 쪽에서 돌려받은 결과를 `unitId`로 학생에게 다시 매핑해서 만듭니다.
그래서 **모든 결과는 반드시 `unitId` 단위로** 돌려주어야 합니다.

---

## 1. 넘겨주는 파일

위치: `kucode 서버:/home/kucode/dev/rohth/sourceCodeProfiling/data/export/`

| 파일 | 크기 | 용도 | NPU 필요 여부 |
|---|---|---|---|
| `embedding_input.jsonl` | 약 2.7MB | 임베딩 입력 (`unitId`, `embeddingText`, `specText`) | **필수** |
| `units.jsonl` | 약 7MB | 기능 명세 전체 (원본 코드 포함) | 라벨링에 사용 권장 |
| `manifest.json` | 4KB | 버전, 건수, 분류 체계 | 참고 |
| `students.json` | 0.2MB | 학생 → 기능 색인 | 불필요 (KUCODE 쪽에서 사용) |

현재 버전 (2026-11-07 기준)

- 기능 명세 **666개**, 코드베이스 47개, 기능이 1개 이상 연결된 학생 62명
- 대상 수업: 실전SW프로젝트 2026-1, 산학캡스톤디자인 2025-1·2025-2·2026-1
- `schemaVersion: unit-spec-v1`, `promptVersion: spec-v4`, 명세 생성 LLM: `gpt-5.4-nano`

> **개인정보 주의**: `units.jsonl`에는 학번(`studentIds`)과 학생이 작성한 원본 소스코드가, `embedding_input.jsonl`에도 원본 소스코드가 들어 있습니다.
> 외부 서비스(공용 LLM API, 공개 저장소 등)에 올리지 말고, 작업이 끝나면 NPU 서버에서 삭제해 주세요.
> 학생 이름은 포함하지 않았습니다.

---

## 2. `embedding_input.jsonl` (임베딩 입력)

한 줄에 JSON 하나입니다 (UTF-8, JSON Lines).

```json
{"unitId": "cb_1000195614:apps/server-nest/src/app/agent/agent.service.ts::AgentService.depositAgent:65",
 "embeddingText": "기능: 에이전트 보증금 예치 수량 및 금액 갱신\n목적: ...\n분류: data-access (...)\n처리 흐름: ... → ...\n기술: Prisma\n구현 역량: ...\n코드:\nasync depositAgent(...) {\n  ...\n}",
 "specText": "기능: 에이전트 보증금 예치 수량 및 금액 갱신\n목적: ...\n...\n구현 역량: ..."}
```

| 필드 | 설명 |
|---|---|
| `unitId` | 기능 단위의 고유 ID. 결과를 돌려줄 때 이 값을 그대로 키로 사용 |
| `embeddingText` | **기본 임베딩 입력.** 명세 요약 + 원본 코드. 중간값 약 1,700자, 90%가 약 4,800자 이하, 최대 약 16,600자 |
| `specText` | 코드를 뺀 명세 요약만 (약 400~600자). 비교 실험용 |

### `unitId` 형식

```
<codebaseId>:<파일 경로>::<정규화된 이름>:<시작 줄>
cb_1199137953:backend/db/database.py::search_fashion_posts:439
```

- 문자열 그대로 비교만 하면 되고, 파싱할 필요는 없습니다.
- 경로에 `:`나 공백이 들어갈 수 있으니 구분자로 쪼개지 마세요.

### `embeddingText` 구성

명세 JSON 중 "무슨 기능을 어떻게 구현했는가"에 해당하는 필드(`specText`) 뒤에 **원본 코드**를 붙인 텍스트입니다.

```
기능: {title}
목적: {purpose}
분류: {featureCategory} ({분류 설명})
처리 흐름: {coreLogic[0]} → {coreLogic[1]} → ...
기술: {techStack, 쉼표 구분}
구현 역량: {skillSignals, 쉼표 구분}
코드:
{원본 코드 그대로}
```

- 원본 코드는 16,000자까지 넣고, 넘으면 잘라낸 뒤 끝에 `... (이하 생략)`을 붙입니다 (666개 중 6개).
- 파일 경로와 학번은 넣지 않았습니다.
- 코드가 들어가면 같은 언어·프레임워크끼리 가까워지는 경향이 생길 수 있습니다.
  클러스터가 기능보다 언어별로 갈리는지 보려면 `specText`로도 임베딩해서 비교해 주세요.
- `embeddingText`는 KUCODE 쪽에서 언제든 다시 만들 수 있으니, 구성을 바꾸고 싶으면 요청해 주세요.

---

## 3. 임베딩 방법 (권장)

- 모델: `Qwen/Qwen3-Embedding-0.6B` (출력 1024차원)
- **문서(=embeddingText)는 instruction 없이 그대로** 임베딩합니다.
- 나중에 검색 질의(예: "실시간 채팅을 구현한 학생")를 임베딩할 때만 Qwen3 권장 형식을 씁니다.
  ```
  Instruct: 주어진 설명과 비슷한 소스코드 기능 명세를 찾아라\nQuery: 실시간 채팅을 구현한 학생
  ```
- 풀링은 모델 기본값(마지막 토큰, left padding)을 따르고, 결과 벡터는 **L2 정규화**해서 코사인 유사도로 다룹니다.
- 코드가 들어가 입력이 깁니다(최대 약 16,600자). `max_length`는 **8192 토큰**을 권장합니다 (모델 한도 32K).
  메모리가 부족하면 길이순으로 정렬해 배치를 나누세요. 90%는 약 4,800자 이하로 짧습니다.
- 차원을 줄여야 하면 MRL(앞쪽 차원 자르기)을 쓸 수 있지만, 666건 규모에서는 1024차원 그대로를 권장합니다.

---

## 4. 클러스터링·라벨링 시 참고

### 데이터 특성

- **분류 분포**(`featureCategory`)가 고르지 않습니다.
  - 많은 분류: domain-logic 90, llm-integration 80, data-access 78, api-endpoint 77, search-recommendation 62 …
  - 적은 분류: device-hardware 1 등
- 언어 분포: Python 285, TypeScript/TSX 185, Java 57, JavaScript 47, Dart 39, Kotlin 25, C# 24, Swift 4
- 한 기능을 학생 여러 명이 함께 작성한 경우가 81건 있고, 학생이 아닌 작성자(AI 봇, 계정 미확인 등)만 있는 기능도 82건 있습니다.
  학생이 없는 기능도 **클러스터 구조를 위해 그대로 포함**해서 클러스터링해 주세요. 학생 매핑은 KUCODE 쪽에서 합니다.

### 클러스터링 방법 제안 (참고용, NPU 담당자 판단에 맡김)

- **방법 A:** UMAP(cosine, 10~15차원)으로 차원을 줄인 뒤 HDBSCAN(`min_cluster_size` 5~8)을 적용합니다. 노이즈는 `-1`로 둡니다.
- **방법 B:** KMeans(k=20~40)를 쓰고, 실루엣 점수로 k를 고릅니다.
- `featureCategory`(21개 고정 분류)는 **정답 라벨이 아닙니다.** LLM이 붙인 보조 정보이고, 같은 코드를 반복 생성했을 때 일치율은 약 85%입니다.
  - 클러스터 품질을 볼 때 비교 기준으로만 쓰세요.
  - 강제로 21개 분류에 맞출 필요는 없습니다. 같은 분류 안에서 더 세분된 클러스터가 나오는 것이 오히려 기대하는 결과입니다.
  - 예: llm-integration 안에서 "RAG 검색" / "멀티에이전트 오케스트레이션" / "프롬프트 기반 구조화 추출"로 나뉘는 것.

### 라벨링에 쓸 수 있는 필드 (`units.jsonl`)

- `title`, `purpose`: 대표 기능 설명
- `skillSignals`: 일반화된 구현 기법 표현 (예: "재시도와 지수 백오프"). 클러스터 공통 역량 라벨에 유용
- `techStack`: 정규화된 기술명 (예: React, FastAPI, OpenAI API)
- `featureCategory`, `secondaryCategories`

권장 라벨링 절차

1. 클러스터 중심에 가까운 대표 기능 5~10개를 고릅니다.
2. 대표 기능들의 `title`, `skillSignals`, `techStack`과 클러스터 전체의 분류 분포를 함께 LLM에 넣습니다.
3. "클러스터 이름(짧은 명사구)"과 "설명 1~2문장"을 생성합니다.

---

## 5. 돌려받을 결과 형식 (요청)

KUCODE 쪽에서 학생별로 다시 모으려면 아래 세 가지가 필요합니다.
파일명과 형식은 협의해서 바꿔도 되지만, **`unitId` 키와 클러스터 ID만은 꼭 유지**해 주세요.

### 5-1. `embeddings.npy` + `embedding_ids.json`

- `embeddings.npy`: `float32` 배열이며 모양은 `[N, 1024]`입니다. L2 정규화된 벡터입니다.
- `embedding_ids.json`: 위 배열의 각 행에 해당하는 `unitId` 목록입니다. 행 순서가 배열과 같아야 합니다.

### 5-2. `unit_clusters.jsonl` (기능 → 클러스터)

```json
{"unitId": "cb_1199137953:backend/db/database.py::search_fashion_posts:439", "clusterId": 12, "probability": 0.93, "distanceToCentroid": 0.18}
```

| 필드 | 설명 |
|---|---|
| `unitId` | 입력과 동일 |
| `clusterId` | 정수. 노이즈(미분류)는 `-1` |
| `probability` | 소속 확신도 (HDBSCAN 등에서 제공 시; 없으면 `null`) |
| `distanceToCentroid` | 클러스터 중심과의 코사인 거리 (대표 기능 선정용) |

### 5-3. `clusters.json` (클러스터 → 라벨)

```json
[
  {
    "clusterId": 12,
    "label": "하이브리드 검색과 순위 융합",
    "description": "벡터 유사도와 키워드 검색 결과를 결합해 순위를 매기는 검색 기능 구현",
    "size": 14,
    "topCategories": [["search-recommendation", 11], ["data-access", 3]],
    "topTechStack": [["PostgreSQL", 6], ["Elasticsearch", 3]],
    "topSkillSignals": ["하이브리드 검색 점수 융합", "후보군 재랭킹"],
    "representativeUnitIds": ["cb_1199137953:backend/db/database.py::search_fashion_posts:439"]
  }
]
```

### 5-4. `run_meta.json` (재현용)

임베딩 모델 정확한 리비전, 입력 `manifest.json`의 `createdAt`·`promptVersion`, 클러스터링 알고리즘과 파라미터, 라벨링에 쓴 모델을 기록해 주세요.
명세가 다시 생성되면 `unitId`가 같아도 `embeddingText`가 바뀌므로, 어느 입력으로 만든 결과인지 알아야 합니다.

---

## 6. KUCODE 쪽에서 결과를 쓰는 방식 (참고)

- **학생별 점수:** `students.json`에 학생마다 `{unitId, lineShare, lines}` 목록이 있습니다. 이를 이용해 학생의 클러스터 점수를 "그 클러스터 기능들에서 학생이 작성한 줄 수(또는 비율)의 합"으로 계산합니다.
- **e-profile 표시:** 학생의 주요 클러스터 라벨을 보여주고, 근거로 해당 기능의 `title`·`purpose`·원본 코드를 함께 표시합니다.

따라서 NPU 쪽은 학생 단위 집계를 하지 않아도 됩니다.

---

## 7. 문의 / 갱신

- **파이프라인 담당:** rohth (`~/dev/rohth/sourceCodeProfiling`, 구조는 `README.md` 참고)
- **재생성 시점:** 학기마다, 또는 대상 수업이 바뀔 때 재생성합니다. 재생성되면 `manifest.json`의 `createdAt`이 바뀝니다.
- **`embeddingText` 구성 변경:** 구성을 바꾸고 싶으면 알려주세요. LLM 호출 없이 다시 내보낼 수 있습니다.

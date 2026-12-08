# sourceCodeProfiling

학생 프로젝트 저장소의 **소스코드**를 분석해 기능 단위 명세(JSON)를 만들고, NPU 서버의 임베딩·클러스터링에 넘기는 파이프라인입니다.
최종 목표는 KUCODE e-profile에서 학생별로 "어떤 기능을 어떤 기술로 구현했는지"를 보여주는 것입니다.

- 담당: rohth (원본: `kucode 서버:~/dev/rohth/sourceCodeProfiling`)
- 위치: KUCODE 저장소의 `sourceCodeProfiling/` (예: `~/dev/kimmc/KUCODE_kimmc_repo/sourceCodeProfiling`)
- KUCODE 설정(`.env`, `.envs/.local/django.env`)은 기본으로 이 폴더의 상위 폴더(저장소 루트)에서 읽습니다. 다른 곳을 쓰려면 `KUCODE_DIR`을 지정합니다.
- NPU 담당자용 데이터 형식 설명: [`docs/NPU_HANDOFF.md`](docs/NPU_HANDOFF.md)

---

## 1. 전체 흐름

```
KUCODE DB ──step1──▶ targets.json (수업·학생·저장소)
GitHub   ──step2──▶ repos/ (전체 히스토리 clone) + codebases.json (fork·복사본 묶음)
         ──step3──▶ units/ (tree-sitter로 함수/메서드 추출 + git blame 작성자)
LLM      ──step4──▶ selections/ (코드베이스별 핵심 기능 선정)
LLM      ──step5──▶ specs/ (기능 명세 JSON, 자동 검증)
         ──step6──▶ export/ (NPU 전송용 묶음)
```

| 단계 | 스크립트 | 입력 → 출력 | 외부 접근 |
|---|---|---|---|
| 1 | `step1_export_targets.py` | KUCODE DB → `data/targets.json` | DB 읽기 전용 |
| 2 | `step2_clone.py` | targets → `data/repos/<repo_id>/`, `data/codebases.json` | GitHub |
| 3 | `step3_extract_units.py` | repos → `data/units/<codebase_id>.json` | DB 읽기, GitHub API(작성자 판별 보조) |
| 4 | `step4_select_units.py` | units → `data/selections/<codebase_id>.json` | OpenAI |
| 5 | `step5_generate_specs.py` | selections → `data/specs/<codebase_id>/<hash>.json` | OpenAI |
| 6 | `step6_export.py` | specs → `data/export/*` | 없음 |

보조 모듈

- `config.py`: 경로, 대상 수업, 비밀값 로딩, 모델 설정
- `extract.py`: 언어별 tree-sitter 단위 추출 규칙
- `llm.py`: OpenAI Structured Outputs 호출, 재시도, 사용량 기록(`data/llm_usage.jsonl`)
- `spec_schema.py`: 명세 스키마, 분류 체계, 자동 검증, `embeddingText` 생성

---

## 2. 환경 준비

서버 기본 Python은 3.8이라 `uv`로 Python 3.12 가상환경을 따로 씁니다.

```bash
cd ~/dev/kimmc/KUCODE_kimmc_repo/sourceCodeProfiling
~/.local/bin/uv venv --python 3.12 .venv
~/.local/bin/uv pip install --python .venv/bin/python -r requirements.txt
```

### 비밀값과 접속 정보

비밀값은 이 폴더에 복사하지 않고 실행할 때 읽습니다. 우선순위는 **환경변수 > `.secrets.env` > KUCODE `.env`** 입니다.

| 항목 | 출처 | 비고 |
|---|---|---|
| DB 계정 | `<KUCODE_DIR>/.envs/.local/django.env`의 `DB_*` | |
| DB 호스트 | `SCP_DB_HOST` (기본 `172.22.0.2`) | KUCODE DB 컨테이너는 포트를 공개하지 않아 docker 브리지 IP로 직접 접속. **컨테이너를 다시 띄우면 IP가 바뀔 수 있음** |
| GitHub 토큰 | `SCP_GITHUB_TOKEN` 또는 `~/github-restapi-server/GITHUB_TOKEN`의 각 줄 | 후보 중 실제로 인증되는 토큰을 자동 선택. KUCODE `.env`의 토큰은 만료됨(2026-11 기준) |
| OpenAI 키 | `.secrets.env`의 `SCP_OPENAI_API_KEY` | KUCODE `.env`의 키는 무효(2026-11 기준). 이 폴더에 `.secrets.env`가 없으면 `SCP_SECRETS_FILE`(기본 `~/dev/rohth/sourceCodeProfiling/.secrets.env`)을 읽음. git·docker 빌드 제외, 권한 600 |
| LLM 모델 | `SCP_LLM_MODEL` (기본 `gpt-5.4-nano`) | |
| OpenAI 호환 엔드포인트 | `SCP_LLM_BASE_URL` | 다른 LLM 서버를 쓸 때만 |

> 127.0.0.1:5432는 KUCODE DB가 아니라 호스트에 따로 설치된 Postgres 12입니다.

---

## 3. 실행

```bash
.venv/bin/python step1_export_targets.py
GIT_TERMINAL_PROMPT=0 .venv/bin/python step2_clone.py      # 처음 약 5분, 이후엔 fetch만
.venv/bin/python step3_extract_units.py                    # 수 초
.venv/bin/python step4_select_units.py                     # 약 1분
.venv/bin/python step5_generate_specs.py --workers 12      # 700개 기준 약 4분
.venv/bin/python step6_export.py
```

한 번에 돌리려면 `nohup ./run_all.sh 12 > /dev/null 2>&1 &` (로그: `data/logs/`). 전체 수업 기준 첫 clone은 수 시간 걸립니다(1GB 넘는 저장소 다수).

- step4는 후보 함수 목록(코드 해시)이 그대로면, step5는 코드 해시와 프롬프트 버전이 같으면 이전 결과를 재사용합니다. 무조건 다시 만들려면 `--force`를 붙입니다.
- step6은 현재 선정 결과에 들어 있는 최신 명세만 내보냅니다(이전 실행에서 남은 명세는 제외).
- 일부만 돌리려면 `--only <codebase_id> ...`를 씁니다.

자주 쓰는 옵션

| 명령 | 용도 |
|---|---|
| `step4_select_units.py --dry-run` | LLM 호출 없이 후보 수, 선정 상한, 프롬프트 크기 확인 |
| `step5_generate_specs.py --limit 20` | 일부만 생성 |
| `step5_generate_specs.py --consistency 3 --sample 12` | 같은 단위를 3번씩 생성해 일관성 측정 → `data/consistency_report.json` |
| `step5_generate_specs.py --reverify` | 검증 규칙만 바꿨을 때, LLM 호출 없이 저장된 명세를 다시 검증 |
| `step6_export.py --with-names` | `students.json`에 학생 이름 포함 (외부 전송용에는 쓰지 말 것) |
| `step6_export.py --include-noncore` | LLM이 "핵심 아님"으로 표시한 단위도 포함 |

### 대상 수업 바꾸기

기본값은 DB의 **모든 수업**입니다. 일부만 돌리려면 `SCP_TARGET_COURSES="실전SW프로젝트:2026:1,산학캡스톤디자인:2025:2"`처럼 `수업명:연도:학기`를 쉼표로 이어 지정합니다. 수업명은 공백을 무시하고 비교하며, 분반은 모두 포함됩니다.
DB의 수업명은 "산학캡스톤**디자인**"(COSE480)이고, "실전SW프로젝트"는 COSE457입니다.

### 프롬프트 바꾸기

| 바꿀 것 | 위치 |
|---|---|
| 명세 작성 규칙 | `step5_generate_specs.py`의 `SYSTEM` |
| 필드 설명 (LLM에 JSON 스키마로 함께 전달됨) | `spec_schema.py`의 `LLMUnitSpec` |
| 분류 체계와 설명 | `spec_schema.py`의 `FEATURE_CATEGORIES`, `SIDE_EFFECTS` |
| 핵심 기능 선정 기준 | `step4_select_units.py`의 `SYSTEM` |

프롬프트를 바꾸면 `spec_schema.py`의 `PROMPT_VERSION`을 올려 주세요. 각 명세의 `meta.promptVersion`에 기록됩니다.
`embeddingText` 구성(`spec_schema.embedding_text`)만 바꿨다면 step6만 다시 돌리면 됩니다.

---

## 4. 설계 결정

### fork·복사본을 하나의 코드베이스로 묶음 (step2)

수업 저장소는 학생마다 하나씩 등록되어 있지만, 실제로는 같은 팀 코드를 fork하거나 복사한 경우가 많습니다.
다음 조건 중 하나라도 맞으면 같은 코드베이스로 묶고, 커밋이 가장 많은 저장소를 대표로 분석합니다.

- 한쪽 HEAD가 다른 쪽 커밋 이력에 포함됨
- 커밋 집합의 Jaccard 유사도가 0.5 이상
- 파일 내용(blob) 집합의 Jaccard 유사도가 0.8 이상 (히스토리 없이 코드만 복사해 올린 경우)

96개 저장소가 52개 코드베이스로 묶였습니다. 여러 코드베이스에 똑같이 들어 있는 함수는 `duplicateOf`로 표시해 분석에서 제외합니다.

### 학생 구분은 저장소 소유자가 아니라 줄 단위 작성자로 (step3)

팀 저장소에서는 소유자와 실제 작성자가 다르므로, `git blame -w -M`으로 HEAD 기준 줄마다 작성자를 구합니다.
커밋 작성자를 GitHub ID로 바꾸는 순서는 다음과 같습니다.

1. DB `repo_repo_commit`의 sha → `author_github_id` (`Unknown` 값은 무시)
2. GitHub noreply 이메일
3. 위 두 방법으로 알아낸 이메일 → ID 대응
4. 작성자 이름이 알려진 GitHub ID와 일치
5. GitHub API로 해당 커밋 조회 (이메일당 1회)

그다음 GitHub ID로 `account_student.github_id`를 찾아 학번을 붙입니다. 코드 줄의 약 88%가 수강생에게 연결되고, 약 3.5%는 끝내 판별되지 않았습니다.
`claude`, `lovable-dev[bot]` 같은 AI·봇 작성분은 학생이 아닌 작성자로 남습니다.

### LLM이 쓰는 범위를 의미 필드로 제한 (step5)

- **LLM이 쓰는 필드:** `title`, `purpose`, `featureCategory`, `coreLogic`, `skillSignals` 등 의미 필드만 Structured Outputs(strict)로 작성합니다.
- **프로그램이 채우는 필드:** `code`(원본 그대로), `source`, `authorship`, 해시는 프로그램이 채웁니다. 그래서 원본 코드가 LLM을 거치며 바뀌거나 출처가 틀어질 수 없습니다.
- **자동 검증:**
  - `inputs`·`keyVariables`의 이름이 같은 파일에 실제로 있는지, 서술이 한국어인지 확인합니다. 하나라도 어긋나면 실패이고, 실패하면 이유를 알려주고 1회 재생성합니다.
  - `coreLogic`·`skillSignals`에 코드 식별자가 섞였는지도 확인하지만, 이것은 경고로만 남깁니다.
- **`techStack` 정규화:** 표기는 `spec_schema.normalize_tech`에서 통일합니다(별칭 표, 표준 라이브러리·내부 모듈 제외).

### 핵심 기능 선정과 학생 커버리지 (step4)

- **선정 대상:** 8줄 이상이고 테스트·중복이 아닌 함수가 후보입니다. LLM이 코드베이스마다 최대 `min(30, 1.5·√후보수)`개를 고릅니다.
- **학생 보장:** 코드 기여가 5% 이상인 학생은, 본인이 주 작성자(50% 이상)인 함수가 최소 3개 포함되도록 보충합니다.

---

## 5. 현재 결과 (2026-11-07, `spec-v4`)

- **대상:** 실전SW프로젝트 2026-1, 산학캡스톤디자인 2025-1(2개 분반)·2025-2·2026-1. 저장소 96개.
  - 받은 저장소: 76개 (코드베이스 52개)
  - 빈 저장소: 12개
  - GitHub에서 찾을 수 없음: 7개 (삭제 또는 비공개)
- **함수/메서드 후보:** 10,367개 (테스트 796개, 중복 429개 포함)
- **명세:** 715개 생성. 검증 통과 414, 경고 300, 실패 1. 경고는 대부분 `coreLogic`·`skillSignals`의 프레임워크 이름.
- **내보낸 명세:** 666개 (비핵심 48개, 검증 실패 1개 제외), 기능이 연결된 학생 62/110명
- **일관성 (같은 12개 × 3회):** 분류 일치 83%, techStack Jaccard 0.71, sideEffects Jaccard 0.92
- **LLM 사용량 누적 (시범·일관성 측정 포함):** 입력 약 1,000만 토큰(대부분 캐시), 출력 약 150만 토큰. 정확한 값은 `data/llm_usage.jsonl` 참고.

---

## 6. 알려진 문제와 남은 과제

1. **기능이 연결되지 않은 학생 48명**
   - 30명: 현재 코드(HEAD)에 본인이 작성한 줄이 없음. fork만 함, 코드가 덮어써짐, 다른 이메일로 커밋함 등이 섞여 있음.
     DB `github_id`가 `깃허브 ID (*대소문자 구분)`라는 입력 안내 문구 그대로 저장된 학생도 있음.
   - 12명: 본인 저장소가 비어 있거나 접근할 수 없고, 다른 코드베이스에도 작성한 코드가 없음.
   - 5명: 작성한 줄은 있지만 적어서 선정되지 않음. `STUDENT_MIN_SHARE`를 낮추면 일부 해결됨.
   - 1명: `github_id` 없음.
   - 개선안: 지금 남아 있는 코드가 아니라 커밋 이력 전체(추가한 줄)로 기여를 판단하는 방식을 함께 쓰는 것.
2. **`techStack` 일관성이 떨어짐.** 프롬프트를 v4로 바꾼 뒤 Jaccard 0.86에서 0.71로 낮아졌습니다(표본 12개라 오차 가능).
   표본을 늘려 다시 재보고, 필요하면 파일 import에서 프로그램이 직접 기술 스택을 추출하는 방식으로 바꿀 것.
3. **분류 오류가 일부 남아 있음.** nano 모델 한계입니다(예: 텍스처 편집 컴포넌트 → `data-access`).
   분류 일치율이 중요해지면 `SCP_LLM_MODEL=gpt-5.4-mini`로 비교해 볼 것.
4. **blame 기준의 한계**
   - 대량으로 코드를 옮긴 커밋은 옮긴 사람에게 모든 줄이 귀속됩니다.
   - 리팩터링으로 덮어쓴 코드는 원작성자의 기여에서 빠집니다.
5. **노트북·SQL·Vue는 추출 대상이 아님.** `.ipynb`, `.sql`, `.vue`는 지원하지 않습니다(`extract.py`의 `EXT_LANG`).
6. **`data/repos`가 약 5GB.** 대용량 바이너리(이미지·모델)를 커밋한 저장소 때문입니다. 정리하려면 `git clone --filter=blob:limit=1m` 방식을 검토할 것.
7. **키 로테이션.** OpenAI 키가 대화 중 노출된 적이 있으므로 테스트가 끝나면 키를 새로 발급할 것.

# Runpod Serverless (Load balancer) 배포

`Dockerfile.runpod`는 MoneyPrinterTurbo의 FastAPI 서버(`main.py`)를 Runpod Serverless **Load balancer** 엔드포인트로 띄운다. 기존 `Dockerfile`은 Streamlit WebUI(8501)를 띄우는데, Streamlit에는 `/ping`이 없어 Runpod 상태 확인을 통과하지 못한다. 그래서 Runpod 배포에는 이 파일을 쓴다.

## Runpod 규약

Runpod 문서([Load balancing endpoints](https://docs.runpod.io/serverless/load-balancing/overview)) 기준:

| 환경변수 | 기본값 | 의미 |
| --- | --- | --- |
| `PORT` | `80` | 앱 서버 포트 |
| `PORT_HEALTH` | `80` | 상태 확인 포트. `PORT`를 바꿔도 따라 바뀌지 않는다 |
| `HEALTH_CHECK_PATH` | `/ping` | 로드 밸런서가 확인하는 경로 |

- `/ping` 응답이 `200`이면 정상, `204`이면 초기화 중이고, 그 밖의 응답은 비정상으로 보고 라우팅에서 뺀다.
- 요청 하나의 처리 제한은 5.5분, 요청·응답 본문 제한은 30MB다.
- 요청 형식: `https://<ENDPOINT_ID>.api.runpod.ai/<경로>`, 헤더 `Authorization: Bearer <RUNPOD_API_KEY>`.

이 이미지는 이 규약에 맞춰 다음처럼 동작한다.

- 기본으로 `0.0.0.0:80`에서 FastAPI를 띄운다. 엔드포인트 환경변수에 `PORT`를 넣으면 그 포트를 쓴다.
- `GET /ping`은 FastAPI 앱이 `200 "pong"`으로 답한다.
- `PORT_HEALTH`가 `PORT`와 다르면 `PORT_HEALTH`에서 작은 사이드카(`deploy/runpod/health_proxy.py`)가 상태 확인에 답한다. API가 아직 뜨지 않았으면 `204`, API `/ping`이 200이면 `200`, 그 밖에는 `503`을 준다. 포트를 따로 둘 이유가 없으면 둘 다 기본값 `80`으로 두면 된다.

## Runpod 콘솔 설정

1. **Serverless → New Endpoint → GitHub Repo**에서 `ThrowLab/MoneyPrinterTurbo`와 배포할 브랜치(`main`)를 고른다. 이후 코드 업데이트는 push만으로 반영되지 않고 GitHub Release를 만들어야 한다([업데이트 배포하기](#업데이트-배포하기) 참고).
2. 빌드 설정
   - **Dockerfile Path**: `/Dockerfile.runpod`
   - **Build Context**: `/` (저장소 루트, 기본값)
3. 엔드포인트 설정
   - **Endpoint Type**: `Load Balancer`
   - **Expose HTTP Ports**: `80` (`PORT`를 바꿨다면 그 값, `PORT_HEALTH`가 다르면 그 포트도)
   - **Health check endpoint**: `/ping` (비워 두어도 `/ping`)
   - GPU가 필요 없다. CPU 워커로 충분하다(FFmpeg와 원격 API로 동작). 로컬 Whisper 자막(`subtitle_provider = "whisper"`)을 쓸 때만 리소스를 넉넉히 잡는다.
4. **Environment Variables**에 아래 변수를 넣는다. 키 값은 직접 적지 말고 Runpod **Secrets**에 만든 뒤 `{{ RUNPOD_SECRET_<이름> }}` 형식으로 참조한다.
   - 이 참조 문법은 [Secrets 문서](https://docs.runpod.io/pods/templates/secrets)에 Pod 템플릿 기준으로 나와 있다. Serverless 엔드포인트에서도 같은 문법을 쓰는 것으로 보지만, [Serverless 환경변수 문서](https://docs.runpod.io/serverless/development/environment-variables)에는 "Secrets는 콘솔에서 런타임 변수로만 설정한다"는 설명만 있고 문법은 명시돼 있지 않다(추측). 처음 배포한 뒤 워커 로그의 `[runpod-config] ... keys from MPT_CONFIG__*:` 줄과 실제 API 호출로 키가 들어갔는지 확인한다.

배포 후 확인:

```bash
curl -H "Authorization: Bearer $RUNPOD_API_KEY" \
  https://<ENDPOINT_ID>.api.runpod.ai/ping
# "pong"
```

API 문서는 `https://<ENDPOINT_ID>.api.runpod.ai/docs`에 있다.

## 환경변수 → `config.toml`

컨테이너가 시작될 때 `deploy/runpod/start.sh`가 `deploy/runpod/render_config.py`를 실행해 `/MoneyPrinterTurbo/config.toml`을 새로 만든다. 이미지와 저장소에는 `config.toml`이 들어가지 않는다(`.dockerignore`). 생성된 파일 권한은 `600`이고, 로그에는 **어떤 키가 설정됐는지(이름)만** 남고 값은 남지 않는다.

설정은 세 단계로 합쳐지고 뒤 단계가 이긴다.

1. `config.example.toml`의 기본값
2. `MPT_CONFIG_TOML`(TOML 문서 전체) 또는 `MPT_CONFIG_TOML_B64`(같은 문서를 base64로 인코딩한 것). 둘 중 하나만 쓴다. 테이블은 키 단위로 합친다.
3. 키 하나당 변수 하나
   - 최상위 키: `MPT_CONFIG__<KEY>` → 예: `MPT_CONFIG__LOG_LEVEL` → `log_level`
   - 테이블 안 키: `MPT_CONFIG__<SECTION>__<KEY>` → 예: `MPT_CONFIG__APP__OPENAI_API_KEY` → `[app] openai_api_key`
   - 구분자는 밑줄 **두 개**(`__`)이고, 섹션·키 이름은 소문자로 바뀐다. `MPT_CONFIG__FISH_AUDIO__API_KEY` → `[fish_audio] api_key`.

마지막에 `listen_host = "0.0.0.0"`, `listen_port = $PORT`(기본 80)로 덮어쓴다.

값의 타입은 `config.example.toml`에 있는 같은 키의 타입을 따른다.

| 예시 파일의 타입 | 환경변수 값 |
| --- | --- |
| 문자열 | 그대로 |
| 불리언 | `true`/`false` (`1`/`0`, `yes`/`no`, `on`/`off`도 됨) |
| 정수·실수 | 숫자 |
| 배열 | 쉼표로 구분(`key1,key2`) 또는 JSON 배열(`["key1","key2"]`) |
| 예시에 없는 키 | 문자열 |

형식이 틀리면 컨테이너가 시작되지 않고, 로그에 변수 이름만 찍힌다.

### 자주 쓰는 변수

| 환경변수 | config 키 | 비고 |
| --- | --- | --- |
| `MPT_CONFIG__APP__API_KEY` | `[app] api_key` | **권장.** 설정하면 `/api/v1/*`, `/tasks/*` 요청에 `x-api-key` 헤더가 필요하다. Runpod의 `Authorization` 헤더와 별개다 |
| `MPT_CONFIG__APP__LLM_PROVIDER` | `[app] llm_provider` | 예: `openai`, `deepseek`, `gemini`, `anthropic` |
| `MPT_CONFIG__APP__<PROVIDER>_API_KEY` | `[app] <provider>_api_key` | 예: `MPT_CONFIG__APP__OPENAI_API_KEY` |
| `MPT_CONFIG__APP__<PROVIDER>_MODEL_NAME` | `[app] <provider>_model_name` | 비우면 기본 모델 |
| `MPT_CONFIG__APP__<PROVIDER>_BASE_URL` | `[app] <provider>_base_url` | 비우면 기본 주소 |
| `MPT_CONFIG__APP__VIDEO_SOURCE` | `[app] video_source` | `pexels`, `pixabay` 등 |
| `MPT_CONFIG__APP__PEXELS_API_KEYS` | `[app] pexels_api_keys` | 배열 |
| `MPT_CONFIG__APP__PIXABAY_API_KEYS` | `[app] pixabay_api_keys` | 배열 |
| `MPT_CONFIG__APP__SUBTITLE_PROVIDER` | `[app] subtitle_provider` | `edge`(기본) 또는 `whisper` |
| `MPT_CONFIG__AZURE__SPEECH_KEY`, `MPT_CONFIG__AZURE__SPEECH_REGION` | `[azure]` | Azure TTS |
| `MPT_CONFIG__SILICONFLOW__API_KEY` | `[siliconflow] api_key` | SiliconFlow TTS |
| `MPT_CONFIG__ELEVENLABS__API_KEY` | `[elevenlabs] api_key` | ElevenLabs TTS |
| `MPT_CONFIG__FISH_AUDIO__API_KEY` | `[fish_audio] api_key` | Fish Audio TTS |
| `MPT_CONFIG__MINIMAX_TTS__API_KEY` | `[minimax_tts] api_key` | MiniMax TTS |
| `MPT_CONFIG__APP__ENABLE_REDIS` | `[app] enable_redis` | 아래 "여러 워커" 참고 |
| `MPT_CONFIG__APP__REDIS_HOST` / `__REDIS_PORT` / `__REDIS_PASSWORD` | `[app] redis_*` | `REDIS_HOST`, `MPT_APP_REDIS_HOST`도 기존처럼 동작 |

설정할 수 있는 키 전체는 [`config.example.toml`](../config.example.toml)에 주석과 함께 있다.

### 그 밖의 환경변수

| 환경변수 | 기본값 | 의미 |
| --- | --- | --- |
| `PORT` | `80` | API 포트 |
| `PORT_HEALTH` | `80` | 상태 확인 포트. `PORT`와 다르면 사이드카가 답한다 |
| `HEALTH_CHECK_PATH` | `/ping` | 사이드카가 답할 경로(`PORT_HEALTH`가 다를 때만) |
| `MPT_STORAGE_DIR` | 없음 | 설정하면 `storage/`를 이 경로로 연결한다. 예: 네트워크 볼륨을 붙이고 `/runpod-volume/mpt-storage` |
| `CORS_ALLOWED_ORIGINS` | 없음 | 브라우저에서 직접 호출할 때 허용할 Origin(기존 동작과 같음) |

## 모델·LLM 바꾸기 (다시 빌드하지 않음)

모델, LLM 공급자, API 키는 모두 컨테이너가 **시작될 때** 환경변수로 만드는 `config.toml`에 들어간다. 그래서 바꿀 때 이미지를 다시 빌드할 필요가 없다. 엔드포인트 환경변수만 고치고 워커를 새로 띄우면 된다.

1. 새 키가 필요하면 먼저 Runpod **Secrets**에 만든다(예: `deepseek_api_key`). 키 값을 환경변수 칸에 직접 적지 않는다.
2. 엔드포인트의 점 세 개 메뉴 → **Edit Endpoint** → **Environment Variables**에서 값을 고친다. 예: OpenAI에서 DeepSeek으로 바꿀 때

   | 환경변수 | 값 |
   | --- | --- |
   | `MPT_CONFIG__APP__LLM_PROVIDER` | `deepseek` |
   | `MPT_CONFIG__APP__DEEPSEEK_API_KEY` | `{{ RUNPOD_SECRET_deepseek_api_key }}` |
   | `MPT_CONFIG__APP__DEEPSEEK_MODEL_NAME` | 쓸 모델 이름(비우면 앱 기본 모델) |
   | `MPT_CONFIG__APP__DEEPSEEK_BASE_URL` | 필요할 때만(비우면 기본 주소) |

   같은 공급자 안에서 모델만 바꿀 때는 `MPT_CONFIG__APP__<PROVIDER>_MODEL_NAME` 하나만 고치면 된다. 공급자 이름과 키 이름은 [`config.example.toml`](../config.example.toml)의 `llm_provider` 주석과 `<provider>_api_key` / `<provider>_model_name` 항목을 따른다. 영상 소스(`MPT_CONFIG__APP__VIDEO_SOURCE`)나 TTS 키(`MPT_CONFIG__<SECTION>__API_KEY`)도 같은 방법으로 바꾼다.
3. **Save Endpoint**로 저장한다([엔드포인트 편집 문서](https://docs.runpod.io/serverless/endpoints/overview#edit-an-endpoint)).
4. 워커를 새로 띄운다. `config.toml`은 시작할 때 한 번만 만들어지므로 **이미 떠 있는 워커는 이전 설정으로 계속 동작한다.** 저장 뒤 새로 시작되는 워커만 새 값을 읽는다.
   - Runpod 문서는 저장 후 기존 워커가 언제 교체되는지 설명하지 않는다. "GPU 종류나 워커 수 변경은 활성 워커를 재시작해야 할 수 있다"는 말만 있다. Runpod가 저장 뒤 워커를 자동으로 교체할 수도 있지만 확인하지 못했다(추측).
   - 확실하게 바꾸려면 진행 중인 영상 작업이 없을 때 워커를 내렸다 올린다. 엔드포인트의 **Workers** 탭에서 실행 중인 워커를 종료하거나, **Max Workers**(와 Active Workers)를 `0`으로 저장해 워커가 모두 내려간 것을 확인한 뒤 원래 값(예: `1`)으로 되돌린다. 워커 수를 0으로 내렸다 올리는 방법은 문서에 나온 절차가 아니라 일반적인 스케일 동작에 기댄 방법이다(추측).
   - 워커를 내리면 그 워커에서 만들던 영상과 메모리에 있던 작업 상태가 사라진다. `MPT_STORAGE_DIR`로 네트워크 볼륨을 쓰지 않으면 결과 파일도 사라진다.
5. 새 워커 로그에서 `[runpod-config] wrote ... keys from MPT_CONFIG__*: app.deepseek_api_key, app.llm_provider, ...`처럼 **키 이름**이 바뀌었는지 확인한다(값은 로그에 나오지 않는다). 그다음 `POST /api/v1/scripts` 같은 가벼운 호출로 새 모델이 응답하는지 본다.

## 업데이트 배포하기

### GitHub 연동으로 다시 빌드하기

[GitHub 연동 문서](https://docs.runpod.io/serverless/workers/github-integration)에 따르면 **브랜치에 push하는 것만으로는 다시 빌드·배포되지 않는다.** 문서 원문: "When you make changes to your GitHub repository, they won't automatically be pushed to your endpoint. To trigger an update for the workers on your endpoint, create a new release for the GitHub repository."

절차:

1. 변경을 `main`(엔드포인트를 만들 때 고른 브랜치)에 병합한다.
2. `ThrowLab/MoneyPrinterTurbo`에서 **GitHub Release**를 만든다. 예:

   ```bash
   gh release create v1.3.11-runpod.1 --repo ThrowLab/MoneyPrinterTurbo --target main \
     --title "Runpod 배포 v1.3.11-runpod.1" --notes "Runpod 엔드포인트 업데이트"
   ```

   태그 이름은 자유다. 위 이름은 예시일 뿐이다. 문서는 Release가 업데이트를 일으킨다고만 하고, 어느 커밋을 빌드하는지(Release 태그인지, 고른 브랜치의 최신 커밋인지)는 명시하지 않는다. 혼란을 피하려면 `--target`을 배포 브랜치로 두고, 병합 직후 Release를 만든다(추측).
3. 엔드포인트의 **Builds** 탭에서 빌드 진행을 확인한다. 빌드가 끝나면 워커가 새 이미지로 바뀐다.
4. 문제가 생기면 **Builds** 탭의 롤백으로 이전 빌드로 되돌릴 수 있다. 문서상 콘솔에서 직접 "다시 빌드" 버튼은 찾지 못했고, 새 빌드는 Release로만 시작된다.

문서에 나온 빌드 제한: `docker build` 단계 30분, 전체 빌드 160분, 이미지 80GB, 빌드 중 GPU 사용 불가, 비공개 베이스 이미지 불가. 이 이미지는 로컬에서 약 1~2분, 크기 약 3GB였다.

스테이징이 필요하면 문서대로 **Clone Endpoint**로 엔드포인트를 복제하고 다른 브랜치를 고른다.

### 직접 빌드한 이미지로 배포하기 (대안)

Release를 거치지 않고 이미지를 직접 올릴 수도 있다([Deploy 문서](https://docs.runpod.io/serverless/workers/deploy)).

```bash
docker build --platform linux/amd64 -f Dockerfile.runpod -t <레지스트리>/moneyprinterturbo-runpod:<버전> .
docker push <레지스트리>/moneyprinterturbo-runpod:<버전>
```

- 새 엔드포인트는 **Import from Docker Registry**에서 **Container Image**에 이미지 주소를 넣고 Endpoint Type을 `Load Balancer`로 고른다. 포트·상태 확인·환경변수 설정은 위와 같다.
- 이미 있는 엔드포인트라면 **Edit Endpoint**에서 이미지 태그를 새 버전으로 바꾸고 저장한다. 편집 화면에서 이미지를 바꾸는 절차는 문서에 따로 나와 있지 않다(추측).
- 태그는 `:latest` 대신 버전이나 커밋 SHA를 쓴다. 문서에 따르면 Runpod가 이미지를 캐시하므로 같은 `:latest`를 다시 push해도 워커가 이전 이미지를 계속 쓸 수 있다.
- 비공개 레지스트리라면 콘솔에서 레지스트리 인증 정보를 등록해야 한다(문서에서 절차는 확인하지 못함).

### `Dockerfile.runpod`을 고쳐야 하는 경우

앱 코드나 `requirements.txt`만 바뀌면 고칠 필요가 없다. 시스템 패키지(`apt-get install` 목록), 파이썬 버전(`FROM python:3.11-slim-trixie`), 시작 명령(`deploy/runpod/start.sh`)이나 기본 포트를 바꿀 때만 이 파일을 고치고, 위 절차대로 Release를 만들거나 이미지를 다시 올린다.

## 운영 시 주의

- **긴 작업**: `POST /api/v1/videos`는 작업 ID를 바로 돌려주고 영상은 워커 안에서 백그라운드로 만든다. Runpod는 처리 중인 HTTP 요청이 없으면 워커를 유휴로 보고 내릴 수 있다. 영상 생성이 끝나기 전에 워커가 내려가지 않도록 **Idle Timeout**을 생성 시간보다 길게 두거나 **Active Workers**를 1 이상으로 둔다.
- **여러 워커**: 작업 상태는 기본적으로 워커 메모리에 있다. 로드 밸런서는 요청마다 다른 워커로 보낼 수 있으므로 `GET /api/v1/tasks/<id>`가 다른 워커에 가면 작업을 찾지 못한다. **Max Workers를 1로** 두거나, 외부 Redis(`ENABLE_REDIS`)와 공유 네트워크 볼륨(`MPT_STORAGE_DIR`)을 함께 쓴다.
- **결과 파일**: 워커 디스크는 워커가 내려가면 사라진다. 결과를 남기려면 네트워크 볼륨을 붙이고 `MPT_STORAGE_DIR`을 설정한다. 응답 본문은 30MB로 제한되므로 큰 영상은 `/tasks/...` 다운로드가 실패할 수 있다.

## 로컬에서 확인

```bash
docker build -f Dockerfile.runpod -t moneyprinterturbo-runpod .
docker run --rm -p 8080:80 \
  -e MPT_CONFIG__APP__LLM_PROVIDER=openai \
  -e MPT_CONFIG__APP__OPENAI_API_KEY="$OPENAI_API_KEY" \
  moneyprinterturbo-runpod
curl http://127.0.0.1:8080/ping   # "pong"
```

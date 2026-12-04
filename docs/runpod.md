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

1. **Serverless → New Endpoint → GitHub Repo**에서 `ThrowLab/MoneyPrinterTurbo`와 배포할 브랜치(`main`)를 고른다.
2. 빌드 설정
   - **Dockerfile Path**: `/Dockerfile.runpod`
   - **Build Context**: `/` (저장소 루트, 기본값)
3. 엔드포인트 설정
   - **Endpoint Type**: `Load Balancer`
   - **Expose HTTP Ports**: `80` (`PORT`를 바꿨다면 그 값, `PORT_HEALTH`가 다르면 그 포트도)
   - **Health check endpoint**: `/ping` (비워 두어도 `/ping`)
   - GPU가 필요 없다. CPU 워커로 충분하다(FFmpeg와 원격 API로 동작). 로컬 Whisper 자막(`subtitle_provider = "whisper"`)을 쓸 때만 리소스를 넉넉히 잡는다.
4. **Environment Variables**에 아래 변수를 넣는다. 키 값은 직접 적지 말고 Runpod **Secrets**에 만든 뒤 `{{ RUNPOD_SECRET_<이름> }}` 형식으로 참조한다.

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

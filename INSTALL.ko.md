# 설치와 첫 사용

[中文](INSTALL.md) · [English](INSTALL.en.md) · **한국어**

[1 준비물](#need) · [2 설치](#setup) · [3 Suno 연결](#connect) · [4 첫 곡 만들기](#first-song) · [5 이미 곡이 있고 후반 작업만 해 보고 싶다면](#own-song) · [6 선택 도구](#extras) · [7 문제가 생기면](#trouble) · [8 제거](#uninstall)

스크립트가 출력하는 메시지와 보고서는 중국어입니다. Claude가 읽고 여러분의 언어로 알려 주니, 모르겠으면 “이게 무슨 뜻이야?”라고 물어보세요.

<a id="need"></a>

## 1. 준비물

| 항목 | 설명 |
|---|---|
| Windows 10 또는 11, 64비트(x64) | Windows 11에서만 테스트했습니다. macOS와 Linux는 설치 프로그램이 없고 테스트한 적도 없습니다 |
| Claude Code | 사용할 수 있는 Claude 계정이 필요합니다. 설치 방법: https://code.claude.com/docs |
| Git for Windows | https://git-scm.com/download/win . 대화를 시작할 때마다 제작 규칙을 읽어 들이는 hook이 여기에 포함된 bash로 실행됩니다 |
| Suno 계정 | 직접 가입하고 직접 결제합니다. 어떤 요금제가 필요한지는 아래 표를 보세요. 이미 있는 곡만 다듬을 때(5절)는 필요 없습니다 |
| 디스크 | 약 2 GB. 6절의 선택 도구는 별도입니다 |

Python과 ffmpeg는 미리 설치하지 않아도 됩니다. 설치 프로그램이 컴퓨터에 있는지 먼저 찾고, 없으면 내려받을지 물어봅니다.

**Suno 요금제** (2026년 12월 확인. 최신 내용은 Suno 페이지를 따르세요):

| 하려는 일 | 필요한 요금제 |
|---|---|
| 기획안, 가사, 프롬프트 쓰기 | Suno 계정이 없어도 됩니다 |
| 공식 MCP로 Suno 연결 | 무료 요금제도 가능 |
| 기본 플래그십 모델 v6.1로 생성 | Pro 이상. 무료 요금제에는 v6-mini만 있으며, 이걸 쓰려면 Claude에게 먼저 말해 주세요 |
| WAV 다운로드(믹싱과 마스터링에 필요) | Pro 이상. 이번 달 다운로드 횟수에서 차감됩니다 |
| 스템 받기 | 크레딧이 따로 듭니다. 자동 분리 한 번에 50 |
| Suno Studio에서 전체 곡 내보내기 | Premier 이상 |
| 상업적 이용 | 유료 요금제이면서, 한도 안에서 공식 다운로드한 파일이어야 합니다. 그 시점의 Suno 약관을 따르세요 |

**Max Mode는 기본으로 켜져 있고 크레딧이 두 배로 듭니다.** 한 번 생성하면 두 곡이 나오며 약 20크레딧, 끄면 약 10크레딧입니다. 원하지 않으면 Claude에게 “이 곡은 Max Mode 꺼 줘”라고 말하세요. 계속 꺼 두려면 `CLAUDE.md`의 개인 설정에 적어 달라고 하면 됩니다.

<a id="setup"></a>

## 2. 설치

1. 저장소 페이지에서 Code를 누르고 Download ZIP을 골라 **전체를 압축 해제**하거나 `git clone` 합니다. 경로에 공백과 중국어가 있는 경우도 테스트했습니다. 폴더를 너무 깊은 곳에 두지 말고, 전체 경로를 100자 이내로 해 주세요.
2. `install.cmd`를 더블클릭합니다. 내려받을 파일의 이름, 출처, 크기를 먼저 보여 주고 동의하는지 묻습니다.
3. 마지막에 나오는 결과를 확인합니다. 세 가지가 있습니다.
   - **모두 설치했습니다**: 바로 시작할 수 있습니다. 3절과 4절을 보세요.
   - **사용할 수 있습니다. 선택 항목만 빠졌습니다**: 역시 시작할 수 있습니다. 무엇이 빠졌고 어떤 기능이 안 되는지 함께 나옵니다.
   - **아직 사용할 수 없습니다**: 필수 항목이 설치되지 않았습니다. 목록에 나온 것부터 해결하고 다시 실행하세요. 끝난 부분은 건너뜁니다.

**“Windows의 PC 보호” 창이 뜨면**: 두 스크립트에 서명이 없어서 뜨는 창입니다. 먼저 이 저장소에서 받은 파일이 맞는지 확인하고, 메모장으로 `install.cmd`와 `install.ps1`을 열어 내용을 읽어 본 다음(둘 다 일반 텍스트입니다) 실행할지 직접 판단하세요.

설치 프로그램은 다섯 단계로 진행합니다.

| 단계 | 하는 일 | 내려받을 수 있는 것 |
|---|---|---|
| 1 | 64비트 Python 3.12를 찾아 `.venv`를 만듭니다 | 없을 때: Python 3.12.10 휴대용, 15 MB. Python Software Foundation이 nuget.org에 배포한 패키지이며 SHA-256을 확인합니다 |
| 2 | Python 패키지를 설치합니다. 버전과 해시가 `requirements.lock.txt`에 고정되어 있고, 맞지 않으면 멈춥니다 | pypi.org에서 필수 51 MB, 권장 0.2 MB, 선택 145 MB |
| 3 | ffmpeg와 ffprobe를 찾습니다 | 없을 때: FFmpeg 9.0.2 essentials, 115 MB, gyan.dev의 GitHub 릴리스. SHA-256을 확인합니다 |
| 4 | 환경을 검사합니다(`sp.py env`) | 없음 |
| 5 | 자체 테스트를 실행합니다(`sp.py selftest`). 1~2분, 합성한 소리를 쓰며 인터넷에 연결하지 않습니다 | 없음 |

이 폴더 안에만 파일을 씁니다. 시스템 PATH를 바꾸지 않고, 레지스트리에 쓰지 않으며, 관리자 권한도 필요 없습니다.

**여러분의 파일을 지우지 않습니다.** `.venv`, `tools\python`, `tools\ffmpeg`가 이미 있는데 쓸 수 없는 상태라면, 이름을 바꿔 남겨 두고(예: `tools\ffmpeg.old-20261223-101500`) 새로 설치합니다. `.venv`는 이름을 바꾸기 전에 먼저 묻습니다. 필요 없다고 확인되면 직접 지우세요.

옵션(이 폴더에서 PowerShell을 열고 실행):

| 명령 | 하는 일 |
|---|---|
| `.\install.cmd -NoDownload` | 검사만 합니다. 내려받기, 만들기, 삭제, 이름 바꾸기를 하지 않고 무엇이 있고 무엇이 빠졌는지 보여 줍니다. 종료 코드 0은 모두 있음, 1은 빠진 것이 있음(선택 항목 포함) |
| `.\install.cmd -Yes` | 하나씩 묻지 않고 모두 동의합니다 |
| `.\install.cmd -SkipSelftest` | 자체 테스트를 건너뜁니다 |
| `.\install.cmd -Lang ko` | 설치 프로그램의 언어를 정합니다: `zh`, `en`, `ko`. 쓰지 않으면 Windows 언어를 따르고, 중국어와 한국어가 아니면 영어로 나옵니다 |
| `.\install.cmd -Python D:\py\python.exe` | 사용할 Python 3.12를 지정합니다 |

폴더를 다른 곳으로 옮겼다면 `install.cmd`를 다시 실행하고 `.venv`를 다시 만드는 데 동의하세요.

<a id="connect"></a>

## 3. Suno 연결

네 가지 방법 중 하나만 고르면 됩니다.

| 방법 | 준비 | 할 수 있는 일 |
|---|---|---|
| **공식 Suno MCP** (먼저 이 방법을 권합니다) | 아래 설명 참고 | 생성, 라이브러리 검색, 듣기 검사, 스템 받기 |
| **직접 붙여넣기** | 설치할 것 없음 | Claude가 카드를 써 주면 suno.com에 직접 붙여넣고, 만들기 버튼을 누르고, 내려받습니다 |
| **ego lite** (제3자 브라우저, 무료) | https://lite.ego.app 에서 설치하고 suno.com에 직접 로그인 | 양식을 채우고, 항목마다 확인하고, 만들기를 한 번 누르고, Studio에서 전체 곡을 내보냅니다 |
| **Claude in Chrome** (Claude 공식 브라우저 확장) | Chrome에 확장 프로그램 설치 | ego lite를 쓸 수 없을 때의 대안 |

공식 MCP를 연결하려면 이 폴더에서 PowerShell을 열고 다음을 실행합니다.

```powershell
claude mcp add --transport http suno https://api.suno.com/mcp
```

그다음 Claude Code를 열고 `/mcp`를 입력한 뒤 `suno`를 고르고, 열리는 웹페이지에서 직접 로그인하고 권한을 허용하세요.

**브라우저를 맡기기 전에 알아 둘 두 가지:**

- 프로그램이 웹사이트를 대신 조작하는 것이 Suno 약관에 맞는지는 분명하지 않습니다. 신경 쓰인다면 공식 MCP를 쓰거나 직접 붙여넣으세요.
- ego lite로 양식을 채우고, 확인하고, 비우는 기능은 실제 suno.com에서 테스트했습니다. 만들기 자동 클릭(`sp.py ego create`)은 실제 사이트에서 테스트한 적이 없고 모의 페이지에서만 확인했습니다. 처음 쓸 때는 화면을 지켜보거나, Claude에게 양식만 채우게 하고 만들기는 직접 누르세요.

로그인, 결제, CAPTCHA, 약관 창은 모두 여러분이 직접 처리합니다. Claude는 이런 화면을 만나면 멈춥니다.

<a id="first-song"></a>

## 4. 첫 곡 만들기

인용문은 그대로 복사해서 써도 됩니다.

**1단계, 열기.** 이 폴더에서 Claude Code를 엽니다. 터미널에서 이 폴더로 이동해 `claude`를 실행하거나, 데스크톱 앱에서 이 폴더를 고르세요. 처음에는 이 폴더를 신뢰하는지 묻습니다. hook은 `.claude/settings.json`에 적혀 있고, 제작 규칙을 대화로 읽어 들이는 역할을 합니다.

**2단계, 크레딧을 쓰지 않고 기획과 가사부터 보기.**

> 노래 만들어 줘. 기획과 가사부터 보여 주고 크레딧은 아직 쓰지 마. 늦은 밤 차를 몰고 집에 가는 이야기, R&B, 남자 보컬, 한국어로.

장르를 정하지 못했다면 주제만 말해도 됩니다. 알아서 정하고 이유를 적어 줍니다. 완성된 카드는 `projects\<곡 이름>\03_suno_inputs\suno-input.md`에 있습니다.

**3단계, 마음에 들 때까지 고치기.**

> 후렴이 너무 길어. 좀 줄여 줘. 2절은 비 오는 날로 바꿔 줘.

**4단계, 생성하기.**

> 좋아, 한 번 생성해 줘. 크레딧이 얼마나 드는지 먼저 알려 줘.

MCP도 연결하지 않고 ego lite도 설치하지 않았다면 “붙여넣을 수 있는 카드로 줘”라고 말하고, suno.com에 직접 붙여넣은 뒤 만들기를 누르세요.

**5단계, Suno에서 듣고, 한 곡을 골라, 내려받기.** 어느 곡을 골랐는지 Claude에게 알려 주고 파일을 아래처럼 넣으세요(곡 이름의 공백은 `-`로 바뀝니다).

```text
projects\<곡 이름>\inbox\
├─ <곡 이름>.wav          전체 곡. MP3가 아니라 WAV
└─ <곡 이름> stems\       스템은 이 하위 폴더에. 이름에 stems가 들어가야 합니다
   ├─ 0 Lead Vocals.wav
   ├─ 1 Backing Vocals.wav
   ├─ 2 Drums.wav
   └─ …
```

- 스템을 ZIP으로 받았다면 **먼저 압축을 풀고** ZIP은 `inbox` 밖으로 옮기세요. ZIP이 남아 있으면 가져오기가 되지 않습니다.
- 스템은 크레딧이 따로 듭니다. 스템이 없어도 마스터는 만들 수 있지만 반주, 아카펠라, 리믹스는 나오지 않습니다.

**6단계, 완성 파일 만들기.**

> 파일 넣었어. 가져와서 마스터까지 만들어 줘.

결과는 `projects\<곡 이름>\08_delivery\`에 있습니다.

| 폴더 | 내용 |
|---|---|
| `01_final_music` | 최종 음악: 24-bit WAV, 16-bit WAV, 미리 듣기용 MP3 |
| `02_instrumental` | 반주 |
| `03_vocals` | 리드 보컬, 코러스, 아카펠라 |
| `04_stems` | 스템 |
| `05_project` | REAPER 프로젝트 |
| `06_reports` | 검사 보고서 |

스템이 없으면 `02`, `03`, `04`는 만들어지지 않습니다. `README.md`부터 보세요. 통과하지 못한 검사가 적혀 있습니다.

**리믹스도 듣고 싶다면:**

> 리믹스도 하나 만들어서 원래 것과 비교해 줘.

리믹스는 따로 저장되며 완성 파일을 바꾸지 않습니다.

- 리믹스 마스터: `projects\<곡 이름>\07_master\post\remix\`
- 같은 음량으로 맞춘 비교 클립: `projects\<곡 이름>\07_master\post\listen\`. 파일 이름은 X와 Y뿐이고 답은 `ab-key.json`에 있으니 들은 다음에 여세요
- 보고서: `projects\<곡 이름>\07_master\post\post-report.md`

리믹스가 더 좋으면 “리믹스로 해 줘”라고 말하세요. `01_final_music`에 리믹스가 들어가고, 이전 버전은 `01_final_music\original_master\`에 남아 언제든 되돌릴 수 있습니다.

<a id="own-song"></a>

## 5. 이미 곡이 있고 후반 작업만 해 보고 싶다면

Suno 계정도 크레딧도 필요 없습니다. WAV나 FLAC 파일이 있어야 합니다. MP3로도 끝까지 실행되지만 검사를 통과하지 못합니다. 손실 압축 파일은 마스터의 원본으로 알맞지 않기 때문입니다.

**Claude에게 말하기** (파일 경로만 바꾸세요):

> 이미 완성된 곡 D:\Music\demo.wav가 있어. Suno로 생성하지 말고 프로젝트를 만들어 가져온 다음 마스터를 만들어 줘. 그다음 스템으로 분리해서 리믹스도 만들고 원래 것과 비교해 줘. 내려받을 게 있으면 먼저 물어봐.

**직접 명령을 입력하기**: 저장소 폴더에서 PowerShell을 엽니다. 첫 줄은 짧은 이름을 만드는 것으로, 이 창에서만 쓸 수 있습니다. 아래 절에서도 이 이름을 씁니다.

```powershell
function suno { & ".venv\Scripts\python.exe" ".claude\skills\suno-producer\scripts\sp.py" @args }
```

### 마스터만 만들기 (1분 정도, 추가 설치 없음)

```powershell
suno new "demo" --genre pop-band --mode A
Copy-Item "D:\Music\demo.wav" "projects\demo\inbox\demo.wav"
suno ingest "demo"
suno finish "demo"
```

결과는 `projects\demo\08_delivery\01_final_music\`에 있습니다.

`--genre`는 마스터와 검사에 어떤 수치를 쓸지 정합니다. 가장 가까운 것을 고르세요.

| 입력값 | 장르 | 입력값 | 장르 |
|---|---|---|---|
| `pop-band` | 팝 | `metal-heavy` | 메탈 |
| `ballad` | 발라드 | `folk-acoustic` | 포크, 컨트리, 어쿠스틱 |
| `rnb-soul` | R&B, 소울 | `jazz-acoustic` | 재즈 |
| `hiphop-trap` | 힙합, 트랩 | `cinematic-orchestral` | 영화 음악, 오케스트라 |
| `club-electronic` | 클럽, 일렉트로닉 | `latin-carib` | 라틴, 카리브 |
| `synth-dark` | 다크 신스 | `ambient-lofi` | 앰비언트, 로파이 |
| `rock-band` | 록 | | |

마지막 줄에 `技术验收未通过`(기술 검사를 통과하지 못함)이라고 나와도 마스터는 만들어져 있습니다. 어떤 항목이 걸렸는지는 `08_delivery\README.md`에 있습니다. 흔한 원인은 길이입니다. 장르마다 범위가 있어서 너무 짧거나 길면 통과하지 못합니다.

### 스템으로 분리해서 리믹스하기

먼저 분리 도구와 모델 두 개를 설치합니다. 약 2.2 GB이고 방법은 6절의 “분리”에 있습니다. 그다음 위에 이어서 실행합니다.

```powershell
suno separate "projects\demo\inbox\demo.wav" --out "projects\demo\inbox\demo stems"
suno ingest "demo"
suno finish "demo"
suno post "demo" --upgrade
```

- 샘플레이트는 신경 쓰지 않아도 됩니다. 스템은 원곡과 같은 샘플레이트로 나옵니다(44.1 kHz, 48 kHz 모두 가능).
- CPU만 쓰면 분리에 곡 길이의 2~4배가 걸립니다. 제작자의 컴퓨터에서 3분 10초짜리 테스트 음원을 분리하는 데 10분, `post --upgrade`에 3분 반이 걸렸습니다.
- 분리가 중간에 실패하면 원인을 해결하고 `separate`를 다시 실행하세요. 성공한 다음에 `ingest`를 실행해야 합니다. 그러지 않으면 만들다 만 파일까지 들어갑니다.
- `--upgrade`는 섞기 전에 저음을 보강하고 고음을 손봅니다. 6절의 샘플 악기가 없어도 실행되며, 샘플이 필요한 층만 건너뜁니다.
- `post`는 마지막에 어느 쪽을 권하는지 한 줄로 알려 줍니다. 종료 코드가 1이어도 마스터 검사 한 항목이 걸린 것일 수 있습니다. 이유는 `post-report.md`에 있습니다.

비교 클립과 보고서의 위치는 4절 끝에 있습니다. 골랐다면:

```powershell
suno finish "demo" --promote post --choice "리믹스가 좋아"        # 리믹스로 바꾸기
suno finish "demo" --promote original --choice "원래 버전으로"    # 되돌리기
suno gates "demo"                                                 # 인코딩 후 트루 피크, 모노, 휴대폰 스피커 검사
suno deliver "demo"                                               # 08_delivery\07_release로 패키징
```

`gates`와 `deliver`는 마지막에 실행하세요. `finish`를 다시 실행하면 이전 `08_delivery`는 보관 폴더로 옮겨집니다.

보고서와 프로젝트를 곡의 구간에 맞추려면 `projects\demo\project.json`에 템포와 구간을 적고 `finish`를 한 번 더 실행하세요.

```json
"bpm": 96,
"sections": [{"name": "Verse 1", "start_s": 12.5}, {"name": "Chorus", "start_s": 41.0}]
```

분리한 스템에는 다른 소리가 조금씩 섞여 있고, 많이 다듬을수록 잘 들립니다. 그러니 꼭 원래 버전과 비교하세요. 들어 보고 느낀 점은 [“후반 작업 피드백” 양식](https://github.com/j0912hq7-Labs/suno-producer/issues/new?template=post-production.yml)으로 알려 주세요.

<a id="extras"></a>

## 6. 선택 도구 (자동으로 설치되지 않음)

가사 쓰기, 검사, 생성, Suno 공식 스템 가져오기, 믹싱, 마스터링, 검수, 패키징에는 이 절의 도구가 필요 없습니다. 빠진 것이 있으면 해당 명령이 알려 줍니다. 설치한 뒤에는 `suno tools`로 확인하세요(짧은 이름을 만드는 방법은 5절에 있습니다).

명령은 모두 저장소 폴더의 PowerShell에서 실행합니다. “분리”(CPU 버전)의 설치 명령은 2026-12-23에 다시 실행해 확인했지만, 모델을 내려받는 두 줄은 다시 실행하지 않았습니다. 나머지는 제작자의 컴퓨터에 설치된 버전을 기준으로 적었고, 새 컴퓨터에서 하나씩 다시 실행해 보지는 않았습니다.

| 기능 | 설치할 것 | 크기 | 없으면 |
|---|---|---|---|
| `transcribe`: 단어별 가사 시간, 구간 찾기, 자막 | faster-whisper-large-v3-turbo (MIT) | 1.6 GB | 구간 시간을 직접 적습니다. LRC, SRT 자막에는 다른 시간 정보가 필요합니다 |
| `separate`: 전체 곡을 스템으로 분리 | audio-separator (MIT)와 모델 | 환경 약 1.3 GB, GPU 버전 약 5 GB. 모델 약 1 GB | Suno 공식 스템만 쓸 수 있습니다 |
| `audio2midi`, `notes`의 화음 파트 | basic-pitch (Apache-2.0), Python 3.10 필요 | 약 0.5 GB | 화음 파트는 Suno가 주는 MIDI에만 의존합니다 |
| `separate --mode 4stem`, `notes`, `chords`: 더 정확한 분리, 채보, 코드 | SubRoformer (MIT), dettato (Apache-2.0), lv-chordia (MIT). 환경 하나를 함께 씁니다 | 환경 약 16 GB, 가중치 약 0.35 GB, NVIDIA GPU 필요 | 분리는 Demucs로, 채보와 코드는 내장 방식으로 돌아갑니다 |
| `vocal-models`: 리드와 화음 분리, 리버브 제거, 흐린 보컬 복원 | 보컬 모델 세 개(GPL-3.0 둘, MIT 하나). “분리”의 GPU 환경에서 실행 | 약 0.45 GB | 이 세 가지만 쓸 수 없고 나머지는 그대로입니다 |
| `--reference`: 참고곡에 맞춘 마스터링, 모든 샘플레이트 | Matchering 2.1.0 (GPL-3.0), 별도 환경 | 약 0.2 GB | 기본 환경의 이전 버전만 쓸 수 있고 44.1 kHz만 됩니다 |
| `notes`: 더 정확한 박자와 리드 멜로디 | beat_this (MIT), PESTO (LGPL-3.0), music21 (BSD-3), jianpu-ly (Apache-2.0) | GPU 버전 약 4.6 GB, CPU 버전은 훨씬 작음 | 실행은 되지만 단순한 방법을 써서 결과가 더 거칩니다 |
| `score --pdf`: 오선보 PDF | MuseScore Studio 4 (GPL-3.0) | 약 0.4 GB | MusicXML과 텍스트만 나옵니다 |
| `score --pdf`: 숫자보 PDF | LilyPond (GPL) | 약 0.1 GB | 숫자보 텍스트만 나옵니다 |
| `upgrade`, `post --upgrade`: 샘플 악기로 다시 연주 | sfizz (BSD-2)와 CC0 샘플 라이브러리 | 8 MB, 추가로 최대 3.7 GB | 샘플이 필요한 층을 건너뜁니다. 저음 보강과 고음 보정은 그대로 합니다 |
| `render-midi`: MIDI 들어 보기 | FluidSynth (LGPL-2.1)와 MuseScore_General.sf3 (MIT) | 3 MB와 40 MB | 스크립트에 든 간단한 미리 듣기 음색을 씁니다 |
| `session-mix`, 프로젝트 열기 | REAPER 7 (상용, 평가 기간 있음), Dragonfly Reverb (GPL-3.0, 선택) | 약 15 MB와 22 MB | 믹싱과 마스터링은 됩니다. 프로젝트를 열 수 없을 뿐입니다 |
| `ear2`: 로컬 듣기 모델 | MOSS-Music-8B (Apache-2.0), Music Flamingo (NVIDIA 비상업 라이선스) | 18 GB, 16.5 GB, 환경 각각 약 6 GB, 비디오 메모리 16 GB 필요 | Suno MCP의 듣기 검사를 쓰거나 직접 듣습니다 |

### 가사 전사

```powershell
.\.venv\Scripts\hf.exe download mobiuslabsgmbh/faster-whisper-large-v3-turbo --local-dir tools\whisper-models\faster-whisper-large-v3-turbo
```

구간을 찾으려면 `[Verse 1]`, `[Chorus]` 같은 구간 태그를 붙인 가사를 `projects\<곡 이름>\03_suno_inputs\suno-input.md`의 Lyrics 부분에 넣습니다(이 도구로 쓴 곡은 이미 들어 있습니다). 가져오기를 마친 뒤 아래 줄을 실행하면 구간마다 시작 시간을 `project.json`에 적어 줍니다.

```powershell
suno transcribe "projects\demo\04_takes\demo.wav" --project "demo" --write-sections
```

### 분리

```powershell
.\.venv\Scripts\python.exe -m venv .venv-sep
.\.venv-sep\Scripts\python.exe -m pip install --no-cache-dir "audio-separator[cpu]" audioread
.\.venv-sep\Scripts\audio-separator.exe -m vocals_mel_band_roformer.ckpt --model_file_dir .models-sep --download_model_only
.\.venv-sep\Scripts\audio-separator.exe -m htdemucs_6s.yaml --model_file_dir .models-sep --download_model_only
```

audio-separator는 0.49.2 이상을 쓰세요. 이전 버전은 조각이 이어지는 곳에 작은 이음매가 남습니다. `audioread`를 빼지 마세요. 자동으로 설치되지 않아서, 없으면 `separate`가 `No module named 'audioread'` 오류로 멈춥니다.

NVIDIA 그래픽카드가 있으면 `.venv-sep-gpu`를 따로 만들고, GPU용 torch를 먼저 설치한 다음 같은 패키지를 설치합니다. 두 환경이 모두 있으면 GPU 쪽을 먼저 씁니다.

```powershell
.\.venv\Scripts\python.exe -m venv .venv-sep-gpu
.\.venv-sep-gpu\Scripts\python.exe -m pip install --no-cache-dir torch==2.9.1 torchaudio==2.9.1 --index-url https://download.pytorch.org/whl/cu128
.\.venv-sep-gpu\Scripts\python.exe -m pip install --no-cache-dir "audio-separator[cpu]" audioread
```

모델 가중치는 저마다 라이선스가 다릅니다. 상업적으로 쓰기 전에 배포 페이지를 확인하세요.

### 더 정확한 분리, 채보, 코드

환경 하나를 세 도구가 함께 씁니다. NVIDIA GPU가 필요합니다. 없어도 계산은 되지만 3분 30초짜리 곡에 한 시간 넘게 걸리므로, 기본값은 이전 방식으로 돌아갑니다.

```powershell
.\.venv\Scripts\python.exe -m venv .venv-post
.\.venv-post\Scripts\python.exe -m pip install --no-cache-dir torch==2.9.1 torchaudio==2.9.1 --index-url https://download.pytorch.org/whl/cu128
.\.venv-post\Scripts\python.exe -m pip install --no-cache-dir soundfile librosa omegaconf einops rotary-embedding-torch safetensors dettato==2.0.1 lv-chordia==1.1.0
git clone https://github.com/ArchiMickey/SubRoformer.git tools\SubRoformer
git -C tools\SubRoformer checkout adb2424
.\.venv\Scripts\hf.exe download archimickey/SubRoformer checkpoints/subroformer_base_4stem_1400000_ema_fp16.safetensors configs/sbroformer_base_4stem.yaml --revision 52aec5e --local-dir .models-post\subroformer
.\.venv\Scripts\hf.exe download kobimusic/dettato model.safetensors config.json --local-dir .models-post\dettato\dettato
.\.venv\Scripts\hf.exe download kobimusic/dettato-evidence model.safetensors config.json --local-dir .models-post\dettato\dettato-evidence
.\.venv\Scripts\hf.exe download kobimusic/dettato-drums model.safetensors config.json --local-dir .models-post\dettato\dettato-drums
```

SubRoformer 가중치는 상업적 사용이 가능하다고 적혀 있지만, 학습 데이터에 비상업용인 MUSDB18-HQ가 들어 있습니다. 제작자는 사용자가 직접 확인하라고 안내합니다.

### 보컬 모델

먼저 위 “분리”의 GPU 환경을 만든 뒤 모델 세 개를 내려받습니다. 따로 요청할 때만 사용합니다.

```powershell
.\.venv\Scripts\hf.exe download anvuew/karaoke_bs_roformer karaoke_bs_roformer_anvuew.ckpt karaoke_bs_roformer_anvuew.yaml --revision 0d4423d --local-dir .models-post\anvuew-karaoke
.\.venv\Scripts\hf.exe download anvuew/dereverb_bs_roformer dereverb_bs_roformer_anvuew_sdr_22.5050.ckpt config.yaml --revision bd5c6b5 --local-dir .models-post\anvuew-dereverb
.\.venv\Scripts\hf.exe download smulelabs/Smule-Renaissance-Small smule-renaissance-small.pt model.py --revision 12024e3 --local-dir .models-post\smule-renaissance-small
```

앞의 두 가중치는 GPL-3.0, 세 번째는 MIT입니다. `model.py`가 등록된 파일과 다르면 스크립트가 실행하지 않습니다.

### 참고곡에 맞춘 마스터링

```powershell
.\.venv\Scripts\python.exe -m venv .venv-mg
.\.venv-mg\Scripts\python.exe -m pip install --no-cache-dir matchering==2.1.0
```

### 채보와 악보

```powershell
.\.venv\Scripts\python.exe -m venv .venv-notes
.\.venv-notes\Scripts\python.exe -m pip install --no-cache-dir torch==2.9.1 torchaudio==2.9.1 --index-url https://download.pytorch.org/whl/cu128
.\.venv-notes\Scripts\python.exe -m pip install --no-cache-dir beat-this pesto-pitch music21 mido pretty_midi jianpu-ly soundfile soxr
.\.venv-notes\Scripts\python.exe -c "from beat_this.inference import load_checkpoint; load_checkpoint('final0')"
```

NVIDIA 그래픽카드가 없으면 둘째 줄의 주소를 `https://download.pytorch.org/whl/cpu`로 바꾸세요. 마지막 줄은 81 MB짜리 박자 추적 가중치를 사용자 폴더의 torch 캐시에 내려받습니다. 스크립트가 그곳에서 찾습니다.

basic-pitch는 Python 3.10에서만 됩니다. uv(https://docs.astral.sh/uv/ )로 설치하는 것이 가장 간단합니다.

```powershell
uv venv .venv-bp --python 3.10
uv pip install --python .venv-bp\Scripts\python.exe basic-pitch
```

### 압축만 풀면 되는 도구

| 도구 | 다운로드 페이지 | 압축을 푼 뒤 있어야 할 파일 |
|---|---|---|
| MuseScore Studio 4 | https://musescore.org/ | `tools\MuseScore\bin\MuseScore4.exe` |
| LilyPond (2.24.4로 테스트) | https://lilypond.org/download.html | `tools\lilypond\bin\lilypond.exe` |
| FluidSynth (2.6.4로 테스트) | https://github.com/FluidSynth/fluidsynth/releases | `tools\fluidsynth\bin\fluidsynth.exe` |
| MuseScore_General.sf3 | https://ftp.osuosl.org/pub/musescore/soundfont/MuseScore_General/ | `tools\soundfonts\MuseScore_General.sf3` |
| sfizz (1.2.3으로 테스트) | https://github.com/sfztools/sfizz/releases | `tools\sfizz\bin\sfizz_render.exe` |
| Dragonfly Reverb (3.2.10으로 테스트) | https://github.com/michaelwillis/dragonfly-reverb/releases | `tools\vst3\DragonflyPlateReverb.vst3` 등 |
| REAPER 7 | https://www.reaper.fm/download.php | 기본 위치에 설치하거나 `tools\REAPER\reaper.exe` |

샘플 라이브러리는 모두 CC0이고 https://github.com/sfzinstruments 에 있습니다. 라이브러리마다 폴더가 하나씩이며, `tools\sfz\`에 넣고 폴더 이름은 바꾸지 마세요.

| 폴더 | 악기 | 크기 |
|---|---|---|
| `Osiris_Piano` | 피아노 | 467 MB |
| `karoryfer.growlybass` | 일렉트릭 베이스 | 182 MB |
| `karoryfer.black-and-blue-basses` | 일렉트릭 베이스, 여러 음색 | 1.1 GB |
| `dsmolken.double-bass` | 더블 베이스 | 276 MB |
| `karoryfer.emilyguitar` | 일렉트릭 기타, 클린 톤 | 120 MB |
| `karoryfer-bigcat.cello` | 첼로 | 139 MB |
| `virtuosity_drums` | 어쿠스틱 드럼 | 1.4 GB |

필요한 것만 설치하면 됩니다. 없는 악기는 건너뜁니다. 완성곡에 MuseScore_General의 음색(합주 현악, 일렉트릭 피아노, 오르간, 금관 등)을 썼다면 곡 설명에 출처를 적어야 합니다.

로컬 듣기 모델은 설치 과정이 길어서 `.claude/skills/suno-producer/references/local-studio.md` 5절에 따로 적었습니다(중국어 문서이니 Claude에게 안내해 달라고 하세요).

도구가 다른 곳에 설치되어 있으면 저장소 폴더에 `studio-tools.yaml`을 만드세요. 키 이름은 `suno tools`가 출력합니다. 예:

```yaml
musescore: C:/Program Files/MuseScore 4/bin/MuseScore4.exe
```

<a id="trouble"></a>

## 7. 문제가 생기면

먼저 이 두 줄을 실행하세요. 둘 다 무엇이 빠졌는지 알려 줍니다. 첫째 줄은 보기만 하고 아무것도 바꾸지 않습니다. 둘째 줄은 `env-report.json` 파일을 만듭니다.

```powershell
.\install.cmd -NoDownload
& ".venv\Scripts\python.exe" ".claude\skills\suno-producer\scripts\sp.py" env
```

| 증상 | 해결 방법 |
|---|---|
| “애플리케이션 제어 정책에서 이 파일을 차단했습니다”라고 나옴 | Windows 스마트 앱 컨트롤이 서명되지 않은 모듈을 막은 것입니다. 어떤 모듈인지는 `sp.py env`가 알려 줍니다. 필수 패키지 다섯 개가 막혔을 때만 문제가 됩니다. 이것 때문에 스마트 앱 컨트롤을 끄지는 마세요. 설명은 `.claude/skills/suno-producer/references/software-stack.md`에 있습니다 |
| 설치 중 다운로드 실패 | 대부분 네트워크나 프록시 문제입니다. `install.cmd`를 다시 실행하면 끝난 부분은 건너뜁니다 |
| 설치 중 SHA-256이 맞지 않는다며 멈춤 | 내려받은 파일이 목록과 달라서 쓰지 않은 것입니다. 다른 네트워크에서 다시 해 보고, 그래도 같으면 이슈를 올려 주세요 |
| 패키지 설치 중 경로를 찾을 수 없다고 나옴 | 폴더가 너무 깊은 곳에 있습니다. 더 짧은 경로로 옮겨 다시 설치하세요 |
| Claude가 제작 규칙을 따르지 않음 | `.venv`가 있는지, Git for Windows가 설치되어 있는지 확인하세요. hook이 실행되지 않아도 `CLAUDE.md`가 두 규칙 파일을 불러옵니다 |
| 폴더를 다른 곳으로 옮김 | `install.cmd`를 다시 실행하고 `.venv`를 다시 만드는 데 동의하세요 |
| Suno 화면이 달라져 스크립트가 멈춤 | Suno 웹사이트가 바뀐 것입니다. 우선 직접 붙여넣고, `sp.py ego doctor` 출력을 붙여 이슈를 올려 주세요 |

그래도 해결되지 않으면 [이슈를 올려 주세요](https://github.com/j0912hq7-Labs/suno-producer/issues/new/choose). 로그에서 사용자 이름과 계정은 먼저 지워 주세요.

이슈를 올리기 전에 자체 테스트를 모두 돌려 볼 수도 있습니다: `selftest`, `selftest-mcp`, `selftest-creative`, `selftest-upgrade`, `selftest-atoms`, `selftest-studio`, `selftest-post`, `selftest-ego`. `selftest-atoms`와 `selftest-post`는 각각 9분, `selftest-ego`는 5분쯤 걸립니다. 모두 Suno 계정을 건드리지 않습니다.

<a id="uninstall"></a>

## 8. 제거

**먼저 백업하세요.** 여러분의 곡은 이 폴더의 `projects\`에 있습니다. 남길 것은 따로 복사해 두세요.

그다음 폴더 전체를 지우면 됩니다. 휴대용 Python, ffmpeg, `.venv`, 6절에서 설치한 환경과 모델이 모두 이 안에 있어 함께 지워집니다.

폴더 밖에는 아래 항목이 남을 수 있습니다. 해당 기능을 썼을 때만 생깁니다.

| 위치(파일 탐색기 주소창에 붙여넣을 수 있습니다) | 무엇인가 | 지우는 방법 |
|---|---|---|
| `%LOCALAPPDATA%\suno-runner` | ego lite가 없을 때 `studio-export`가 쓰는 전용 브라우저 프로필. **Suno 로그인 상태가 들어 있습니다** | 그 브라우저 창을 닫고 폴더 전체를 지웁니다 |
| `%USERPROFILE%\.cache\torch\hub\checkpoints\beat_this-final0.ckpt` | 채보에 쓰는 박자 추적 가중치, 81 MB | 이 파일 하나만 지웁니다. 같은 폴더의 다른 파일은 다른 프로그램의 것일 수 있습니다 |
| `%TEMP%\suno-reaper-render-cfg` | REAPER로 렌더링할 때 만든 임시 설정 | 지웁니다 |

설치 프로그램은 pip 캐시를 남기지 않습니다. 6절에서 uv로 basic-pitch를 설치했다면 uv의 캐시와 Python 3.10이 사용자 폴더에 남습니다. 다른 프로젝트에서도 쓸 수 있으니 지울지는 uv 설명서를 보고 정하세요.

이 폴더와 별개인 것이 두 가지 더 있습니다. Claude에 추가한 Suno 연결(폴더를 지우기 전에 이 폴더에서 `claude mcp remove suno`를 실행)과, 직접 설치한 ego lite나 REAPER 같은 프로그램(Windows 설정에서 제거)입니다.

<h3 align="center"><a href="https://j0912hq7-labs.github.io/suno-producer/ko.html"><picture><source type="image/avif" media="(prefers-color-scheme: dark) and (prefers-reduced-motion: no-preference)" srcset="readme/hero-ko-dark.avif"><source media="(prefers-color-scheme: dark)" srcset="readme/hero-ko-dark.webp"><source type="image/avif" media="(prefers-reduced-motion: no-preference)" srcset="readme/hero-ko-light.avif"><img width="100%" src="readme/hero-ko-light.webp" alt="몇 초면 발매급 음악이 나옵니다: 살아 움직이는 액체 금속 뒤에 제목이 서 있습니다"></picture></a></h3>

<p align="center">원하는 것을 한마디로 말하세요. 기획, 가사, 프롬프트를 쓰고 Suno에 맡긴 뒤,<br>내 컴퓨터에서 믹싱, 마스터링, 검사, 패키징까지 합니다.</p>

<p align="center"><a href="https://j0912hq7-labs.github.io/suno-producer/ko.html"><picture><source media="(prefers-color-scheme: dark)" srcset="readme/go-site-ko-dark.svg"><img height="40" src="readme/go-site-ko-light.svg" alt="웹사이트 열기"></picture></a>&nbsp;&nbsp;<a href="#install"><picture><source media="(prefers-color-scheme: dark)" srcset="readme/go-install-ko-dark.svg"><img height="40" src="readme/go-install-ko-light.svg" alt="세 단계로 설치"></picture></a></p>

<p align="center"><a href="README.md"><picture><source media="(prefers-color-scheme: dark)" srcset="readme/lang-zh-off-dark.svg"><img height="30" src="readme/lang-zh-off-light.svg" alt="中文"></picture></a>&nbsp;<a href="README.en.md"><picture><source media="(prefers-color-scheme: dark)" srcset="readme/lang-en-off-dark.svg"><img height="30" src="readme/lang-en-off-light.svg" alt="English"></picture></a>&nbsp;<picture><source media="(prefers-color-scheme: dark)" srcset="readme/lang-ko-on-dark.svg"><img height="30" src="readme/lang-ko-on-light.svg" alt="한국어"></picture></p>

<p align="center"><sub><a href="LICENSE">저자 창작물에만 MIT 적용</a> · <a href="NOTICE.md">적용 범위 및 제3자 고지</a></sub></p>

<p align="center"><sub>‘몇 초’는 Suno가 생성하는 단계를 말하며, 그때그때 대기열에 따라 달라집니다. 후반 작업은 내 컴퓨터에서 따로 걸립니다. 제작자의 컴퓨터에서 2분&nbsp;57초짜리 곡을 마스터링하는 데 1분&nbsp;13초, 반주를 보강해 다시 믹싱하는 데 4분&nbsp;48초가 걸렸습니다. ‘발매급’은 음량과 트루 피크처럼 측정할 수 있는 기준을 뜻합니다. 좋게 들리는지는 여러분의 귀가 정합니다.</sub></p>

<br>

<h3><picture><source media="(prefers-color-scheme: dark)" srcset="readme/think-ko-dark.svg"><img width="846" src="readme/think-ko-light.svg" alt="생각 · 몇 걸음 더 생각합니다"></picture></h3>

Suno에 바로 프롬프트를 쓰면 결과는 대부분 운입니다. suno-producer는 음반사의 작업 방식을 규칙과 스크립트로 옮겼고, Claude가 하나씩 따라갑니다.

<p align="center"><picture><source media="(max-width: 600px) and (prefers-color-scheme: dark)" srcset="readme/flow-ko-dark-s.svg"><source media="(max-width: 600px)" srcset="readme/flow-ko-light-s.svg"><source media="(prefers-color-scheme: dark)" srcset="readme/flow-ko-dark.svg"><img width="846" src="readme/flow-ko-light.svg" alt="한 곡이 거치는 여덟 단계: 한마디, 기획, 프롬프트, 생성, 나누기, 고치기, 합치기, 측정"></picture></p>

- **먼저 고르고, 그다음 씁니다.** 구체적인 음악 요소 2,517개와 장르 프로필 66개에서 먼저 조합을 고르고, 선택마다 이유를 적습니다.
- **곡마다 다릅니다.** 최근 곡에 무엇을 썼는지 장부에 적어 두고, 너무 겹치면 스스로 바꿉니다.
- **보내기 전에 검사합니다.** 글자 수, 괄호, 라임, 줄 길이, 아티스트 이름, 충돌하는 단어를 먼저 고칩니다. 생성한 뒤에는 Suno가 얼마나 따랐는지 다시 측정합니다.
- **말이 되는 가사.** 문장이 먼저 자연스러워야 박자에 맞춥니다. 중국어, 영어, 한국어, 일본어 라임과 음절을 검사합니다.
- **한 번에 하나만 바꿉니다.** 손상이 적은 방법부터, 최대 세 번. 모든 버전이 남아 있어 언제든 되돌릴 수 있습니다.
- **완성품을 한꺼번에.** 완성곡, 반주, 보컬, 스템, MIDI, 악보, REAPER 프로젝트까지 건네줍니다.

<br>

<h3><picture><source media="(prefers-color-scheme: dark)" srcset="readme/write-ko-dark.svg"><img width="846" src="readme/write-ko-light.svg" alt="쓰기 · 한마디가 프롬프트 한 장으로"></picture></h3>

스타일, 가사, 구간 태그, 피해야 할 것까지 한 번에 씁니다. 바탕은 음악 요소 라이브러리입니다. 요소 하나는 구체적인 음악적 선택 하나이고, 에너지, 형식, 화성, 가사 등 열 가지로 나뉘며 모두 2,517개입니다. 대부분 아직 ‘미검증’이고, 실제로 들어 본 곡으로만 확인할 수 있습니다.

<p align="center"><a href="https://j0912hq7-labs.github.io/suno-producer/ko.html#write"><picture><source type="image/avif" media="(prefers-color-scheme: dark) and (prefers-reduced-motion: no-preference)" srcset="readme/record-dark.avif"><source media="(prefers-color-scheme: dark)" srcset="readme/record-dark.webp"><source type="image/avif" media="(prefers-reduced-motion: no-preference)" srcset="readme/record-light.avif"><img width="100%" src="readme/record-light.webp" alt="프롬프트 글자로 짜인 음반이 금속 방울 2,517개로 흩어져 열 개의 기둥이 되고, 손그림 음반으로 돌아온 뒤 금속이 됩니다"></picture></a></p>

<details>
<summary><b>예시 보기</b></summary>
<br>

이렇게 말하면:

> 늦은 밤 운전해서 집에 가는 노래를 써 줘. 남자 목소리, 너무 슬프지 않게. 가사는 중국어로.

Suno에 이렇게 건넵니다(일부):

**스타일**

```text
Warm clean tenor, close and dry in the verse, opening into stacked falsetto in the hook.
Alternative R&B at 92 BPM in A minor, a laid-back half-time pocket.
A muted guitar figure answers each line; sub bass holds back until the chorus.
Yearning at first, wide awake by the end.
Dry front-room vocal, long plate tail on the last word.
```

**가사**

```text
[Verse 1 - close and dry, guitar answers]
便利店的灯照着半条街
我把车窗摇下来一点
后座还放着你借的伞
导航说再走七分钟

[Chorus - open, stacked falsetto, sub bass in]
慢一点开 慢一点开
天亮之前都不算晚
慢一点开 慢一点开
这条路我还想再看
```

글이 아니라 음악에서 시작할 수도 있습니다. 화음과 멜로디를 MIDI로 써서 Suno에 넘길 수 있습니다.

</details>

<br>

<h3><picture><source media="(prefers-color-scheme: dark)" srcset="readme/split-ko-dark.svg"><img width="846" src="readme/split-ko-light.svg" alt="나누기 · 한 곡을 한 겹씩"></picture></h3>

스템은 Suno에서 받고, 개수는 곡마다 다릅니다. 없으면 분리 도구를 설치해 내 컴퓨터에서 나눕니다. MIDI로 옮기고 멜로디, 드럼, 타브, 총보까지 악보로 만들 수도 있습니다.

<p align="center"><a href="https://j0912hq7-labs.github.io/suno-producer/ko.html#split"><picture><source type="image/avif" media="(prefers-color-scheme: dark) and (prefers-reduced-motion: no-preference)" srcset="readme/strands-dark.avif"><source media="(prefers-color-scheme: dark)" srcset="readme/strands-dark.webp"><source type="image/avif" media="(prefers-reduced-motion: no-preference)" srcset="readme/strands-light.avif"><img width="100%" src="readme/strands-light.webp" alt="금속 한 가닥이 일곱 가닥으로 갈라져 보컬, 드럼, 베이스, 기타, 건반, 현악, 효과음의 파형이 되고, 한 번 재생된 뒤 다시 하나가 됩니다"></picture></a></p>

<br>

<h3><picture><source media="(prefers-color-scheme: dark)" srcset="readme/fix-ko-dark.svg"><img width="846" src="readme/fix-ko-light.svg" alt="고치기 · 속이 보여야 제대로 고칩니다"></picture></h3>

먼저 측정하고, 그다음 손댑니다. 치찰음, 숨소리, 저역 충돌, 답답한 고역은 기준을 넘을 때만 처리합니다. 다시 측정해 나빠졌으면 되돌립니다. 이펙트 66개와 처리 규칙 304개(213개는 바로 실행)가 모두 내 컴퓨터 안에 있고, 어디에도 올리지 않습니다.

<p align="center"><a href="https://j0912hq7-labs.github.io/suno-producer/ko.html#fix"><picture><source type="image/avif" media="(prefers-color-scheme: dark) and (prefers-reduced-motion: no-preference)" srcset="readme/lens-dark.avif"><source media="(prefers-color-scheme: dark)" srcset="readme/lens-dark.webp"><source type="image/avif" media="(prefers-reduced-motion: no-preference)" srcset="readme/lens-light.avif"><img width="100%" src="readme/lens-light.webp" alt="렌즈가 금속 음반 위를 움직이며 속에 있는 소리의 고리를 비춥니다"></picture></a></p>

Claude에게 말만 하면 됩니다. 직접 입력하려면 곡을 가져와 테이크를 고른 뒤 실행하세요.

```powershell
.\.venv\Scripts\python.exe .claude\skills\suno-producer\scripts\sp.py post "곡이름" --upgrade
```

<details>
<summary><b>후반 작업의 모든 단계</b></summary>
<br>

- **먼저 측정**: 음량, 트루 피크, 다이내믹, 대역 균형, 치찰음, 숨소리, 클리핑. 기준 안에 있으면 건드리지 않습니다. `post`
- **보컬**: 디에싱, 공진 억제, 음량 라이딩, 컴프레션, EQ, 리버브, 딜레이, 합성 화음. 튠은 기본으로 꺼져 있습니다. `post`
- **반주 업그레이드**: 저음 보강, 드럼 레이어, 샘플 악기 재연주, 고역 보충. 항목마다 따로 켜고 끕니다. `post`
- **믹싱과 마스터링**: 메인 버전 −14.0 LUFS, 트루 피크 −1.0 dBTP 이하. 샘플레이트는 실측값 그대로, 리샘플링하지 않습니다. `post`
- **검사**: 인코딩 후 트루 피크, 모노 합산, 휴대폰 스피커, 플랫폼별 예상 재생 음량을 보고서에 적습니다. `gates`
- **채보**: 트랙별 MIDI와 멜로디, 드럼, 베이스, 건반, 타브, 코드, 숫자보, 총보. `notes` `score`
- **패키징**: WAV, FLAC, MP3, M4A, 시간 정보가 있는 가사, 코러스가 남은 반주, 30초·60초 클립. `deliver`

새 버전과 원본은 같은 음량으로 맞춰 비교합니다. 수치가 나빠졌으면 원본을 권하고, 두 버전 모두 드립니다. 숫자로 판단할 수 없는 몇 단계는 보고서에 표시해 두고 귀에 맡깁니다.

</details>

이미 있는 곡으로 후반 작업만 써 보고 싶다면 <a href="INSTALL.ko.md"><b>INSTALL.ko.md</b></a>에 WAV 하나로 시작하는 전체 순서가 있습니다.

<br>

<h3><picture><source media="(prefers-color-scheme: dark)" srcset="readme/news-ko-dark.svg"><img width="846" src="readme/news-ko-light.svg" alt="새로움 · 후반 작업을 새로 바꿨습니다"></picture></h3>

스템 분리, 채보, 코드 인식, 음정 보정을 모두 더 정확한 방법으로 바꿨습니다. 전과 후를 정답이 있는 같은 문제로 쟀습니다.

<p align="center"><picture><source media="(max-width: 600px) and (prefers-color-scheme: dark)" srcset="readme/rise-ko-dark-s.svg"><source media="(max-width: 600px)" srcset="readme/rise-ko-light-s.svg"><source media="(prefers-color-scheme: dark)" srcset="readme/rise-ko-dark.svg"><img width="846" src="readme/rise-ko-light.svg" alt="업그레이드 전과 후의 점수: 네 스템 분리 9.8 → 11.7 dB; 채보 0.68 → 0.94; 코드 인식 0.72 → 0.92; 음정 보정 42.5 → 14.6 센트; 스템 이음매 56 → 0 곳"></picture></p>

새 이펙트는 이름을 말할 때만 씁니다. 리드·코러스 분리, 잔향 제거, 시머 리버브, 와와, 빠른 버전, 느린 버전.

<br>

<h3><picture><source media="(prefers-color-scheme: dark)" srcset="readme/together-ko-dark.svg"><img width="846" src="readme/together-ko-light.svg" alt="함께 · 이 조각은 모두의 자리입니다"></picture></h3>

로컬 후반 작업은 가장 최근에 추가된 부분입니다. 기본값은 정해 두었지만, 더 많은 분이 자기 곡으로 들어 봐야 정확한지 알 수 있습니다. 코드를 몰라도 도울 수 있습니다.

<p align="center"><a href="https://j0912hq7-labs.github.io/suno-producer/ko.html#together"><picture><source type="image/avif" media="(prefers-color-scheme: dark) and (prefers-reduced-motion: no-preference)" srcset="readme/wedge-dark.avif"><source media="(prefers-color-scheme: dark)" srcset="readme/wedge-dark.webp"><source type="image/avif" media="(prefers-reduced-motion: no-preference)" srcset="readme/wedge-light.avif"><img width="100%" src="readme/wedge-light.webp" alt="금속 음반의 한 조각이 벌어지고, 그 자리는 아직 연필 스케치입니다. 그리고 천천히 닫힙니다"></picture></a></p>

- **들어 보기**: 본인 곡으로 돌려 보고 두 버전을 같은 음량으로 비교해, 어느 쪽이 나은지, 몇 초 지점이 이상한지 알려 주세요.
- **숫자 하나**: 어떤 장르의 완성곡이 있다면 음량과 대역 균형을 알려 주세요. 숫자만 필요하고 음원은 필요 없습니다.
- **소리 더하기**: 새 이펙트, 안심하고 쓸 수 있는 샘플 악기, 잘 아는 장르의 보컬 처리 방법.
- **악보 맞춰 보기**: 정답을 아는 곡으로 채보를 돌려 보고 어느 악기가 많이 틀리는지 봐 주세요.
- **설치해 보기**: 컴퓨터는 저마다 다릅니다. 안 되면 안 된다고 알려 주세요. macOS와 Linux 설치 프로그램은 아직 없습니다.

코드를 고치고 테스트하는 방법은 <a href="CONTRIBUTING.md"><b>CONTRIBUTING.md</b></a>에 있습니다.

<p align="center"><a href="https://github.com/j0912hq7-Labs/suno-producer/issues/new/choose"><picture><source media="(prefers-color-scheme: dark)" srcset="readme/go-issue-ko-dark.svg"><img height="40" src="readme/go-issue-ko-light.svg" alt="의견 남기기"></picture></a></p>

<br>

<a id="install"></a>

<h3><picture><source media="(prefers-color-scheme: dark)" srcset="readme/start-ko-dark.svg"><img width="846" src="readme/start-ko-light.svg" alt="시작 · 설치하고, 한마디만 하세요"></picture></h3>

1. **내 컴퓨터에 두기**\
   초록색 Code 버튼에서 Download ZIP을 골라 압축을 풀거나 `git clone` 합니다.
2. **`install.cmd` 더블클릭**\
   받을 파일의 출처와 크기를 먼저 보여 주고 묻습니다. 프로그램과 도구는 이 폴더 안에 설치되며, 시스템을 바꾸지 않고 관리자 권한도 필요 없습니다.
3. **한마디 하기**\
   이 폴더에서 Claude Code를 열고 “노래 만들어 줘. 기획과 가사부터 보여 주고 크레딧은 아직 쓰지 마”라고 말합니다. 마음에 들면 생성하라고 하면 됩니다.

64비트 Windows 10 또는 11, Claude Code, Git for Windows, 본인의 Suno 계정이 필요합니다. Suno의 최신 플래그십 모델, WAV 다운로드, 상업적 이용은 유료 요금제에서 가능하며 Suno 약관을 따릅니다. Max Mode는 기본으로 켜져 있어 크레딧이 두 배로 들며, 원하지 않으면 꺼 달라고 말하면 됩니다.

Suno 연결 방법, 첫 곡을 만드는 순서, 분리와 채보에 필요한 추가 도구는 <a href="INSTALL.ko.md"><b>INSTALL.ko.md</b></a>에 있습니다. 스킬 내부 문서는 중국어로 쓰여 있지만, Claude가 읽고 여러분의 언어로 답합니다.

<details>
<summary><b>테스트한 것과 하지 않은 것</b></summary>
<br>

- Windows 11에서만 돌려 봤습니다. 외장 그래픽카드가 없는 컴퓨터에서 곡 전체를 처리하는 것, 랩 채보, 남녀 듀엣 분리는 아직 테스트하지 않았습니다.
- 후반 작업의 기준값은 모두 아직 확인하지 않은 가정이고, 자동 채보는 초안입니다.
- 브라우저에서 양식을 채우고 확인하는 기능은 실제 페이지에서 테스트했지만, 만들기 자동 클릭은 모의 페이지에서만 테스트했습니다. Suno 웹사이트가 바뀌면 스크립트도 고쳐야 할 수 있습니다.
- 브라우저 자동화가 Suno 약관에 맞는지는 분명하지 않습니다. 신경 쓰인다면 공식 MCP를 쓰거나, 완성된 카드를 직접 붙여넣어 주세요.

</details>

<br>

<p align="center">곡을 만들다 막히면 Issues에 글을 남기시거나 제 프로필 페이지에서 WeChat을 찾아 주세요. 한국어, 중국어, 영어 모두 괜찮습니다.</p>

<p align="center"><a href="https://github.com/j0912hq7-Labs/suno-producer/issues/new/choose"><picture><source media="(prefers-color-scheme: dark)" srcset="readme/go-issue-ko-dark.svg"><img height="40" src="readme/go-issue-ko-light.svg" alt="의견 남기기"></picture></a>&nbsp;&nbsp;<a href="https://j0912hq7-labs.github.io/j0912hq7-Labs/ko.html#contact"><picture><source media="(prefers-color-scheme: dark)" srcset="readme/go-me-ko-dark.svg"><img height="40" src="readme/go-me-ko-light.svg" alt="제 프로필 페이지"></picture></a></p>

<br>

## 저작권과 라이선스

[MIT 라이선스](LICENSE)는 j0912hq7-Labs가 저작권을 보유하고 별도로 허가할 수 있는 창작물에만 적용됩니다. 제3자 자료에는 원래의 라이선스와 저작자 표시 조건이 그대로 적용됩니다. Suno로 생성한 곡의 권리는 이용 요금제와 Suno의 약관에 따릅니다. 자세한 내용은 [적용 범위 및 제3자 고지](NOTICE.md)를 참고하세요.

<p align="center"><sub>독립 프로젝트이며 Suno와 소속이나 제휴 관계가 없습니다. 화면 속 금속은 프로그램으로 계산한 것이고, 일곱 개의 파형은 실제 노래에서 가져왔습니다.</sub></p>

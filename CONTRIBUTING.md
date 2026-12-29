# 一起完善 / Contributing / 함께 만들기

[中文](#中文) · [English](#english) · [한국어](#한국어)

## 中文

写歌、预检、生成、母带这条主线已经用来做过真实的歌。**后期这一层是新的，希望和大家一起完善。** 重混、人声处理、伴奏升级、扒谱都能跑，自测也都过，但默认数值大多是待确认的假设，听过的歌还太少。

### 许可

[MIT 许可证](LICENSE) 仅适用于 j0912hq7-Labs 享有版权且可单独授权的原创部分。第三方内容沿用各自的原许可和署名要求。详见 [许可范围与第三方声明](NOTICE.md)。

- **欢迎 pull request。** 请只提交你有权提交的内容。对于你原创且可单独授权的贡献，由你本人按 MIT 授权。已有贡献保留原许可。使用他人的代码或资料时，请保留原许可和署名，并在 `NOTICE.md` 中登记来源和许可。
- 改动比较大，或者要加新功能，先[开 issue](https://github.com/j0912hq7-Labs/suno-producer/issues/new/choose) 说说想法，免得白做。
- **听感反馈、实测数字、报错和建议**同样需要，不会写代码也能帮上忙。

### 最需要的帮助，按用处排

1. **听。** 拿你自己的歌跑一遍后期，把原整曲和重混版放在一样响的位置比，说出选哪版、哪一秒不对。从一个 WAV 开始的完整步骤在 [INSTALL.md 第 5 节](INSTALL.md#own-song)，听完用“后期效果反馈”模板提 issue。不会写代码也能做。
2. **校准目标曲线。** `references/post/targets/*.yaml` 里每个曲风有一组响度和频段平衡的目标，现在都是推定值。你有某个曲风的成品，可以提供实测数据（只要数字，不要音频）。
3. **人声链。** 去齿音、压缩、修音在不同声线上的默认值；说唱、气声、合唱各需要什么。文件在 `references/post/chains/`。
4. **伴奏升级。** 哪些采样乐器换上去更真、哪些更假；新的 CC0 或 CC BY 采样库；起音对齐在快歌里准不准。文件在 `references/post/upgrade/`。
5. **扒谱。** 拿你知道标准答案的歌，对比 `sp.py notes` 的音符和拍点，告诉我们哪种乐器错得多。
6. **越南语歌词检查。** 现在没有自动的押韵和声调检查，`references/flow/rhyme-vi.md` 只是占位。
7. **macOS 和 Linux。** 安装器只有 Windows 版。

上面的 `references/` 都在 `.claude/skills/suno-producer/` 里。

### 改代码时

- 主环境只用 numpy、scipy、soundfile、pyloudnorm、PyYAML、soxr。要 torch 的工具放独立环境，由脚本用子进程调用。
- 改之前先跑一遍相关自测，改完再跑：`sp.py selftest`、`selftest-post`、`selftest-atoms`、`selftest-creative`、`selftest-upgrade`、`selftest-studio`、`selftest-mcp`、`selftest-ego`。新功能要带自测。
- 新文件要在 `references/file-roles.yaml` 登记，提交前跑 `sp.py roles --check --privacy --root .`。
- 数值写清来源：实测、官方、社区说法还是假设。没听过就写 `status: assumption`。
- 改了 `requirements.txt`，要重新生成 `requirements.lock.txt`，做法见[文末](#lock)。
- 不收：绕验证码、读取或导出 Cookie、非公开接口、去水印、下载器；艺人名进提示词；没有许可或许可不允许的文字、数据、采样。
- 不要提交歌曲、歌词、账号信息。

## English

The main path (writing, checks, generation, mastering) has been used on real songs. **The post-production layer is new, and we want to build it with you.** Remixing, vocal processing, instrument upgrade and transcription all run and pass their self-tests, but most default values are unconfirmed assumptions and too few songs have been listened to.

### Licence

The [MIT licence](LICENSE) applies only to original work that j0912hq7-Labs owns and can license separately. Third-party materials retain their original licences and attribution requirements. See [scope and third-party notices](NOTICE.md).

- **Pull requests are welcome.** Submit only material you have the right to contribute. You grant an MIT licence for the original contributions you own and can license separately. Existing contributions keep their original terms. Preserve third-party licences and credits, and record each source and licence in `NOTICE.md`.
- For larger changes or new features, please [open an issue](https://github.com/j0912hq7-Labs/suno-producer/issues/new/choose) first and tell us your idea, so nobody’s work goes to waste.
- **Listening feedback, measurements, bug reports and suggestions** help just as much. No code needed.

### What helps most, in order

1. **Listen.** Run the post-production on a song of your own, compare the original and the remix at the same loudness, and say which you prefer and at which second something is wrong. [Section 5 of INSTALL.en.md](INSTALL.en.md#own-song) has all the steps, starting from one WAV file. Then use the post-production feedback form. No code needed.
2. **Calibrate the targets.** `references/post/targets/*.yaml` holds a set of loudness and band-balance targets per genre, all estimated. Measured numbers from finished songs are welcome (numbers only, no audio).
3. **Vocal chains.** Defaults for de-essing, compression and tuning on different voices, and what rap, breathy singing and choirs each need. The files are in `references/post/chains/`.
4. **Instrument upgrade.** Which sampled instruments sound more real and which sound worse, new CC0 or CC BY sample libraries, and whether onset alignment holds up in fast songs. The files are in `references/post/upgrade/`.
5. **Transcription.** Compare the notes and beats from `sp.py notes` with songs whose notes you know, and tell us which instruments go wrong most often.
6. **Vietnamese lyric checks.** There is no automatic rhyme or tone check yet; `references/flow/rhyme-vi.md` is only a placeholder.
7. **macOS and Linux.** The installer is Windows only.

All `references/` paths above are inside `.claude/skills/suno-producer/`.

### When you change code

- Keep the main environment to numpy, scipy, soundfile, pyloudnorm, PyYAML and soxr. Tools that need torch go into their own environment and are called as a subprocess.
- Run the related self-tests before and after: `sp.py selftest`, `selftest-post`, `selftest-atoms`, `selftest-creative`, `selftest-upgrade`, `selftest-studio`, `selftest-mcp`, `selftest-ego`. New features need a self-test.
- Register new files in `references/file-roles.yaml` and run `sp.py roles --check --privacy --root .` before you submit.
- Say where every number comes from: measured, official, community or assumed. If nobody has listened to it, write `status: assumption`.
- After changing `requirements.txt`, regenerate `requirements.lock.txt`; see [the end of this page](#lock).
- Not accepted: CAPTCHA bypass, reading or exporting cookies, private APIs, watermark removal, downloaders; artist names in prompts; text, data or samples with no licence or a licence that does not allow reuse.
- Do not commit songs, lyrics or account data.

## 한국어

작사, 검사, 생성, 마스터링으로 이어지는 기본 흐름은 실제 곡 작업에 써 왔습니다. **후반 작업 레이어는 새로 만든 부분이라 여러분과 함께 다듬고 싶습니다.** 리믹스, 보컬 처리, 반주 업그레이드, 채보 모두 실행되고 자체 테스트도 통과하지만, 기본값 대부분은 아직 확인하지 않은 가정이고 직접 들어 본 곡이 너무 적습니다.

### 라이선스

[MIT 라이선스](LICENSE)는 j0912hq7-Labs가 저작권을 보유하고 별도로 허가할 수 있는 창작물에만 적용됩니다. 제3자 자료에는 원래의 라이선스와 저작자 표시 조건이 그대로 적용됩니다. 자세한 내용은 [적용 범위 및 제3자 고지](NOTICE.md)를 참고하세요.

- **Pull request를 환영합니다.** 제출할 권리가 있는 자료만 올려 주세요. 기여자가 저작권을 보유하고 별도로 허가할 수 있는 창작 부분은 기여자 본인이 MIT 라이선스로 제공합니다. 기존 기여물에는 원래의 라이선스가 유지됩니다. 제3자의 코드나 자료는 원래의 라이선스와 저작자 표시를 보존하고 출처와 라이선스를 `NOTICE.md`에 적어 주세요.
- 변경이 크거나 새 기능을 넣고 싶다면 먼저 [이슈를 열어](https://github.com/j0912hq7-Labs/suno-producer/issues/new/choose) 생각을 알려 주세요. 헛수고를 막기 위해서입니다.
- **들어 본 느낌, 측정 수치, 오류 제보, 제안**도 똑같이 도움이 됩니다. 코드를 몰라도 됩니다.

### 가장 도움이 되는 일 (순서대로)

1. **듣기.** 본인 곡으로 후반 작업을 한 번 돌리고, 원곡과 리믹스를 같은 음량으로 비교해 어느 쪽이 나은지, 몇 초가 이상한지 알려 주세요. WAV 하나로 시작하는 전체 순서는 [INSTALL.ko.md 5절](INSTALL.ko.md#own-song)에 있습니다. 다 들었으면 “후반 작업 피드백” 양식으로 이슈를 올려 주세요. 코드를 몰라도 됩니다.
2. **목표값 보정.** `references/post/targets/*.yaml`에 장르마다 음량과 대역 균형 목표가 한 벌씩 있는데, 지금은 모두 추정값입니다. 완성곡을 측정한 수치를 알려 주세요(숫자만, 음원은 필요 없습니다).
3. **보컬 체인.** 목소리에 따른 디에싱, 컴프레션, 튠의 기본값, 그리고 랩, 숨소리 섞인 창법, 합창에 각각 무엇이 필요한지. 파일은 `references/post/chains/`에 있습니다.
4. **반주 업그레이드.** 어떤 샘플 악기가 더 진짜 같고 어떤 것이 어색한지, 새로운 CC0나 CC BY 샘플 라이브러리, 빠른 곡에서도 시작점 정렬이 맞는지. 파일은 `references/post/upgrade/`에 있습니다.
5. **채보.** 정답을 아는 곡으로 `sp.py notes`의 음과 박자를 비교하고, 어떤 악기가 자주 틀리는지 알려 주세요.
6. **베트남어 가사 검사.** 자동 압운·성조 검사가 아직 없습니다. `references/flow/rhyme-vi.md`는 자리만 잡아 둔 파일입니다.
7. **macOS와 Linux.** 설치 프로그램은 Windows용만 있습니다.

위의 `references/`는 모두 `.claude/skills/suno-producer/` 안에 있습니다.

### 코드를 바꿀 때

- 기본 환경에는 numpy, scipy, soundfile, pyloudnorm, PyYAML, soxr만 씁니다. torch가 필요한 도구는 별도 환경에 두고 스크립트가 하위 프로세스로 호출합니다.
- 관련 자체 테스트를 고치기 전과 후에 모두 실행합니다: `sp.py selftest`, `selftest-post`, `selftest-atoms`, `selftest-creative`, `selftest-upgrade`, `selftest-studio`, `selftest-mcp`, `selftest-ego`. 새 기능에는 자체 테스트를 함께 추가해 주세요.
- 새 파일은 `references/file-roles.yaml`에 등록하고, 제출하기 전에 `sp.py roles --check --privacy --root .`를 실행합니다.
- 모든 수치의 출처를 적어 주세요: 측정, 공식, 커뮤니티, 가정. 들어 본 사람이 없으면 `status: assumption`이라고 씁니다.
- `requirements.txt`를 바꿨다면 `requirements.lock.txt`를 다시 만드세요. 방법은 [이 문서 끝](#lock)에 있습니다.
- 받지 않는 것: CAPTCHA 우회, 쿠키 읽기나 내보내기, 비공개 API, 워터마크 제거, 다운로더, 프롬프트 속 아티스트 이름, 라이선스가 없거나 재사용이 허용되지 않는 글, 데이터, 샘플.
- 곡, 가사, 계정 정보는 커밋하지 마세요.

<a id="lock"></a>

## requirements.lock.txt

在 Windows x64、Python 3.12 上，仓库根目录，用 `.venv` 里的 Python。/ On Windows x64 with Python 3.12, in the repository root, using the Python in `.venv`. / Windows x64, Python 3.12, 저장소 최상위 폴더에서 `.venv`의 Python으로 실행합니다.

```powershell
function Get-Lock {
    & ".venv\Scripts\python.exe" -m pip install --dry-run --ignore-installed --no-cache-dir --only-binary=:all: --index-url https://pypi.org/simple --quiet --disable-pip-version-check --report lock.json @args
    (Get-Content lock.json -Raw -Encoding UTF8 | ConvertFrom-Json).install |
        ForEach-Object { "$($_.metadata.name)==$($_.metadata.version) --hash=sha256:$($_.download_info.archive_info.hashes.sha256)" } | Sort-Object
    Remove-Item lock.json
}
Get-Lock numpy==2.5.4 scipy==1.18.1 soundfile==0.14.0 pyloudnorm==0.2.0 PyYAML==6.0.3
Get-Lock -r .claude\skills\suno-producer\requirements.txt
```

- **中文**：第一次的输出放进 `# [required]` 组（版本号照 `requirements.txt` 里“必需”的写）。第二次多出来的行里，`soxr` 放 `# [recommended]`，其余放 `# [optional]`。组名那三行不要改，`install.ps1` 按它们分组。间接依赖会取当天最新的版本，所以改完要跑一次 `.\install.cmd -Yes`，自测过了再提交。
- **English**: put the output of the first call into the `# [required]` group (use the versions listed as required in `requirements.txt`). Of the lines that only the second call prints, `soxr` goes into `# [recommended]` and the rest into `# [optional]`. Do not change the three group lines; `install.ps1` reads them. Indirect packages come out at their newest version of the day, so run `.\install.cmd -Yes` and commit only after the self-test passes.
- **한국어**: 첫 번째 출력은 `# [required]` 그룹에 넣습니다(버전은 `requirements.txt`의 필수 항목을 따릅니다). 두 번째 출력에만 있는 줄 가운데 `soxr`는 `# [recommended]`에, 나머지는 `# [optional]`에 넣습니다. 그룹 이름 세 줄은 `install.ps1`이 읽으므로 바꾸지 마세요. 간접 패키지는 그날의 최신 버전으로 잡히니, `.\install.cmd -Yes`를 실행해 자체 테스트가 통과한 다음 커밋하세요.

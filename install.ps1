# suno-producer installer / 安装脚本 / 설치 스크립트
# Windows 10 / 11 x64. Works with Windows PowerShell 5.1 and PowerShell 7.
#
#   install.cmd                  安装，每次下载前先问 / install, asks before every download / 설치, 내려받기 전에 매번 묻기
#   install.cmd -NoDownload      只检查：不下载、不新建、不删、不改名；退出码 0 = 齐全，1 = 有缺
#                                check only: downloads, creates, deletes and renames nothing; exit code 0 = complete, 1 = something missing
#                                검사만: 내려받기, 만들기, 지우기, 이름 바꾸기 없음. 종료 코드 0 = 모두 있음, 1 = 빠진 것 있음
#   install.cmd -Yes             不再逐项问，全部同意 / agree to everything / 모두 동의
#   install.cmd -SkipSelftest    不跑自测 / skip the self-test / 자체 테스트 건너뛰기
#   install.cmd -Lang zh|en|ko   界面语言，不写就跟系统 / language, follows Windows by default / 언어, 기본은 Windows 언어
#   install.cmd -Python <path>   指定 64 位 Python 3.12 的 python.exe / which 64-bit Python 3.12 to use / 사용할 64비트 Python 3.12
#
# 安装的东西只放在这个文件夹：.venv\、tools\python\、tools\ffmpeg\。下载用 tools\_download-<时间>\，每次新建，用完只删自己建的这一个。
# 原来的 .venv、tools\python、tools\ffmpeg 用不了时改名让开（.venv-old-<时间>、tools\*.old-<时间>），不删。
# 不改系统 PATH，不写注册表，不要管理员权限。
# ffmpeg 和便携 Python 核对写死的 SHA-256；Python 依赖按 requirements.lock.txt 逐个核对。对不上就停。
[CmdletBinding()]
param(
    [switch]$Yes,
    [switch]$NoDownload,
    [switch]$SkipSelftest,
    [string]$Python = '',
    [ValidateSet('zh', 'en', 'ko')][string]$Lang
)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$PSNativeCommandUseErrorActionPreference = $false
try { [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false } catch { }
try { [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12 } catch { }
$env:PYTHONUTF8 = '1'
$env:PYTHONIOENCODING = 'utf-8'
$env:PYTHONNOUSERSITE = '1'
$env:PIP_DISABLE_PIP_VERSION_CHECK = '1'
$env:PIP_USER = '0'
$env:PYTHONHOME = $null
$env:PYTHONPATH = $null

$Root = $PSScriptRoot
$Skill = Join-Path $Root '.claude\skills\suno-producer'
$Sp = Join-Path $Skill 'scripts\sp.py'
$Req = Join-Path $Skill 'requirements.txt'
$Lock = Join-Path $Skill 'requirements.lock.txt'
$Venv = Join-Path $Root '.venv'
$VenvPy = Join-Path $Venv 'Scripts\python.exe'
$Tools = Join-Path $Root 'tools'
$FfDir = Join-Path $Tools 'ffmpeg'
$Stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$env:SUNO_ROOT = $Root

# ------------------------------------------------------------------------------------------------ 文字表
# 每条三种语言，顺序是中文、英文、韩文。{0} {1} 是填空。
function Get-UiLanguage {
    $name = [Globalization.CultureInfo]::CurrentUICulture.TwoLetterISOLanguageName
    if (@('zh', 'ko') -contains $name) { return $name }
    # 代码页显示不了中文、韩文时（例如 chcp 65001 或 437），Windows PowerShell 会把界面语言报成英文，所以再看一眼系统设置
    foreach ($q in @('HKCU:\Control Panel\Desktop', 'PreferredUILanguages'), @('HKCU:\Control Panel\Desktop\MuiCached', 'MachinePreferredUILanguages')) {
        try { $v = @((Get-Item -LiteralPath $q[0] -ErrorAction Stop).GetValue($q[1])) } catch { continue }
        if ($v.Count -and $v[0]) {
            if ("$($v[0])" -match '^(zh|ko)\b') { return $Matches[1] }
            return 'en'
        }
    }
    return 'en'
}
$UiLang = $(if ($Lang) { $Lang } else { Get-UiLanguage })
$LangIndex = @{ zh = 0; en = 1; ko = 2 }[$UiLang]
$Guide = @('INSTALL.md', 'INSTALL.en.md', 'INSTALL.ko.md')[$LangIndex]

$Text = @{
    title        = 'suno-producer 安装',
                   'suno-producer installer',
                   'suno-producer 설치'
    titleCheck   = 'suno-producer 检查（只看，不下载、不新建、不删、不改名）',
                   'suno-producer check (looks only: downloads, creates, deletes and renames nothing)',
                   'suno-producer 검사 (확인만 합니다. 내려받기, 만들기, 지우기, 이름 바꾸기는 하지 않습니다)'
    folder       = '文件夹：{0}',
                   'Folder: {0}',
                   '폴더: {0}'
    only64       = '只支持 64 位的 Windows 10 / 11。',
                   'Only 64-bit Windows 10 / 11 is supported.',
                   '64비트 Windows 10 / 11만 지원합니다.'
    arm          = '这台是 ARM64 电脑，没有测过。下面按 x64 版安装，由 Windows 模拟运行。',
                   'This is an ARM64 computer, which has not been tested. The x64 versions are installed and run under Windows emulation.',
                   'ARM64 컴퓨터에서는 테스트하지 않았습니다. x64 버전을 설치하고 Windows 에뮬레이션으로 실행합니다.'
    noRepo       = '找不到 {0}。请把整个仓库解压出来，在里面运行，不要只拷出 install.cmd。',
                   'Cannot find {0}. Unpack the whole repository and run install.cmd inside it; the file does not work on its own.',
                   '{0} 파일을 찾을 수 없습니다. 저장소 전체를 압축 해제한 뒤 그 안에서 실행하세요. install.cmd만 따로 복사하면 동작하지 않습니다.'
    lockMismatch = 'requirements.txt 和 requirements.lock.txt 对不上：{0}。仓库里的文件可能没下载全，重新下载一次。',
                   'requirements.txt and requirements.lock.txt do not agree on: {0}. The download may be incomplete; get the repository again.',
                   'requirements.txt와 requirements.lock.txt가 서로 맞지 않습니다: {0}. 저장소가 덜 받아졌을 수 있으니 다시 내려받으세요.'
    longPath     = '这个文件夹的路径有 {0} 个字符，偏长，依赖里的深层文件可能写不进去。装到一半报“找不到路径”的话，把文件夹挪浅一点，例如 D:\suno-producer。',
                   'The path of this folder is {0} characters long, which may be too much for some deeply nested files. If packages fail with "No such file or directory", move the folder somewhere shorter, for example D:\suno-producer.',
                   '이 폴더의 경로가 {0}자로 길어서 깊은 곳의 파일이 써지지 않을 수 있습니다. 설치 중 "No such file or directory" 오류가 나면 D:\suno-producer처럼 짧은 위치로 옮기세요.'

    askYes       = '{0}  → 已用 -Yes 同意',
                   '{0}  -> agreed by -Yes',
                   '{0}  → -Yes로 동의함'
    askNoInput   = '{0}  → 没有键盘输入，按“不同意”处理（要全部同意请加 -Yes）',
                   '{0}  -> no keyboard input, taken as "no" (add -Yes to agree to everything)',
                   '{0}  → 키보드 입력이 없어 "아니요"로 처리합니다 (모두 동의하려면 -Yes)'

    step1        = '1/5 Python 3.12', '1/5 Python 3.12', '1/5 Python 3.12'
    pyBadArg     = '-Python 指定的 {0} 不是能用的 64 位 Python 3.12，改为自己找。',
                   '{0}, given with -Python, is not a working 64-bit Python 3.12. Looking for another one.',
                   '-Python으로 지정한 {0} 파일은 사용할 수 있는 64비트 Python 3.12가 아닙니다. 다른 것을 찾습니다.'
    venvOk       = '.venv 已经在了，直接用它',
                   '.venv is already there and works',
                   '.venv가 이미 있고 정상입니다'
    pyNone       = '没找到 64 位的 Python 3.12。3.11、3.13 不行：依赖锁定的是 3.12 的版本。',
                   'No 64-bit Python 3.12 was found. 3.11 and 3.13 will not do: the packages are locked for 3.12.',
                   '64비트 Python 3.12를 찾지 못했습니다. 패키지가 3.12용으로 고정되어 있어 3.11이나 3.13은 쓸 수 없습니다.'
    pyStop       = '没有 Python 3.12。也可以自己从 https://www.python.org/downloads/windows/ 装 3.12.10 的 64 位版（不用勾“Add to PATH”），再重跑 install.cmd。',
                   'There is no Python 3.12. You can also install the 64-bit 3.12.10 yourself from https://www.python.org/downloads/windows/ ("Add to PATH" is not needed) and run install.cmd again.',
                   'Python 3.12가 없습니다. https://www.python.org/downloads/windows/ 에서 3.12.10 64비트 버전을 직접 설치한 뒤("Add to PATH"는 필요 없음) install.cmd를 다시 실행해도 됩니다.'
    pyBroken     = '解压出来的 Python 跑不起来：{0}。可能被 Windows 智能应用控制或杀毒软件拦了。',
                   'The unpacked Python does not start: {0}. Smart App Control or antivirus software may be blocking it.',
                   '압축을 푼 Python이 실행되지 않습니다: {0}. Windows 스마트 앱 컨트롤이나 백신이 막았을 수 있습니다.'
    pyUse        = '用 {0}', 'Using {0}', '사용: {0}'
    venvBroken   = '.venv 在，但里面不是能用的 64 位 Python 3.12。多半是整个文件夹从别处拷来的。',
                   '.venv exists, but it does not hold a working 64-bit Python 3.12. Usually that means the folder was copied from somewhere else.',
                   '.venv가 있지만 사용할 수 있는 64비트 Python 3.12가 아닙니다. 폴더를 다른 곳에서 복사해 온 경우가 많습니다.'
    venvAsk      = '把它改名成 {0} 留着，再建一个新的，可以吗？',
                   'Rename it to {0}, keep it, and build a new one?',
                   '이름을 {0}(으)로 바꿔 남겨 두고 새로 만들까요?'
    venvKept     = '原来的 .venv 没有动。要重建时再跑一次 install.cmd。',
                   'The old .venv was left alone. Run install.cmd again when you want it rebuilt.',
                   '기존 .venv는 그대로 두었습니다. 다시 만들려면 install.cmd를 한 번 더 실행하세요.'
    venvFail     = '建不出 .venv。', 'Could not create .venv.', '.venv를 만들지 못했습니다.'
    venvMade     = '.venv 建好了', '.venv created', '.venv를 만들었습니다'
    ckNoVenv     = '还没有 .venv。安装时会用 {0} 来建。',
                   'There is no .venv yet. The installer would build it with {0}.',
                   '.venv가 아직 없습니다. 설치할 때 이 Python으로 만듭니다: {0}'
    ckNoVenvNoPy = '还没有 .venv，也没找到 64 位的 Python 3.12。安装时会先问你要不要下载：{0}',
                   'There is no .venv yet and no 64-bit Python 3.12. The installer would first ask to download: {0}',
                   '.venv도 64비트 Python 3.12도 아직 없습니다. 설치할 때 먼저 물어보고 내려받습니다: {0}'

    moved        = '原来的 {0} 用不了，改名成 {1} 留着。确认没用了可以自己删。',
                   'The existing {0} does not work. It was renamed to {1}; delete it yourself once you are sure you do not need it.',
                   '기존 {0} 폴더는 쓸 수 없어 {1}(으)로 이름을 바꿔 두었습니다. 필요 없다고 확인되면 직접 지우세요.'
    moveFail     = '{0} 改不了名，可能有程序正在用它。关掉 Claude Code 和其他用到它的程序，再重跑 install.cmd。（{1}）',
                   'Could not rename {0}; a program may be using it. Close Claude Code and anything else that uses it, then run install.cmd again. ({1})',
                   '{0} 폴더의 이름을 바꾸지 못했습니다. 사용 중인 프로그램이 있을 수 있으니 Claude Code와 관련 프로그램을 닫고 install.cmd를 다시 실행하세요. ({1})'

    dlName       = '需要下载：{0}', 'To download: {0}', '내려받을 것: {0}'
    dlFrom       = '来源：{0}', 'Source: {0}', '출처: {0}'
    dlSize       = '大小：{0:N0} MB（{1:N0} 字节）', 'Size: {0:N0} MB ({1:N0} bytes)', '크기: {0:N0} MB ({1:N0}바이트)'
    dlWhy        = '用途：{0}', 'Used for: {0}', '용도: {0}'
    dlAsk        = '同意下载吗？', 'Download it?', '내려받을까요?'
    dlBusy       = '正在下载……', 'Downloading...', '내려받는 중...'
    dlFail       = '下载失败：{0}。检查网络或代理后重跑 install.cmd，已经装好的部分会跳过。',
                   'The download failed: {0}. Check your network or proxy and run install.cmd again; finished parts are skipped.',
                   '내려받지 못했습니다: {0}. 네트워크나 프록시를 확인하고 install.cmd를 다시 실행하세요. 끝난 부분은 건너뜁니다.'
    dlHash       = "下载的文件和清单里的 SHA-256 不一致，没有用它。`n   应该是 {0}`n   实际是 {1}`n   多半是网络或代理改动了文件。换个网络重跑；还是这样就提 issue。",
                   "The file does not match the listed SHA-256 and was not used.`n   expected {0}`n   got      {1}`n   A network or proxy has probably altered it. Try another network; if it happens again, open an issue.",
                   "받은 파일의 SHA-256이 목록과 달라 사용하지 않았습니다.`n   기준 {0}`n   실제 {1}`n   네트워크나 프록시가 파일을 바꿨을 가능성이 큽니다. 다른 네트워크에서 다시 실행하고, 계속 같으면 이슈를 남겨 주세요."
    dlHashOk     = 'SHA-256 核对一致', 'SHA-256 matches', 'SHA-256 확인됨'

    pyName       = 'Python 3.12.10 便携版（Python Software Foundation 发布在 nuget.org）',
                   'Python 3.12.10, portable (published on nuget.org by the Python Software Foundation)',
                   'Python 3.12.10 휴대용 (Python Software Foundation이 nuget.org에 배포)'
    pyWhy        = '跑所有脚本；放在 tools\python\，不影响电脑上别的 Python',
                   'running every script; goes into tools\python\ and leaves other Pythons alone',
                   '모든 스크립트 실행. tools\python\에 두며 다른 Python에는 영향이 없습니다'
    ffName       = 'FFmpeg 9.0.2 essentials（gyan.dev 构建，ffmpeg.org 官网列出的 Windows 版本，GPL v3）',
                   'FFmpeg 9.0.2 essentials (built by gyan.dev, a Windows build linked from ffmpeg.org, GPL v3)',
                   'FFmpeg 9.0.2 essentials (gyan.dev 빌드, ffmpeg.org가 안내하는 Windows 버전, GPL v3)'
    ffWhy        = '量响度和真峰值、转格式、变速变调、编码 MP3；放在 tools\ffmpeg\',
                   'measuring loudness and true peak, converting formats, time-stretching, MP3 encoding; goes into tools\ffmpeg\',
                   '음량과 트루 피크 측정, 포맷 변환, 속도와 음정 변경, MP3 인코딩. tools\ffmpeg\에 둡니다'

    step2        = '2/5 Python 依赖（来源 https://pypi.org ，版本和哈希锁在 requirements.lock.txt）',
                   '2/5 Python packages (from https://pypi.org, versions and hashes locked in requirements.lock.txt)',
                   '2/5 Python 패키지 (출처 https://pypi.org, 버전과 해시는 requirements.lock.txt에 고정)'
    gReq         = '必需', 'Required', '필수'
    gRec         = '推荐', 'Recommended', '권장'
    gOpt         = '可选', 'Optional', '선택'
    gReqWhy      = '没有它们什么都跑不起来', 'nothing runs without them', '없으면 아무것도 실행되지 않습니다'
    gRecWhy      = '高质量重采样；没有时自动改用 scipy', 'high-quality resampling; scipy is used when it is missing', '고품질 리샘플링. 없으면 scipy를 씁니다'
    gOptWhy      = '按参考曲做母带、歌词转写（转写模型另外下载，见 {0}）',
                   'mastering towards a reference song, lyric transcription (the model is a separate download, see {0})',
                   '참고곡에 맞춘 마스터링, 가사 전사 (전사 모델은 따로 받습니다. {0} 참고)'
    gHave        = '{0}：已经装好（{1}）', '{0}: already installed ({1})', '{0}: 이미 설치됨 ({1})'
    gNeed        = '{0}：{1}。连同间接依赖共 {2} 个包，约 {3} MB',
                   '{0}: {1}. Packages to install, dependencies included: {2}, about {3} MB',
                   '{0}: {1}. 의존 패키지까지 {2}개, 약 {3} MB'
    gMissing     = '{0}：没装（{1}）', '{0}: not installed ({1})', '{0}: 설치되지 않음 ({1})'
    gAsk         = '同意从 PyPI 下载并安装吗？', 'Download and install from PyPI?', 'PyPI에서 받아 설치할까요?'
    gDone        = '{0}：装好了，哈希逐个核对过', '{0}: installed, every hash checked', '{0}: 설치 완료, 해시를 모두 확인했습니다'
    gHash        = '{0}：下载到的文件和 requirements.lock.txt 里的 SHA-256 不一致，这一组一个包都没装。多半是网络、代理或镜像改动了文件。换个网络重跑；还是这样就提 issue。',
                   '{0}: a downloaded file does not match its SHA-256 in requirements.lock.txt, so nothing of this group was installed. A network, proxy or mirror has probably altered it. Try another network; if it happens again, open an issue.',
                   '{0}: 받은 파일이 requirements.lock.txt의 SHA-256과 달라 이 그룹은 하나도 설치하지 않았습니다. 네트워크, 프록시, 미러가 파일을 바꿨을 가능성이 큽니다. 다른 네트워크에서 다시 실행하고, 계속 같으면 이슈를 남겨 주세요.'
    gReqNo       = '必需的包没装，后面的步骤都跑不了。',
                   'The required packages were not installed, so the remaining steps cannot run.',
                   '필수 패키지를 설치하지 않아 나머지 단계를 진행할 수 없습니다.'
    gReqFail     = '必需的包没装上（pip 返回 {0}）。检查网络后重跑 install.cmd。',
                   'The required packages could not be installed (pip returned {0}). Check your network and run install.cmd again.',
                   '필수 패키지를 설치하지 못했습니다 (pip 반환값 {0}). 네트워크를 확인하고 install.cmd를 다시 실행하세요.'
    gFail        = '{0}：没装上（pip 返回 {1}），主流程不受影响',
                   '{0}: could not be installed (pip returned {1}); the main path still works',
                   '{0}: 설치하지 못했습니다 (pip 반환값 {1}). 기본 흐름에는 영향이 없습니다'
    pReq         = '没装必需的 Python 包：{0}', 'Required Python packages are not installed: {0}', '필수 Python 패키지가 설치되지 않음: {0}'
    pRec         = '没有 soxr：重采样改用 scipy', 'No soxr: resampling falls back to scipy', 'soxr 없음: 리샘플링에 scipy를 씁니다'
    pOpt         = '没有 matchering 和 faster-whisper：不能按参考曲做母带，不能转写歌词',
                   'No matchering and faster-whisper: no mastering towards a reference song, no lyric transcription',
                   'matchering, faster-whisper 없음: 참고곡에 맞춘 마스터링과 가사 전사를 쓸 수 없습니다'

    step3        = '3/5 FFmpeg', '3/5 FFmpeg', '3/5 FFmpeg'
    ffBad        = 'tools\ffmpeg 里的 ffmpeg 或 ffprobe 跑不起来',
                   'ffmpeg or ffprobe in tools\ffmpeg does not run',
                   'tools\ffmpeg의 ffmpeg 또는 ffprobe가 실행되지 않습니다'
    ffNone       = '没找到能用的 ffmpeg 和 ffprobe。', 'No working ffmpeg and ffprobe were found.', '사용할 수 있는 ffmpeg와 ffprobe를 찾지 못했습니다.'
    ffLayout     = 'ffmpeg 解压出来的内容不对，或者被拦住跑不起来。tools\ffmpeg 没有动。',
                   'The unpacked ffmpeg is not what was expected, or it is blocked from running. tools\ffmpeg was not touched.',
                   '압축을 푼 ffmpeg의 내용이 올바르지 않거나 실행이 차단되었습니다. tools\ffmpeg는 건드리지 않았습니다.'
    ffDone       = '装到 {0}', 'Installed to {0}', '설치 위치: {0}'
    pFf          = '没有能用的 ffmpeg，量响度、母带、导出都做不了。重跑 install.cmd 同意下载，或者自己从 https://www.gyan.dev/ffmpeg/builds/ 下载，把 ffmpeg.exe 和 ffprobe.exe 放进 tools\ffmpeg\bin\',
                   'No working ffmpeg, so measuring, mastering and export will not work. Run install.cmd again and agree to the download, or get it from https://www.gyan.dev/ffmpeg/builds/ and put ffmpeg.exe and ffprobe.exe into tools\ffmpeg\bin\',
                   '사용할 수 있는 ffmpeg가 없어 음량 측정, 마스터링, 내보내기를 할 수 없습니다. install.cmd를 다시 실행해 내려받기에 동의하거나, https://www.gyan.dev/ffmpeg/builds/ 에서 받아 ffmpeg.exe와 ffprobe.exe를 tools\ffmpeg\bin\에 넣으세요'

    step4        = '4/5 检查环境（sp.py env）',
                   '4/5 Environment check (sp.py env; the report is in Chinese, the tags in brackets are English)',
                   '4/5 환경 검사 (sp.py env. 보고서는 중국어이고 대괄호 안 표시는 영어입니다)'
    step4Check   = '4/5 必需的包能不能导入', '4/5 Do the required packages load', '4/5 필수 패키지를 불러올 수 있는지'
    envOk        = '环境检查通过', 'Environment check passed', '환경 검사 통과'
    pEnv         = '环境检查没过（返回 {0}）：看上面标着 [MISSING]、[BLOCKED]、[BROKEN] 的那几行',
                   'The environment check failed (returned {0}): see the lines marked [MISSING], [BLOCKED] or [BROKEN] above',
                   '환경 검사 실패 (반환값 {0}): 위에서 [MISSING], [BLOCKED], [BROKEN]이 붙은 줄을 보세요'
    importOk     = '都能导入', 'All of them load', '모두 불러올 수 있습니다'
    pImport      = '必需的包装了，但导入失败：{0}', 'A required package is installed but does not load: {0}', '필수 패키지가 설치되어 있지만 불러오지 못함: {0}'
    ckSkip       = '前面缺着，这一步没法查', 'Not checked, because something above is missing', '위에서 빠진 것이 있어 확인할 수 없습니다'

    step5        = '5/5 自测（sp.py selftest，约 1–2 分钟，用合成的声音，不联网、不碰 Suno）',
                   '5/5 Self-test (sp.py selftest, about 1-2 minutes, synthetic sound, no network, no Suno; its output is in Chinese)',
                   '5/5 자체 테스트 (sp.py selftest, 약 1~2분. 합성음만 쓰며 네트워크와 Suno는 사용하지 않습니다. 출력은 중국어입니다)'
    step5Skip    = '5/5 自测', '5/5 Self-test', '5/5 자체 테스트'
    testSkipped  = '加了 -SkipSelftest，没跑', 'Skipped because of -SkipSelftest', '-SkipSelftest로 건너뛰었습니다'
    testCheck    = '只检查时不跑', 'Not run in check mode', '검사만 할 때는 실행하지 않습니다'
    testLater    = '前面的问题解决以后再跑', 'Runs once the problems above are fixed', '위의 문제를 해결한 뒤에 실행합니다'
    testOkNoM    = '自测通过。有 {0} 项要用到 matchering，没装它所以没跑成，别的功能不受影响',
                   'Self-test passed. {0} checks need matchering, which is not installed; nothing else is affected',
                   '자체 테스트 통과. {0}개 항목은 matchering이 필요한데 설치되어 있지 않아 실행되지 않았습니다. 다른 기능에는 영향이 없습니다'
    pTestM       = '自测里只有按参考曲做母带（Matchering）的 {0} 项没过，其余都过了：这个功能用不了',
                   'Only the {0} self-tests for mastering to a reference song (Matchering) failed and the rest passed: that feature does not work',
                   '자체 테스트에서 참고곡에 맞춘 마스터링(Matchering) {0}개 항목만 실패하고 나머지는 통과했습니다. 이 기능은 쓸 수 없습니다'
    testOk       = '自测通过', 'Self-test passed', '자체 테스트 통과'
    pTest        = '自测没过（返回 {0}）：看上面标着 FAIL 的几行，提 issue 时把它们贴上',
                   'The self-test failed (returned {0}): see the FAIL lines above and paste them into an issue',
                   '자체 테스트 실패 (반환값 {0}): 위의 FAIL 줄을 확인하고 이슈에 붙여 주세요'

    endGood      = '全部装好。', 'Everything is installed.', '모두 설치했습니다.'
    endOpt       = '能用了，只是缺这几样可选的：', 'Ready to use. These optional parts are missing:', '사용할 수 있습니다. 다음 선택 항목만 빠졌습니다:'
    endBad       = '还不能用，必需的东西没装好。先解决这几样：',
                   'Not ready yet: something required is missing. Fix this first:',
                   '아직 사용할 수 없습니다. 필수 항목이 빠졌으니 먼저 해결하세요:'
    endAlso      = '另外还缺（可选，不急）：', 'Also missing (optional, no hurry):', '그 밖에 빠진 것 (선택 항목이라 급하지 않음):'
    ckGood       = '齐全，什么都不缺。', 'Complete, nothing is missing.', '모두 갖춰져 있습니다.'
    ckRun        = '要补上，在这个文件夹里运行：', 'To add what is missing, run this in the folder:', '빠진 것을 채우려면 이 폴더에서 실행하세요:'
    next         = '下一步：在这个文件夹里打开 Claude Code，说“做一首歌，先给我看方案和歌词，暂时不要花积分”。',
                   'Next: open Claude Code in this folder and say "make a song, but show me the plan and lyrics first and don''t spend credits yet".',
                   '다음: 이 폴더에서 Claude Code를 열고 "노래 만들어 줘. 기획과 가사부터 보여 주고 크레딧은 아직 쓰지 마"라고 말하세요.'
    nextMore     = '第一次怎么做、怎么连上 Suno、分离和转写要另装什么，看 {0}。',
                   'Your first song, connecting Suno, and the extra tools for separation and transcription: see {0}.',
                   '첫 곡 만들기, Suno 연결, 분리와 전사에 필요한 추가 도구는 {0}를 보세요.'
    stop         = '安装停在这里：{0}', 'The installer stopped here: {0}', '설치가 여기서 멈췄습니다: {0}'
    stopCheck    = '检查停在这里：{0}', 'The check stopped here: {0}', '검사가 여기서 멈췄습니다: {0}'
    diag         = '想看清楚缺什么，在这个文件夹里打开 PowerShell，复制这一行运行：',
                   'To see exactly what is missing, open PowerShell in this folder and run this line:',
                   '무엇이 빠졌는지 자세히 보려면 이 폴더에서 PowerShell을 열고 이 줄을 실행하세요:'
    again        = '解决以后重跑 install.cmd，装好的部分会跳过。',
                   'Then run install.cmd again; finished parts are skipped.',
                   '해결한 뒤 install.cmd를 다시 실행하세요. 끝난 부분은 건너뜁니다.'
    unexpected   = '没料到的错误：{0}（install.ps1 第 {1} 行）',
                   'Unexpected error: {0} (install.ps1, line {1})',
                   '예상하지 못한 오류: {0} (install.ps1 {1}번째 줄)'
}

function T([string]$Key) {
    $s = $Text[$Key][$LangIndex]
    if ($args.Count) { return ($s -f $args) }
    return $s
}

# ------------------------------------------------------------------------------------------------ 下载清单
# 地址、字节数、SHA-256 都写死。官方换了版本时这里不会自动跟着变，核对不上就停。
$PyPkg = @{
    Name = 'pyName'; Why = 'pyWhy'
    Url = 'https://api.nuget.org/v3-flatcontainer/python/3.12.10/python.3.12.10.nupkg'
    Bytes = 14515433
    Sha256 = '0eb85c2dfccccf1b17352de4c397f69194035b7d37149eacc16f1147d93de3b8'
}
$FfPkg = @{
    Name = 'ffName'; Why = 'ffWhy'
    Url = 'https://github.com/GyanD/codexffmpeg/releases/download/9.0.2/ffmpeg-9.0.2-essentials_build.zip'
    Bytes = 114768076
    Sha256 = '60f467265b1e312373dbcd92200c2618a74850f98d3d078e94296bb3fa2047ba'
}
# 依赖分组：Section 是 requirements.lock.txt 里的组名，Show 是给人看的直接依赖，MB 是这一组全部文件的下载大小
$Groups = @(
    @{ Section = 'required'; Title = 'gReq'; Why = 'gReqWhy'; Show = 'numpy, scipy, soundfile, pyloudnorm, PyYAML'; MB = '51'; Must = $true; Problem = 'pReq' },
    @{ Section = 'recommended'; Title = 'gRec'; Why = 'gRecWhy'; Show = 'soxr'; MB = '0.2'; Must = $false; Problem = 'pRec' },
    @{ Section = 'optional'; Title = 'gOpt'; Why = 'gOptWhy'; Show = 'matchering, faster-whisper'; MB = '145'; Must = $false; Problem = 'pOpt' }
)

$script:MustFix = @()      # 必需项没好：结尾不能说“做一首歌”
$script:Optional = @()     # 可选项缺着：能用
$script:TmpDir = $null     # 这一次自己建的下载目录；清理时只认它

function Say([string]$Line) { Write-Host $Line }
function Step([string]$Line) { Write-Host ''; Write-Host "== $Line" -ForegroundColor Cyan }
function Ok([string]$Line) { Write-Host "   [OK] $Line" -ForegroundColor Green }
function Warn([string]$Line) { Write-Host "   [!] $Line" -ForegroundColor Yellow }

function Clear-Tmp {
    if ($script:TmpDir -and (Test-Path -LiteralPath $script:TmpDir)) { Remove-Item -LiteralPath $script:TmpDir -Recurse -Force -ErrorAction SilentlyContinue }
    $script:TmpDir = $null
}

function Show-Diagnosis {
    Say ''
    Say (T 'diag')
    if (Test-Python312 $VenvPy) { Write-Host '   & ".venv\Scripts\python.exe" ".claude\skills\suno-producer\scripts\sp.py" env' -ForegroundColor White }
    else { Write-Host '   .\install.cmd -NoDownload' -ForegroundColor White }
    Say (T 'again')
}

function Stop-Install([string]$Why) {
    Clear-Tmp
    Write-Host ''
    if ($NoDownload) { Write-Host (T 'stopCheck' $Why) -ForegroundColor Red }
    else { Write-Host (T 'stop' $Why) -ForegroundColor Red; Show-Diagnosis }
    exit 1
}

function Ask([string]$Question) {
    if ($Yes) { Say ('   ' + (T 'askYes' $Question)); return $true }
    if ([Console]::IsInputRedirected) { Say ('   ' + (T 'askNoInput' $Question)); return $false }
    $a = Read-Host "   $Question [Y/n]"
    return ($a -eq '' -or $a -match '^\s*(y|yes|是|好|네|예)\s*$')
}

function New-Unused([string]$Path) {
    # 返回一个还不存在的路径
    $p = $Path; $n = 1
    while (Test-Path -LiteralPath $p) { $n++; $p = "$Path-$n" }
    return $p
}

function Get-Tmp {
    # 这一次专用的下载目录。已有的 tools\_download 之类不看也不碰
    if (-not $script:TmpDir) {
        $p = New-Unused (Join-Path $Tools "_download-$Stamp")
        New-Item -ItemType Directory -Force -Path $p | Out-Null
        $script:TmpDir = $p
    }
    return $script:TmpDir
}

function Get-Short([string]$Path) { return $Path.Substring($Root.TrimEnd('\').Length).TrimStart('\') }

function Move-Dir([string]$From, [string]$To) {
    # 刚解压的文件夹可能正被杀毒软件扫描，多试几次。同一个盘上改名要么成功要么不动，不会只搬一半
    for ($i = 1; ; $i++) {
        try { [IO.Directory]::Move($From, $To); return }
        catch { if ($i -ge 6) { throw }; Start-Sleep -Seconds 1 }
    }
}

function Move-Aside([string]$Path, [string]$NewName) {
    # 用不了的旧文件夹改名让开，不删
    if (-not (Test-Path -LiteralPath $Path)) { return }
    $to = New-Unused (Join-Path (Split-Path -Parent $Path) $NewName)
    try { Move-Dir $Path $to } catch { Stop-Install (T 'moveFail' (Get-Short $Path) $_.Exception.Message) }
    Warn (T 'moved' (Get-Short $Path) (Get-Short $to))
}

function Get-Sha256([string]$Path) {
    # 不用 Get-FileHash：从 PowerShell 7 里启动 5.1 时它可能加载失败
    $h = [Security.Cryptography.SHA256]::Create()
    $s = [IO.File]::OpenRead($Path)
    try { return ([BitConverter]::ToString($h.ComputeHash($s)) -replace '-', '').ToLowerInvariant() }
    finally { $s.Dispose(); $h.Dispose() }
}

function Get-Package($Pkg, [string]$FileName) {
    # 返回下载好并核对过的文件路径；用户不同意时返回 $null
    Say ('   ' + (T 'dlName' (T $Pkg.Name)))
    Say ('   ' + (T 'dlFrom' $Pkg.Url))
    Say ('   ' + (T 'dlSize' ($Pkg.Bytes / 1e6) $Pkg.Bytes))
    Say ('   ' + (T 'dlWhy' (T $Pkg.Why)))
    if (-not (Ask (T 'dlAsk'))) { return $null }
    $out = Join-Path (Get-Tmp) $FileName
    Say ('   ' + (T 'dlBusy'))
    $curl = Join-Path $env:SystemRoot 'System32\curl.exe'
    if (Test-Path -LiteralPath $curl) {
        $show = @('--silent', '--show-error')
        if (-not [Console]::IsErrorRedirected) { $show = @('--progress-bar') }
        $old = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
        & $curl -L --fail --retry 3 --connect-timeout 30 @show -o $out $Pkg.Url | Out-Host
        $rc = $LASTEXITCODE
        $ErrorActionPreference = $old
        if ($rc -ne 0) { Stop-Install (T 'dlFail' "curl $rc") }
    } else {
        try { Invoke-WebRequest -UseBasicParsing -Uri $Pkg.Url -OutFile $out } catch { Stop-Install (T 'dlFail' $_.Exception.Message) }
    }
    $got = Get-Sha256 $out
    if ($got -ne $Pkg.Sha256) { Stop-Install (T 'dlHash' $Pkg.Sha256 $got) }
    Ok (T 'dlHashOk')
    return $out
}

function Expand-Zip([string]$Zip, [string]$Dest) {
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    [IO.Compression.ZipFile]::ExtractToDirectory($Zip, $Dest)
}

function Test-Python312([string]$Exe) {
    # 真的跑一次才算数：应用商店的占位 python.exe 在这里会被筛掉。打印“主版本.次版本.指针字节数”，8 就是 64 位
    if (-not $Exe -or -not (Test-Path -LiteralPath $Exe -PathType Leaf)) { return $false }
    if ($Exe -like '*\Microsoft\WindowsApps\*') { return $false }
    $old = $ErrorActionPreference; $ErrorActionPreference = 'SilentlyContinue'
    try { $v = & $Exe -I -B -c "import sys,struct;print('%d.%d.%d' % (sys.version_info[0], sys.version_info[1], struct.calcsize('P')))" 2>$null } catch { $v = '' }
    $ErrorActionPreference = $old
    return ("$v".Trim() -eq '3.12.8')
}

function Find-Python312 {
    if ($Python) {
        if (Test-Python312 $Python) { return $Python }
        Warn (T 'pyBadArg' $Python)
    }
    $c = New-Object System.Collections.Generic.List[string]
    $c.Add((Join-Path $Tools 'python\tools\python.exe'))
    foreach ($hive in 'HKCU:\Software\Python\PythonCore\3.12\InstallPath', 'HKLM:\Software\Python\PythonCore\3.12\InstallPath') {
        try { $p = (Get-Item -LiteralPath $hive -ErrorAction Stop).GetValue(''); if ($p) { $c.Add((Join-Path $p 'python.exe')) } } catch { }
    }
    $c.Add("$env:LOCALAPPDATA\Programs\Python\Python312\python.exe")
    $c.Add("$env:LOCALAPPDATA\Python\pythoncore-3.12-64\python.exe")
    $c.Add("$env:ProgramFiles\Python312\python.exe")
    $c.Add("$env:SystemDrive\Python312\python.exe")
    $py = Get-Command py.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($py) {
        # 只让 py 列清单，不用 py -3.12 启动：有的版本在没装 3.12 时会自己去下载
        $old = $ErrorActionPreference; $ErrorActionPreference = 'SilentlyContinue'
        try { $list = @(& $py.Source -0p 2>$null) } catch { $list = @() }
        $ErrorActionPreference = $old
        foreach ($line in $list) { if ("$line" -match '3\.12\b.*?([A-Za-z]:\\.+?\.exe)') { $c.Add($Matches[1]) } }
    }
    foreach ($n in 'python3.12.exe', 'python.exe') {
        foreach ($g in @(Get-Command $n -All -CommandType Application -ErrorAction SilentlyContinue)) { $c.Add($g.Source) }
    }
    foreach ($e in $c) { if (Test-Python312 $e) { return $e } }
    return $null
}

function Invoke-Py([string[]]$Arguments) {
    # 输出直接到屏幕，顺手记下 [FAIL] 开头的行；返回退出码。5.1 里不能给原生程序接 2>&1，否则 stderr 会变成异常
    $old = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    $script:FailLines = @()
    & $VenvPy @Arguments | ForEach-Object { if ("$_".StartsWith('[FAIL]')) { $script:FailLines += "$_" }; $_ } | Out-Host
    $rc = $LASTEXITCODE
    $ErrorActionPreference = $old
    return $rc
}

function Get-PyText([string]$Exe, [string[]]$Arguments) {
    # 返回打印出来的文字；失败返回空。-B：不留 __pycache__
    $old = $ErrorActionPreference; $ErrorActionPreference = 'SilentlyContinue'
    try { $t = @(& $Exe -I -B -X utf8 @Arguments 2>$null) -join "`n" } catch { $t = '' }
    $ErrorActionPreference = $old
    return $t.Trim()
}

function Get-LockLines([string]$Section) {
    # requirements.lock.txt 里一组的行：名字==版本 --hash=sha256:...
    $on = $false; $rows = @()
    foreach ($line in [IO.File]::ReadAllLines($Lock)) {
        $l = $line.Trim()
        if ($l -match '^#\s*\[(\w+)\]') { $on = ($Matches[1] -eq $Section); continue }
        if ($on -and $l -and -not $l.StartsWith('#')) { $rows += $l }
    }
    return $rows
}

function Test-LockFile {
    # requirements.txt 里的每个直接依赖，锁定文件里要有同一个版本；锁定文件的每一行都要带哈希
    $all = @($Groups | ForEach-Object { Get-LockLines $_.Section })
    $names = @($all | ForEach-Object { ($_ -split '\s+')[0] })
    $bad = @($all | Where-Object { $_ -notmatch '^[A-Za-z0-9._-]+==\S+ --hash=sha256:[0-9a-f]{64}$' })
    foreach ($line in [IO.File]::ReadAllLines($Req)) {
        $l = $line.Trim()
        if ($l -and -not $l.StartsWith('#') -and $names -notcontains $l) { $bad += $l }
    }
    if ($bad.Count -or -not $all.Count) { Stop-Install (T 'lockMismatch' ($bad -join ', ')) }
}

function Test-Pins([string[]]$Pins) {
    # 这一组（含间接依赖）是不是都装着锁定的版本；都在的话重跑安装器不用联网
    $code = "import sys,importlib.metadata as m`nok = True`nfor p in sys.argv[1:]:`n    n,v = p.split('==')`n    try:`n        ok = ok and m.version(n)==v`n    except m.PackageNotFoundError:`n        ok = False`nprint('yes' if ok else 'no')"
    return ((Get-PyText $VenvPy (@('-c', $code) + $Pins)) -eq 'yes')
}

function Install-Group($G, [string[]]$Rows) {
    # 返回 ok、hash，或 pip 的退出码。版本和哈希都来自锁定文件；--no-deps：清单之外的东西一个都不装
    $file = Join-Path (Get-Tmp) "requirements-$($G.Section).txt"
    $log = Join-Path (Get-Tmp) "pip-$($G.Section).log"
    [IO.File]::WriteAllLines($file, $Rows, (New-Object System.Text.UTF8Encoding $false))
    Push-Location -LiteralPath (Get-Tmp)      # pip 每行都会带上清单的路径，用相对路径短一点
    try { $rc = Invoke-Py @('-I', '-m', 'pip', 'install', '--require-hashes', '--no-deps', '--only-binary=:all:', '--no-cache-dir', '--no-input', '--log', $log, '-r', (Split-Path -Leaf $file)) }
    finally { Pop-Location }
    if ($rc -eq 0) { return 'ok' }
    if ((Test-Path -LiteralPath $log) -and ([IO.File]::ReadAllText($log) -match 'DO NOT MATCH THE HASHES')) { return 'hash' }
    return "$rc"
}

function Test-Exe([string]$Exe) {
    if (-not $Exe -or -not (Test-Path -LiteralPath $Exe -PathType Leaf)) { return $false }
    $old = $ErrorActionPreference; $ErrorActionPreference = 'SilentlyContinue'
    $rc = 1
    try { & $Exe -hide_banner -version 2>$null | Out-Null; $rc = $LASTEXITCODE } catch { $rc = 1 }
    $ErrorActionPreference = $old
    return ($rc -eq 0)
}

function Test-FfPair([string]$Bin) { return ((Test-Exe (Join-Path $Bin 'ffmpeg.exe')) -and (Test-Exe (Join-Path $Bin 'ffprobe.exe'))) }

function Find-SystemFfmpeg([string]$AnyPython) {
    # tools\ffmpeg 以外的 ffmpeg。问 skill 自己的查找函数，安装器和脚本看到的就是同一份；没有 Python 可用时退回只看 PATH
    if ($AnyPython) {
        $code = "import os,sys;os.environ['SUNO_ROOT']=sys.argv[2];sys.path.insert(0,sys.argv[1]);from common import find_tool;print(find_tool('ffmpeg') or '');print(find_tool('ffprobe') or '')"
        $two = @((Get-PyText $AnyPython @('-c', $code, (Join-Path $Skill 'scripts'), (Join-Path $Root '_not_here'))) -split "`r?`n")
    } else {
        $two = @(foreach ($n in 'ffmpeg.exe', 'ffprobe.exe') { "$((Get-Command $n -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1).Source)" })
    }
    if ($two.Count -eq 2 -and (Test-Exe $two[0].Trim()) -and (Test-Exe $two[1].Trim())) { return $two[0].Trim() }
    return $null
}

# ------------------------------------------------------------------------------------------------ 五步
function Step-Python {
    # 返回能用的 Python：安装时一定是 .venv 里的；只检查时可能是电脑上的 3.12，也可能没有
    Step (T 'step1')
    if (Test-Python312 $VenvPy) { Ok (T 'venvOk'); return $VenvPy }
    $venvThere = Test-Path -LiteralPath $Venv
    if ($venvThere) { Warn (T 'venvBroken') }
    $base = Find-Python312
    if ($NoDownload) {
        if ($venvThere) { $script:MustFix += (T 'venvBroken') }
        else {
            $why = $(if ($base) { T 'ckNoVenv' $base } else { T 'ckNoVenvNoPy' (T 'pyName') })
            Warn $why; $script:MustFix += $why
        }
        return $base
    }
    $aside = ".venv-old-$Stamp"
    if ($venvThere -and -not (Ask (T 'venvAsk' $aside))) { Stop-Install (T 'venvKept') }
    if (-not $base) {
        Say ('   ' + (T 'pyNone'))
        $pkg = Get-Package $PyPkg 'python-3.12.10.zip'
        if (-not $pkg) { Stop-Install (T 'pyStop') }
        $x = Join-Path (Get-Tmp) 'python'
        Expand-Zip $pkg $x
        if (-not (Test-Python312 (Join-Path $x 'tools\python.exe'))) { Stop-Install (T 'pyBroken' (Join-Path $x 'tools\python.exe')) }
        $dest = Join-Path $Tools 'python'
        Move-Aside $dest "python.old-$Stamp"
        Move-Dir $x $dest
        $base = Join-Path $dest 'tools\python.exe'
    }
    Ok (T 'pyUse' $base)
    if ($venvThere) { Move-Aside $Venv $aside }
    & $base -I -m venv $Venv | Out-Host
    if ($LASTEXITCODE -ne 0 -or -not (Test-Python312 $VenvPy)) { Stop-Install (T 'venvFail') }
    Ok (T 'venvMade')
    return $VenvPy
}

function Step-Packages([bool]$VenvReady) {
    Step (T 'step2')
    foreach ($g in $Groups) {
        $rows = @(Get-LockLines $g.Section)
        $pins = @($rows | ForEach-Object { ($_ -split '\s+')[0] })
        $title = T $g.Title
        $problem = T $g.Problem $g.Show
        if ($VenvReady -and (Test-Pins $pins)) { Ok (T 'gHave' $title $g.Show); continue }
        if ($NoDownload) {
            Warn (T 'gMissing' $title $g.Show)
            if ($g.Must) { $script:MustFix += $problem } else { $script:Optional += $problem }
            continue
        }
        Say ('   ' + (T 'gNeed' $title $g.Show $pins.Count $g.MB))
        Say ('   ' + (T 'dlWhy' (T $g.Why $Guide)))
        if (-not (Ask (T 'gAsk'))) {
            if ($g.Must) { Stop-Install (T 'gReqNo') }
            $script:Optional += $problem; continue
        }
        $r = Install-Group $g $rows
        if ($r -eq 'ok') { Ok (T 'gDone' $title); continue }
        if ($r -eq 'hash') { Stop-Install (T 'gHash' $title) }
        if ($g.Must) { Stop-Install (T 'gReqFail' $r) }
        Warn (T 'gFail' $title $r); $script:Optional += $problem
    }
}

function Step-Ffmpeg([string]$AnyPython) {
    Step (T 'step3')
    $bin = Join-Path $FfDir 'bin'
    if (Test-FfPair $bin) { Ok (T 'pyUse' (Join-Path $bin 'ffmpeg.exe')); return }
    # 脚本总是先用 tools\ffmpeg\bin 里的，所以那里有一份跑不起来的时候，要先让开才轮得到别的
    $shadow = (Test-Path -LiteralPath (Join-Path $bin 'ffmpeg.exe')) -or (Test-Path -LiteralPath (Join-Path $bin 'ffprobe.exe'))
    if ($shadow) { Warn (T 'ffBad') }
    $sys = Find-SystemFfmpeg $AnyPython
    if ($sys -and -not $shadow) { Ok (T 'pyUse' $sys); return }
    if (-not $sys -and -not $shadow) { Warn (T 'ffNone') }
    if ($NoDownload) { $script:MustFix += (T 'pFf'); return }
    if ($sys) { Move-Aside $FfDir "ffmpeg.old-$Stamp"; Ok (T 'pyUse' $sys); return }
    $pkg = Get-Package $FfPkg 'ffmpeg.zip'
    if (-not $pkg) { $script:MustFix += (T 'pFf'); return }
    $x = Join-Path (Get-Tmp) 'ffmpeg'
    Expand-Zip $pkg $x
    $inner = Get-ChildItem -LiteralPath $x -Directory | Select-Object -First 1
    if (-not $inner -or -not (Test-FfPair (Join-Path $inner.FullName 'bin'))) { Stop-Install (T 'ffLayout') }
    Move-Aside $FfDir "ffmpeg.old-$Stamp"
    Move-Dir $inner.FullName $FfDir
    Ok (T 'ffDone' $FfDir)
}

function Step-Check([bool]$VenvReady) {
    # 只检查时的第 4、5 步。不跑 sp.py env：它会写 env-report.json
    Step (T 'step4Check')
    $missing = $script:MustFix -contains (T 'pReq' $Groups[0].Show)
    if (-not $VenvReady -or $missing) { Say ('   ' + (T 'ckSkip')) }
    else {
        $code = "import sys`nfor n in sys.argv[1:]:`n    try:`n        __import__(n)`n    except BaseException as e:`n        print(n, (str(e).strip().splitlines() or [type(e).__name__])[-1][:200])`nprint('done')"
        $bad = (Get-PyText $VenvPy @('-c', $code, 'numpy', 'scipy.signal', 'soundfile', 'pyloudnorm', 'yaml')) -replace '\s*done$', ''
        if ($bad) { Warn (T 'pImport' $bad); $script:MustFix += (T 'pImport' $bad) } else { Ok (T 'importOk') }
    }
    Step (T 'step5Skip'); Say ('   ' + (T 'testCheck'))
}

function Step-Verify {
    Step (T 'step4')
    $rc = Invoke-Py @('-X', 'utf8', $Sp, 'env')
    if ($rc -eq 0) { Ok (T 'envOk') } elseif (-not $script:MustFix.Count) { $script:MustFix += (T 'pEnv' $rc) }
    if ($SkipSelftest) { Step (T 'step5Skip'); Say ('   ' + (T 'testSkipped')); return }
    if ($script:MustFix.Count) { Step (T 'step5Skip'); Say ('   ' + (T 'testLater')); return }
    Step (T 'step5')
    $rc = Invoke-Py @('-X', 'utf8', $Sp, 'selftest')
    if ($rc -eq 0) { Ok (T 'testOk'); return }
    # 参考母带那几项要用可选的 matchering：只有它们没过时，不算没装好
    $n = $script:FailLines.Count
    if (-not $n -or @($script:FailLines | Where-Object { $_ -notlike '*Matchering*' }).Count) { $script:MustFix += (T 'pTest' $rc); return }
    if ((Get-PyText $VenvPy @('-c', "import importlib.util as u; print(u.find_spec('matchering') is not None)")) -eq 'True') { $script:Optional += (T 'pTestM' $n) }
    else { Ok (T 'testOkNoM' $n) }
}

function Show-End {
    # 三种结尾：必需项没好 / 能用但缺可选项 / 全部装好。返回退出码
    Write-Host ''
    if ($script:MustFix.Count) {
        Write-Host (T 'endBad') -ForegroundColor Red
        foreach ($p in $script:MustFix) { Say "   - $p" }
        if ($script:Optional.Count) { Say (T 'endAlso'); foreach ($p in $script:Optional) { Say "   - $p" } }
        if ($NoDownload) { Say ''; Say (T 'ckRun'); Write-Host '   .\install.cmd' -ForegroundColor White } else { Show-Diagnosis }
        return 1
    }
    if ($script:Optional.Count) {
        Write-Host (T 'endOpt') -ForegroundColor Yellow
        foreach ($p in $script:Optional) { Say "   - $p" }
        Say (T 'ckRun'); Write-Host '   .\install.cmd' -ForegroundColor White
    } else {
        Write-Host (T $(if ($NoDownload) { 'ckGood' } else { 'endGood' })) -ForegroundColor Green
    }
    Say ''
    Say (T 'next')
    Say (T 'nextMore' $Guide)
    if ($NoDownload -and $script:Optional.Count) { return 1 }
    return 0
}

$exitCode = 1
try {
    Write-Host (T $(if ($NoDownload) { 'titleCheck' } else { 'title' })) -ForegroundColor White
    Say ('   ' + (T 'folder' $Root))
    Say "   PowerShell $($PSVersionTable.PSVersion)"
    if (-not [Environment]::Is64BitOperatingSystem) { Stop-Install (T 'only64') }
    if ($env:PROCESSOR_ARCHITECTURE -eq 'ARM64' -or $env:PROCESSOR_ARCHITEW6432 -eq 'ARM64') { Warn (T 'arm') }
    foreach ($f in $Sp, $Req, $Lock) { if (-not (Test-Path -LiteralPath $f)) { Stop-Install (T 'noRepo' (Get-Short $f)) } }
    Test-LockFile
    if ($Root.Length -gt 100) { Warn (T 'longPath' $Root.Length) }

    $anyPy = Step-Python
    $venvReady = ($anyPy -eq $VenvPy)
    Step-Packages $venvReady
    Step-Ffmpeg $anyPy
    Clear-Tmp
    if ($NoDownload) { Step-Check $venvReady } else { Step-Verify }
    $exitCode = Show-End
}
catch { Stop-Install (T 'unexpected' $_.Exception.Message $_.InvocationInfo.ScriptLineNumber) }
finally { Clear-Tmp }
exit $exitCode

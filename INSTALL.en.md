# Installation and first use

[中文](INSTALL.md) · **English** · [한국어](INSTALL.ko.md)

[1 What you need](#need) · [2 Install](#setup) · [3 Connect Suno](#connect) · [4 Your first song](#first-song) · [5 I already have a song and only want post-production](#own-song) · [6 Optional tools](#extras) · [7 Troubleshooting](#trouble) · [8 Uninstall](#uninstall)

The scripts print their messages and reports in Chinese. Claude reads them and tells you the result in your language, so you can always ask it “what does this say?”.

<a id="need"></a>

## 1. What you need

| Item | Notes |
|---|---|
| Windows 10 or 11, 64-bit (x64) | Only tested on Windows 11. There is no installer for macOS or Linux, and neither has been tested |
| Claude Code | With a working Claude account. See https://code.claude.com/docs |
| Git for Windows | https://git-scm.com/download/win . The hooks that load the production rules into every conversation run on the bash that comes with it |
| A Suno account | You sign up and pay for it yourself. The table below shows which plan you need. Not needed if you only want to process a finished song (section 5) |
| Disk space | About 2 GB. The optional tools in section 6 come on top |

You do not need to install Python or ffmpeg first. The installer looks for them, and asks before downloading if they are missing.

**Suno plans** (checked in December 2026; Suno's own pages have the final word):

| What you want to do | Plan |
|---|---|
| Write the plan, lyrics and prompt | No Suno account needed |
| Connect through the official MCP | Works on the Free plan too |
| Generate with v6.1, the default flagship model | Pro or higher. The Free plan only has v6-mini; tell Claude if you want to use it |
| Download WAV files (needed for mixing and mastering) | Pro or higher; counts against your monthly downloads |
| Get stems | Costs extra credits, 50 for one automatic split |
| Export a whole song from Suno Studio | Premier or higher |
| Commercial use | A paid plan and an official download within its quota. Suno's terms at that time apply |

**Max Mode is on by default and doubles the credits.** One generation makes two songs and costs about 20 credits, or about 10 with Max Mode off. If you do not want it, tell Claude “Max Mode off for this song”. To keep it off for good, ask Claude to add that to the preferences in `CLAUDE.md`.

<a id="setup"></a>

## 2. Install

1. On the repository page press Code, choose Download ZIP and **unpack the whole archive**, or use `git clone`. Paths with spaces and Chinese characters have been tested. Do not bury the folder too deep: keep its full path under 100 characters.
2. Double-click `install.cmd`. It lists the name, source and size of everything it wants to download and asks whether you agree.
3. Read the result at the end. There are three:
   - **Everything is installed.** You can start; see sections 3 and 4.
   - **Ready to use, only optional parts are missing.** You can start too. The list shows what is missing and which feature that affects.
   - **Not ready yet.** Something required is missing. Fix what is listed, then run it again; finished parts are skipped.

**If Windows says “Windows protected your PC”:** the two scripts are not signed, so this message is expected. Make sure you downloaded them from this repository, open `install.cmd` and `install.ps1` in Notepad and read them (both are plain text), then decide for yourself whether to run them.

The installer does five things in order:

| Step | What it does | What it may download |
|---|---|---|
| 1 | Finds a 64-bit Python 3.12 and creates `.venv` | If none is found: portable Python 3.12.10, 15 MB, the package the Python Software Foundation publishes on nuget.org, checked by SHA-256 |
| 2 | Installs the Python packages. Versions and hashes are locked in `requirements.lock.txt`; if one does not match, it stops | From pypi.org: 51 MB required, 0.2 MB recommended, 145 MB optional |
| 3 | Finds ffmpeg and ffprobe | If none is found: FFmpeg 9.0.2 essentials, 115 MB, from the GitHub releases of gyan.dev, checked by SHA-256 |
| 4 | Checks the environment (`sp.py env`) | Nothing |
| 5 | Runs the self-test (`sp.py selftest`), 1 to 2 minutes, with synthetic sound and no network | Nothing |

It only writes inside this folder. It does not change the system PATH, does not write to the registry and does not need administrator rights.

**It does not delete your files.** If `.venv`, `tools\python` or `tools\ffmpeg` already exists but does not work, it is renamed and kept (for example `tools\ffmpeg.old-20261223-101500`) before a new one is installed. For `.venv` it asks first. Delete the old copies yourself once you are sure you do not need them.

Options (open PowerShell in this folder):

| Command | What it does |
|---|---|
| `.\install.cmd -NoDownload` | Check only: downloads, creates, deletes and renames nothing. Lists what is there and what is missing. Exit code 0 means complete, 1 means something is missing, optional parts included |
| `.\install.cmd -Yes` | Agrees to everything without asking |
| `.\install.cmd -SkipSelftest` | Skips the self-test |
| `.\install.cmd -Lang en` | Sets the installer's language: `zh`, `en` or `ko`. Without it, the installer follows Windows and shows English for anything other than Chinese or Korean |
| `.\install.cmd -Python D:\py\python.exe` | Uses this Python 3.12 |

If you move the folder, run `install.cmd` again and agree to rebuild `.venv`.

<a id="connect"></a>

## 3. Connect Suno

There are four ways. Pick one:

| Way | How to set it up | What it can do |
|---|---|---|
| **Official Suno MCP** (start with this one) | See below | Generate, search your library, listening checks, stems |
| **Paste by hand** | Nothing to install | Claude writes a card; you paste it into suno.com, press Create and download yourself |
| **ego lite** (a third-party browser, free) | https://lite.ego.app ; install it and sign in to suno.com yourself | Fills in the form, checks every field, presses Create once, exports whole songs from Studio |
| **Claude in Chrome** (Claude's official browser extension) | Install the extension in Chrome | A fallback when ego lite does not work |

To connect the official MCP, open PowerShell in this folder and run

```powershell
claude mcp add --transport http suno https://api.suno.com/mcp
```

Then open Claude Code, type `/mcp`, choose `suno`, and sign in and authorise it yourself on the page that opens.

**Two things to know before you let it work in a browser:**

- Whether having a program operate the website for you fits Suno's terms is not settled. If that matters to you, use the official MCP or paste by hand.
- Filling in, checking and clearing the form with ego lite was tested on the real suno.com. The automatic click on Create (`sp.py ego create`) has never been tested on the real site, only on a mock page. Watch it the first time, or let Claude fill in the form and press Create yourself.

Signing in, payments, CAPTCHAs and terms pop-ups are always yours. Claude stops when it meets one.

<a id="first-song"></a>

## 4. Your first song

You can copy the quoted sentences as they are.

**Step 1: open it.** Open Claude Code in this folder: go to the folder in a terminal and run `claude`, or pick the folder in the desktop app. The first time it asks whether you trust the folder. The hooks are listed in `.claude/settings.json`; they read the production rules into the conversation.

**Step 2: look at the plan and lyrics first, at no cost.**

> Make a song, but show me the plan and lyrics first and don't spend credits yet. It's about driving home late at night, R&B, male voice, in English.

You can leave out the genre and just give the subject. It will choose and tell you why. The finished card is `projects\<song>\03_suno_inputs\suno-input.md`.

**Step 3: change it until you like it.**

> The chorus is too long, make it shorter. Set the second verse in the rain.

**Step 4: generate.**

> Good, generate it once. Tell me how many credits it will cost first.

Without the MCP or ego lite, say “give me a card I can paste”, then paste it into suno.com and press Create yourself.

**Step 5: listen on Suno, pick one, download it.** Tell Claude which one you picked and put the files here (spaces in the song name become `-`):

```text
projects\<song>\inbox\
├─ <song>.wav             the whole song, as WAV, not MP3
└─ <song> stems\          stems go into this subfolder; its name must contain "stems"
   ├─ 0 Lead Vocals.wav
   ├─ 1 Backing Vocals.wav
   ├─ 2 Drums.wav
   └─ …
```

- If the stems arrive as a ZIP, **unpack it first** and move the ZIP out of `inbox`. Nothing is imported while a ZIP is in there.
- Stems cost extra credits. Without them you still get a master, but no instrumental, no a cappella and no remix.

**Step 6: make the finished files.**

> The files are in place. Import them and make the master.

The result is in `projects\<song>\08_delivery\`:

| Folder | What is in it |
|---|---|
| `01_final_music` | The final song: 24-bit WAV, 16-bit WAV, MP3 for listening |
| `02_instrumental` | Instrumental |
| `03_vocals` | Lead vocal, backing vocals, a cappella |
| `04_stems` | Stems |
| `05_project` | REAPER project |
| `06_reports` | Reports |

Without stems there is no `02`, `03` or `04`. Read `README.md` first: any check that did not pass is written there.

**If you want a remix:**

> Make a remix as well and compare it with the original.

The remix is stored separately and does not replace the finished files:

- Remix master: `projects\<song>\07_master\post\remix\`
- Clips for comparing at the same loudness: `projects\<song>\07_master\post\listen\`. The files are only called X and Y; the answer is in `ab-key.json`, so look after you have listened
- Report: `projects\<song>\07_master\post\post-report.md`

If you like the remix better, say “use the remix”. It moves into `01_final_music`, the earlier version stays in `01_final_music\original_master\`, and you can switch back at any time.

<a id="own-song"></a>

## 5. I already have a song and only want post-production

This needs no Suno account and no credits. You need a WAV or FLAC file. An MP3 runs through as well, but the check will not pass it, because a lossy file is not a good source for a master.

**Tell Claude** (with your own file):

> I already have a finished song, D:\Music\demo.wav, no Suno generation. Create a project, import it and master it, then split it into stems, make a remix and compare it with the original. Ask me before downloading anything.

**Or type the commands.** Open PowerShell in the repository folder. The first line sets up a short name that works in this window only; the later sections use it too.

```powershell
function suno { & ".venv\Scripts\python.exe" ".claude\skills\suno-producer\scripts\sp.py" @args }
```

### Master only (about a minute, nothing extra to install)

```powershell
suno new "demo" --genre pop-band --mode A
Copy-Item "D:\Music\demo.wav" "projects\demo\inbox\demo.wav"
suno ingest "demo"
suno finish "demo"
```

The result is in `projects\demo\08_delivery\01_final_music\`.

`--genre` decides which set of numbers the master and the checks use. Pick the closest one:

| Write | Genre | Write | Genre |
|---|---|---|---|
| `pop-band` | Pop | `metal-heavy` | Metal |
| `ballad` | Ballad | `folk-acoustic` | Folk, country, acoustic |
| `rnb-soul` | R&B, soul | `jazz-acoustic` | Jazz |
| `hiphop-trap` | Hip-hop, trap | `cinematic-orchestral` | Film score, orchestral |
| `club-electronic` | Club, electronic | `latin-carib` | Latin, Caribbean |
| `synth-dark` | Dark synth | `ambient-lofi` | Ambient, lo-fi |
| `rock-band` | Rock | | |

If the last line says `技术验收未通过` (the technical check did not pass), the master has still been made, and `08_delivery\README.md` names the check that failed. A common one is the length: every genre has a range, and a song that is shorter or longer does not pass.

### Split into stems, then remix

Install the separation tool and two models first, about 2.2 GB; see “Separation” in section 6. Then continue from above:

```powershell
suno separate "projects\demo\inbox\demo.wav" --out "projects\demo\inbox\demo stems"
suno ingest "demo"
suno finish "demo"
suno post "demo" --upgrade
```

- No need to think about the sample rate: the stems come out at the rate of the song, 44.1 or 48 kHz.
- On the CPU alone, splitting takes two to four times the length of the song. On the author's computer a test recording of 3 min 10 s took 10 minutes to split, and `post --upgrade` took three and a half.
- If splitting fails halfway, fix the cause and run `separate` again. Only run `ingest` after it succeeds, or the half-finished files get imported too.
- `--upgrade` strengthens the low end and repairs the highs before mixing. It also runs without the sampled instruments from section 6; the layers that need samples are skipped.
- `post` ends with a recommendation. An exit code of 1 at the end may only mean that one check on the master did not pass; `post-report.md` gives the reason.

The end of section 4 shows where the clips and the report are. Once you have chosen:

```powershell
suno finish "demo" --promote post --choice "I prefer the remix"     # switch to the remix
suno finish "demo" --promote original --choice "back to the original"   # switch back
suno gates "demo"                                                   # true peak after encoding, mono, phone speakers
suno deliver "demo"                                                 # package it as 08_delivery\07_release
```

Run `gates` and `deliver` last: running `finish` again archives the old `08_delivery`.

To have the report and the project follow the song's sections, fill in the tempo and the sections in `projects\demo\project.json` and run `finish` once more:

```json
"bpm": 96,
"sections": [{"name": "Verse 1", "start_s": 12.5}, {"name": "Chorus", "start_s": 41.0}]
```

Separated stems contain some bleed, and the harder they are processed the easier it is to hear, so always compare with the original. If you hear something worth telling us, use the [post-production feedback form](https://github.com/j0912hq7-Labs/suno-producer/issues/new?template=post-production.yml).

<a id="extras"></a>

## 6. Optional tools (not installed automatically)

Writing, checking, generating, importing Suno's own stems, mixing, mastering, verification and packaging need nothing from this section. If a tool is missing, the command that needs it says so. After installing, run `suno tools` to check (section 5 shows how to set up the short name).

Run all commands in PowerShell in the repository folder. The install commands for “Separation” (CPU version) were run again on 2026-12-23, but not its two model download lines. The others are written from the versions that work on the author's computer and have not been run one by one on a new machine.

| Feature | What to install | Size | Without it |
|---|---|---|---|
| `transcribe`: word timing, finding the sections, subtitles | faster-whisper-large-v3-turbo (MIT) | 1.6 GB | Fill in the section times by hand; LRC and SRT files need another source of timing |
| `separate`: split a whole song into stems | audio-separator (MIT) and models | Environment about 1.3 GB, GPU version about 5 GB; models about 1 GB | Only Suno's own stems can be used |
| `audio2midi`, chords and other polyphonic parts in `notes` | basic-pitch (Apache-2.0), needs Python 3.10 | about 0.5 GB | Polyphonic parts depend on the MIDI that Suno provides |
| `separate --mode 4stem`, `notes`, `chords`: more accurate stems, transcription and chords | SubRoformer (MIT), dettato (Apache-2.0) and lv-chordia (MIT), sharing one environment | Environment about 16 GB, weights about 0.35 GB, needs an NVIDIA GPU | Separation falls back to Demucs; transcription and chords fall back to the built-in methods |
| `vocal-models`: split lead from harmonies, remove reverb, restore a dull vocal | Three vocal models (two GPL-3.0, one MIT), run in the GPU environment from “Separation” | about 0.45 GB | These three are unavailable; nothing else changes |
| `--reference`: master toward a reference track at any sample rate | Matchering 2.1.0 (GPL-3.0), in its own environment | about 0.2 GB | Only the older version in the main environment, 44.1 kHz only |
| `notes`: more accurate beats and lead melody | beat_this (MIT), PESTO (LGPL-3.0), music21 (BSD-3), jianpu-ly (Apache-2.0) | GPU version about 4.6 GB, CPU version much smaller | Still runs, with simpler methods and rougher results |
| `score --pdf`: staff notation as PDF | MuseScore Studio 4 (GPL-3.0) | about 0.4 GB | Only MusicXML and text |
| `score --pdf`: numbered notation as PDF | LilyPond (GPL) | about 0.1 GB | Only numbered notation as text |
| `upgrade`, `post --upgrade`: replay parts with sampled instruments | sfizz (BSD-2) and CC0 sample libraries | 8 MB plus up to 3.7 GB | The sampled layers are skipped; low-end and high-end repair still runs |
| `render-midi`: listen to MIDI | FluidSynth (LGPL-2.1) and MuseScore_General.sf3 (MIT) | 3 MB plus 40 MB | The scripts use their own simple preview sounds |
| `session-mix`, opening the project | REAPER 7 (commercial, with an evaluation period); Dragonfly Reverb (GPL-3.0, optional) | about 15 MB plus 22 MB | Mixing and mastering still work; you just cannot open the project |
| `ear2`: local listening models | MOSS-Music-8B (Apache-2.0), Music Flamingo (NVIDIA non-commercial licence) | 18 GB and 16.5 GB, environments about 6 GB each, needs 16 GB of video memory | Use the listening check of the Suno MCP, or your own ears |

### Lyric transcription

```powershell
.\.venv\Scripts\hf.exe download mobiuslabsgmbh/faster-whisper-large-v3-turbo --local-dir tools\whisper-models\faster-whisper-large-v3-turbo
```

To find the sections, put the lyrics with section tags such as `[Verse 1]` and `[Chorus]` under Lyrics in `projects\<song>\03_suno_inputs\suno-input.md` (songs written with this workflow already have them there). After importing, run this line; it writes the start of each section into `project.json`:

```powershell
suno transcribe "projects\demo\04_takes\demo.wav" --project "demo" --write-sections
```

### Separation

```powershell
.\.venv\Scripts\python.exe -m venv .venv-sep
.\.venv-sep\Scripts\python.exe -m pip install --no-cache-dir "audio-separator[cpu]" audioread
.\.venv-sep\Scripts\audio-separator.exe -m vocals_mel_band_roformer.ckpt --model_file_dir .models-sep --download_model_only
.\.venv-sep\Scripts\audio-separator.exe -m htdemucs_6s.yaml --model_file_dir .models-sep --download_model_only
```

Use audio-separator 0.49.2 or later; older versions leave small seams where the pieces meet. Do not leave out `audioread`: it is not installed automatically, and without it `separate` fails with `No module named 'audioread'`.

For an NVIDIA GPU create a separate `.venv-sep-gpu`, install the GPU build of torch first and then the same packages. When both environments exist, the GPU one is used:

```powershell
.\.venv\Scripts\python.exe -m venv .venv-sep-gpu
.\.venv-sep-gpu\Scripts\python.exe -m pip install --no-cache-dir torch==2.9.1 torchaudio==2.9.1 --index-url https://download.pytorch.org/whl/cu128
.\.venv-sep-gpu\Scripts\python.exe -m pip install --no-cache-dir "audio-separator[cpu]" audioread
```

Each model's weights have their own licence. Check the release page before commercial use.

### More accurate stems, transcription and chords

One environment, shared by three tools. It needs an NVIDIA GPU. Without one it still works, but a three-and-a-half-minute song takes over an hour, so the older methods are used by default.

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

The SubRoformer weights are marked as fine for commercial use, but the training data includes MUSDB18-HQ, which is for non-commercial use only. The author asks users to check this for themselves.

### Vocal models

Set up the GPU environment from “Separation” first, then download the three models. They are used only when you ask for them.

```powershell
.\.venv\Scripts\hf.exe download anvuew/karaoke_bs_roformer karaoke_bs_roformer_anvuew.ckpt karaoke_bs_roformer_anvuew.yaml --revision 0d4423d --local-dir .models-post\anvuew-karaoke
.\.venv\Scripts\hf.exe download anvuew/dereverb_bs_roformer dereverb_bs_roformer_anvuew_sdr_22.5050.ckpt config.yaml --revision bd5c6b5 --local-dir .models-post\anvuew-dereverb
.\.venv\Scripts\hf.exe download smulelabs/Smule-Renaissance-Small smule-renaissance-small.pt model.py --revision 12024e3 --local-dir .models-post\smule-renaissance-small
```

The first two sets of weights are GPL-3.0; the third is MIT. If `model.py` differs from the copy on record, the script refuses to run it.

### Mastering toward a reference

```powershell
.\.venv\Scripts\python.exe -m venv .venv-mg
.\.venv-mg\Scripts\python.exe -m pip install --no-cache-dir matchering==2.1.0
```

### Transcription and scores

```powershell
.\.venv\Scripts\python.exe -m venv .venv-notes
.\.venv-notes\Scripts\python.exe -m pip install --no-cache-dir torch==2.9.1 torchaudio==2.9.1 --index-url https://download.pytorch.org/whl/cu128
.\.venv-notes\Scripts\python.exe -m pip install --no-cache-dir beat-this pesto-pitch music21 mido pretty_midi jianpu-ly soundfile soxr
.\.venv-notes\Scripts\python.exe -c "from beat_this.inference import load_checkpoint; load_checkpoint('final0')"
```

Without an NVIDIA GPU, change the address in the second line to `https://download.pytorch.org/whl/cpu`. The last line downloads 81 MB of beat-tracking weights into the torch cache in your user folder, where the script looks for them.

basic-pitch needs Python 3.10. The easiest way is uv (https://docs.astral.sh/uv/ ):

```powershell
uv venv .venv-bp --python 3.10
uv pip install --python .venv-bp\Scripts\python.exe basic-pitch
```

### Tools you just unpack

| Tool | Download page | What should be there afterwards |
|---|---|---|
| MuseScore Studio 4 | https://musescore.org/ | `tools\MuseScore\bin\MuseScore4.exe` |
| LilyPond (tested with 2.24.4) | https://lilypond.org/download.html | `tools\lilypond\bin\lilypond.exe` |
| FluidSynth (tested with 2.6.4) | https://github.com/FluidSynth/fluidsynth/releases | `tools\fluidsynth\bin\fluidsynth.exe` |
| MuseScore_General.sf3 | https://ftp.osuosl.org/pub/musescore/soundfont/MuseScore_General/ | `tools\soundfonts\MuseScore_General.sf3` |
| sfizz (tested with 1.2.3) | https://github.com/sfztools/sfizz/releases | `tools\sfizz\bin\sfizz_render.exe` |
| Dragonfly Reverb (tested with 3.2.10) | https://github.com/michaelwillis/dragonfly-reverb/releases | `tools\vst3\DragonflyPlateReverb.vst3` and the others |
| REAPER 7 | https://www.reaper.fm/download.php | Installed in its default place, or `tools\REAPER\reaper.exe` |

The sample libraries are all CC0 and live at https://github.com/sfzinstruments , one folder per library. Put them into `tools\sfz\` and keep the folder names:

| Folder | Instrument | Size |
|---|---|---|
| `Osiris_Piano` | Piano | 467 MB |
| `karoryfer.growlybass` | Electric bass | 182 MB |
| `karoryfer.black-and-blue-basses` | Electric bass, several tones | 1.1 GB |
| `dsmolken.double-bass` | Double bass | 276 MB |
| `karoryfer.emilyguitar` | Electric guitar, clean | 120 MB |
| `karoryfer-bigcat.cello` | Cello | 139 MB |
| `virtuosity_drums` | Acoustic drums | 1.4 GB |

Install only what you need; missing instruments are skipped. If a finished song uses sounds from MuseScore_General (ensemble strings, electric piano, organ, brass and so on), credit it in the song's description.

Installing the local listening models takes more steps; see section 5 of `.claude/skills/suno-producer/references/local-studio.md` (in Chinese, Claude can walk you through it).

If a tool is installed somewhere else, create `studio-tools.yaml` in the repository folder. `suno tools` prints the key names. For example:

```yaml
musescore: C:/Program Files/MuseScore 4/bin/MuseScore4.exe
```

<a id="trouble"></a>

## 7. Troubleshooting

Start with these two commands; both tell you what is missing. The first only looks and changes nothing. The second writes a file called `env-report.json`:

```powershell
.\install.cmd -NoDownload
& ".venv\Scripts\python.exe" ".claude\skills\suno-producer\scripts\sp.py" env
```

| What you see | What to do |
|---|---|
| “An Application Control policy has blocked this file” | Windows Smart App Control has blocked an unsigned module. `sp.py env` names it; only the five required packages matter. Do not turn Smart App Control off for this. Details are in `.claude/skills/suno-producer/references/software-stack.md` |
| A download fails during installation | Usually the network or a proxy. Run `install.cmd` again; finished parts are skipped |
| The installer stops because a SHA-256 does not match | The downloaded file differs from the list, and it was not used. Try another network; if it happens again, open an issue |
| Package installation says “No such file or directory” | The folder is too deep. Move it somewhere shorter and install again |
| Claude does not follow the production rules | Check that `.venv` exists and Git for Windows is installed. If the hooks cannot start, `CLAUDE.md` still loads the two rule files |
| You moved the folder | Run `install.cmd` again and agree to rebuild `.venv` |
| The script stops because Suno's page looks different | Suno changed its website. Paste by hand for now and open an issue with the output of `sp.py ego doctor` |

If that does not help, [open an issue](https://github.com/j0912hq7-Labs/suno-producer/issues/new/choose). Remove user names and accounts from logs first.

Before opening an issue you can run all the self-tests: `selftest`, `selftest-mcp`, `selftest-creative`, `selftest-upgrade`, `selftest-atoms`, `selftest-studio`, `selftest-post`, `selftest-ego`. `selftest-atoms` and `selftest-post` take about 9 minutes each, `selftest-ego` about 5. None of them touches your Suno account.

<a id="uninstall"></a>

## 8. Uninstall

**Back up first.** Your songs are in `projects\` inside this folder. Copy out what you want to keep.

Then delete the whole folder. The portable Python, ffmpeg, `.venv` and the environments and models from section 6 are all inside it and go with it.

These may remain outside the folder, but only if you used the feature:

| Place (you can paste it into the File Explorer address bar) | What it is | How to remove it |
|---|---|---|
| `%LOCALAPPDATA%\suno-runner` | The separate browser profile that `studio-export` uses when ego lite is not installed. **It contains your Suno sign-in** | Close that browser window, then delete the whole folder |
| `%USERPROFILE%\.cache\torch\hub\checkpoints\beat_this-final0.ckpt` | Beat-tracking weights for transcription, 81 MB | Delete this one file. Other files in the same folder may belong to other software |
| `%TEMP%\suno-reaper-render-cfg` | Temporary settings from rendering with REAPER | Delete it |

The installer leaves no pip cache behind. If you installed basic-pitch with uv, uv keeps its own cache and a Python 3.10 in your user folder. Other projects may use them; see uv's documentation if you want to clear them.

Two more things are not part of this folder: the Suno connection you added in Claude (run `claude mcp remove suno` in this folder before deleting it), and programs you installed yourself such as ego lite or REAPER (uninstall them in Windows Settings).

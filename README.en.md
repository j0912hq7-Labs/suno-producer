<h3 align="center"><a href="https://j0912hq7-labs.github.io/suno-producer/en.html"><picture><source type="image/avif" media="(prefers-color-scheme: dark) and (prefers-reduced-motion: no-preference)" srcset="readme/hero-en-dark.avif"><source media="(prefers-color-scheme: dark)" srcset="readme/hero-en-dark.webp"><source type="image/avif" media="(prefers-reduced-motion: no-preference)" srcset="readme/hero-en-light.avif"><img width="100%" src="readme/hero-en-light.webp" alt="Release-grade music in seconds: the title stands behind a living pool of liquid metal"></picture></a></h3>

<p align="center">Say what you want. It plans the song, writes the lyrics and the prompt, hands it to Suno,<br>then mixes, masters, checks and packs it on your computer.</p>

<p align="center"><a href="https://j0912hq7-labs.github.io/suno-producer/en.html"><picture><source media="(prefers-color-scheme: dark)" srcset="readme/go-site-en-dark.svg"><img height="40" src="readme/go-site-en-light.svg" alt="Open the website"></picture></a>&nbsp;&nbsp;<a href="#install"><picture><source media="(prefers-color-scheme: dark)" srcset="readme/go-install-en-dark.svg"><img height="40" src="readme/go-install-en-light.svg" alt="Three steps to install"></picture></a></p>

<p align="center"><a href="README.md"><picture><source media="(prefers-color-scheme: dark)" srcset="readme/lang-zh-off-dark.svg"><img height="30" src="readme/lang-zh-off-light.svg" alt="中文"></picture></a>&nbsp;<picture><source media="(prefers-color-scheme: dark)" srcset="readme/lang-en-on-dark.svg"><img height="30" src="readme/lang-en-on-light.svg" alt="English"></picture>&nbsp;<a href="README.ko.md"><picture><source media="(prefers-color-scheme: dark)" srcset="readme/lang-ko-off-dark.svg"><img height="30" src="readme/lang-ko-off-light.svg" alt="한국어"></picture></a></p>

<p align="center"><sub><a href="LICENSE">MIT (author’s work only)</a> · <a href="NOTICE.md">Scope and third-party notices</a></sub></p>

<p align="center"><sub>“Seconds” is the Suno generation step, and it depends on Suno's queue at the time. Post-production runs on your own computer and takes its own time: on the author's PC, a song of 2&nbsp;min&nbsp;57&nbsp;s took 1&nbsp;min&nbsp;13&nbsp;s to master, and 4&nbsp;min&nbsp;48&nbsp;s to upgrade the backing and remix. “Release-grade” means what can be measured, such as loudness and true peak. Whether it sounds good is up to your ears.</sub></p>

<br>

<h3><picture><source media="(prefers-color-scheme: dark)" srcset="readme/think-en-dark.svg"><img width="846" src="readme/think-en-light.svg" alt="Think · It thinks a few steps ahead"></picture></h3>

Prompting Suno directly is mostly luck. suno-producer turns a record label’s production process into rules and scripts that Claude follows step by step.

<p align="center"><picture><source media="(max-width: 600px) and (prefers-color-scheme: dark)" srcset="readme/flow-en-dark-s.svg"><source media="(max-width: 600px)" srcset="readme/flow-en-light-s.svg"><source media="(prefers-color-scheme: dark)" srcset="readme/flow-en-dark.svg"><img width="846" src="readme/flow-en-light.svg" alt="The eight steps of a song: say it, plan, prompt, generate, split, repair, join, measure"></picture></p>

- **It chooses before it writes.** 2,517 concrete musical choices and 66 genre profiles. It picks a set first, and gives a reason for every choice.
- **No two songs alike.** A ledger remembers what your recent songs used. When they overlap too much, it changes course.
- **Checked before it is sent.** Length, brackets, rhyme, line lengths, artist names, conflicting words: problems are fixed first. Afterwards it measures how much Suno actually followed.
- **Lyrics that make sense.** Every line has to read well before it is fitted to the beat. Rhyme and syllable checks for Chinese, English, Korean and Japanese.
- **One change at a time.** Least destructive first, three rounds at most. Every version is kept, so you can go back.
- **Everything handed over.** The song, instrumental, vocals, stems, MIDI, sheet music and a REAPER project.

<br>

<h3><picture><source media="(prefers-color-scheme: dark)" srcset="readme/write-en-dark.svg"><img width="846" src="readme/write-en-light.svg" alt="Write · One sentence grows into a full prompt"></picture></h3>

Style, lyrics, section tags and what to keep out, written in one go. It draws on a library of “atoms”: each one is a single concrete musical choice, in ten kinds, from energy and form to harmony and lyrics, 2,517 in all. Most are still marked “unverified”; only songs that have been listened to can confirm them.

<p align="center"><a href="https://j0912hq7-labs.github.io/suno-producer/en.html#write"><picture><source type="image/avif" media="(prefers-color-scheme: dark) and (prefers-reduced-motion: no-preference)" srcset="readme/record-dark.avif"><source media="(prefers-color-scheme: dark)" srcset="readme/record-dark.webp"><source type="image/avif" media="(prefers-reduced-motion: no-preference)" srcset="readme/record-light.avif"><img width="100%" src="readme/record-light.webp" alt="A record typeset from a prompt scatters into 2,517 drops of metal, stands as ten columns, spins back into a hand-drawn record, and turns to metal"></picture></a></p>

<details>
<summary><b>See an example</b></summary>
<br>

You say:

> Write a song about driving home late at night. Male voice, not too sad. Lyrics in Chinese.

What it hands to Suno (excerpt):

**Style**

```text
Warm clean tenor, close and dry in the verse, opening into stacked falsetto in the hook.
Alternative R&B at 92 BPM in A minor, a laid-back half-time pocket.
A muted guitar figure answers each line; sub bass holds back until the chorus.
Yearning at first, wide awake by the end.
Dry front-room vocal, long plate tail on the last word.
```

**Lyrics**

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

You can also start from music instead of words: it can write chords and melody as MIDI for Suno to build on.

</details>

<br>

<h3><picture><source media="(prefers-color-scheme: dark)" srcset="readme/split-en-dark.svg"><img width="846" src="readme/split-en-light.svg" alt="Split · One song, layer by layer"></picture></h3>

Stems come from Suno, and how many depends on the song. Without them, an optional tool splits it on your computer. It can also transcribe to MIDI, with a lead sheet, drum notation, tablature and a full score.

<p align="center"><a href="https://j0912hq7-labs.github.io/suno-producer/en.html#split"><picture><source type="image/avif" media="(prefers-color-scheme: dark) and (prefers-reduced-motion: no-preference)" srcset="readme/strands-dark.avif"><source media="(prefers-color-scheme: dark)" srcset="readme/strands-dark.webp"><source type="image/avif" media="(prefers-reduced-motion: no-preference)" srcset="readme/strands-light.avif"><img width="100%" src="readme/strands-light.webp" alt="One strand of metal parts into seven, swells into the waveforms of vocals, drums, bass, guitar, keys, strings and effects, plays through, and becomes one again"></picture></a></p>

<br>

<h3><picture><source media="(prefers-color-scheme: dark)" srcset="readme/fix-en-dark.svg"><img width="846" src="readme/fix-en-light.svg" alt="Repair · See inside, then repair"></picture></h3>

Measure first, then touch. Sibilance, breaths, low-end clashes and dull highs are treated only when they cross a line. Then it measures again, and undoes whatever got worse. 66 effects and 304 processing rules, 213 of which run directly, all on your own computer. Nothing is uploaded.

<p align="center"><a href="https://j0912hq7-labs.github.io/suno-producer/en.html#fix"><picture><source type="image/avif" media="(prefers-color-scheme: dark) and (prefers-reduced-motion: no-preference)" srcset="readme/lens-dark.avif"><source media="(prefers-color-scheme: dark)" srcset="readme/lens-dark.webp"><source type="image/avif" media="(prefers-reduced-motion: no-preference)" srcset="readme/lens-light.avif"><img width="100%" src="readme/lens-light.webp" alt="A lens moves over a metal record and shows the rings of sound inside"></picture></a></p>

Just ask Claude. To type it yourself, import the song and choose a take first, then run:

```powershell
.\.venv\Scripts\python.exe .claude\skills\suno-producer\scripts\sp.py post "song" --upgrade
```

<details>
<summary><b>Every step of post-production</b></summary>
<br>

- **Measure**: Loudness, true peak, dynamics, band balance, sibilance, breaths, clipping. What is fine stays untouched. `post`
- **Vocals**: De-essing, resonance control, level riding, compression, EQ, reverb, delay, synthesized harmonies. Tuning is off by default. `post`
- **Instruments**: Firmer bass, layered drums, sampled instruments playing the same part, restored highs. Each layer has its own switch. `post`
- **Mix and master**: −14.0 LUFS for the main version, true peak no higher than −1.0 dBTP. Sample rate as measured, never resampled. `post`
- **Checks**: True peak after encoding, mono fold-down, phone speakers, estimated playback loudness on each platform, all written into a report. `gates`
- **Transcription**: MIDI for each track, plus lead sheet, drums, bass, keys, tablature, chords, numbered notation and full score. `notes` `score`
- **Delivery**: WAV, FLAC, MP3, M4A, time-synced lyrics, a backing track that keeps the harmonies, 30- and 60-second cuts. `deliver`

The new version and the original are compared at the same loudness. If the numbers got worse, it recommends the original; you get both. The few steps that no number can judge are marked in the report and left to your ears.

</details>

Already have a song and only want to try the post-production? <a href="INSTALL.en.md"><b>INSTALL.en.md</b></a> has every step, starting from a single WAV.

<br>

<h3><picture><source media="(prefers-color-scheme: dark)" srcset="readme/news-en-dark.svg"><img width="846" src="readme/news-en-light.svg" alt="New · Post-production, rebuilt"></picture></h3>

Stem separation, transcription, chords and tuning all moved to more accurate methods. Before and after are scored on the same material, with known answers.

<p align="center"><picture><source media="(max-width: 600px) and (prefers-color-scheme: dark)" srcset="readme/rise-en-dark-s.svg"><source media="(max-width: 600px)" srcset="readme/rise-en-light-s.svg"><source media="(prefers-color-scheme: dark)" srcset="readme/rise-en-dark.svg"><img width="846" src="readme/rise-en-light.svg" alt="Scores before and after the upgrade: Four-stem split 9.8 → 11.7 dB; Transcription 0.68 → 0.94; Chords 0.72 → 0.92; Tuning 42.5 → 14.6 cents; Stem seams 56 → 0"></picture></p>

New effects run only when you name them: lead and backing split, dereverb, shimmer reverb, wah, sped-up and slowed versions.

<br>

<h3><picture><source media="(prefers-color-scheme: dark)" srcset="readme/together-en-dark.svg"><img width="846" src="readme/together-en-light.svg" alt="Together · This part is left for all of us"></picture></h3>

Local post-production is the newest part. The defaults are set, but they still need more people listening on their own songs. You can help without writing code.

<p align="center"><a href="https://j0912hq7-labs.github.io/suno-producer/en.html#together"><picture><source type="image/avif" media="(prefers-color-scheme: dark) and (prefers-reduced-motion: no-preference)" srcset="readme/wedge-dark.avif"><source media="(prefers-color-scheme: dark)" srcset="readme/wedge-dark.webp"><source type="image/avif" media="(prefers-reduced-motion: no-preference)" srcset="readme/wedge-light.avif"><img width="100%" src="readme/wedge-light.webp" alt="One piece of a metal record breaks open; inside the gap it is still a pencil sketch, and it slowly closes"></picture></a></p>

- **Listen.** Run it on your own song, compare both versions at the same loudness, and say which one you prefer and at which second something is wrong.
- **Send a number.** If you have finished songs in some genre, tell us their loudness and band balance. Numbers only, no audio.
- **Add a sound.** A new effect, a sampled instrument that is safe to use, or how vocals should be treated in your genre.
- **Check a score.** Try the transcription on a song whose notes you know, and see which instrument it gets wrong.
- **Install it.** Every computer is different. If it fails on yours, please say so. There is no macOS or Linux installer yet.

How to change and test the code is in <a href="CONTRIBUTING.md"><b>CONTRIBUTING.md</b></a>.

<p align="center"><a href="https://github.com/j0912hq7-Labs/suno-producer/issues/new/choose"><picture><source media="(prefers-color-scheme: dark)" srcset="readme/go-issue-en-dark.svg"><img height="40" src="readme/go-issue-en-light.svg" alt="Share an idea"></picture></a></p>

<br>

<a id="install"></a>

<h3><picture><source media="(prefers-color-scheme: dark)" srcset="readme/start-en-dark.svg"><img width="846" src="readme/start-en-light.svg" alt="Start · Install it, then say one sentence"></picture></h3>

1. **Get it onto your computer.**\
   Press the green Code button, choose Download ZIP and unpack it, or use `git clone`.
2. **Double-click `install.cmd`.**\
   It lists every download with its source and size and asks first. Programs and tools stay in this folder: no system changes, no administrator rights.
3. **Say one sentence.**\
   Open Claude Code in this folder and say “make a song, but show me the plan and lyrics first and don’t spend credits yet”. When you like what you see, tell it to generate.

You need 64-bit Windows 10 or 11, Claude Code, Git for Windows and a Suno account of your own. Suno’s newest flagship model, WAV downloads and commercial use require a paid plan, under Suno’s terms. Max Mode is on by default and doubles the credits; tell it if you would rather leave it off.

How to connect Suno, a walk through your first song, and the extra tools for separation and transcription are in <a href="INSTALL.en.md"><b>INSTALL.en.md</b></a>. The skill’s internal notes are written in Chinese; Claude reads them and answers in your language.

<details>
<summary><b>What has and has not been tested</b></summary>
<br>

- It has only run on Windows 11. Whole songs on a computer without a dedicated graphics card, transcription of rap, and splitting male and female duets have not been tested.
- Every post-production threshold is an unconfirmed assumption, and automatic transcription is a draft.
- Filling in and checking the form in your browser was tested on the real page; the automatic click on Create was only tested on a mock page. When Suno changes its website, the script may need to follow.
- Whether browser automation fits Suno’s terms is not settled. If that matters to you, use the official MCP, or paste the finished card by hand.

</details>

<br>

<p align="center">Stuck on a song? Open an issue, or find my WeChat on my profile page. Chinese, English and Korean are all fine.</p>

<p align="center"><a href="https://github.com/j0912hq7-Labs/suno-producer/issues/new/choose"><picture><source media="(prefers-color-scheme: dark)" srcset="readme/go-issue-en-dark.svg"><img height="40" src="readme/go-issue-en-light.svg" alt="Share an idea"></picture></a>&nbsp;&nbsp;<a href="https://j0912hq7-labs.github.io/j0912hq7-Labs/en.html#contact"><picture><source media="(prefers-color-scheme: dark)" srcset="readme/go-me-en-dark.svg"><img height="40" src="readme/go-me-en-light.svg" alt="My profile page"></picture></a></p>

<br>

## Copyright and licences

The [MIT licence](LICENSE) applies only to original work that j0912hq7-Labs owns and can license separately. Third-party materials retain their original licences and attribution requirements. Rights to songs generated with Suno depend on your plan and Suno’s terms. See [scope and third-party notices](NOTICE.md).

<p align="center"><sub>An independent project, not affiliated with or endorsed by Suno. The metal in the pictures is computed by this project; the seven waveforms come from a real song.</sub></p>

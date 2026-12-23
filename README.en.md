<h3 align="center"><a href="https://j0912hq7-labs.github.io/suno-producer/en.html"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/readme/title-en-dark.svg"><img width="846" src="docs/readme/title-en-light.svg" alt="Release-grade music in seconds"></picture></a></h3>

<p align="center">Say what you want. It plans the song, writes the lyrics and the prompt, hands it to Suno,<br>then mixes, masters, checks and packs it on your own computer.</p>

<p align="center"><a href="https://j0912hq7-labs.github.io/suno-producer/en.html"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/readme/go-site-en-dark.svg"><img height="40" src="docs/readme/go-site-en-light.svg" alt="Open the website"></picture></a>&nbsp;&nbsp;<a href="#install"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/readme/go-install-en-dark.svg"><img height="40" src="docs/readme/go-install-en-light.svg" alt="Install in three steps"></picture></a></p>

<p align="center"><a href="README.md"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/readme/lang-zh-off-dark.svg"><img height="30" src="docs/readme/lang-zh-off-light.svg" alt="中文"></picture></a>&nbsp;<picture><source media="(prefers-color-scheme: dark)" srcset="docs/readme/lang-en-on-dark.svg"><img height="30" src="docs/readme/lang-en-on-light.svg" alt="English"></picture>&nbsp;<a href="README.ko.md"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/readme/lang-ko-off-dark.svg"><img height="30" src="docs/readme/lang-ko-off-light.svg" alt="한국어"></picture></a></p>

<p align="center"><a href="https://j0912hq7-labs.github.io/suno-producer/en.html"><picture><source type="image/avif" media="(prefers-color-scheme: dark) and (prefers-reduced-motion: no-preference)" srcset="docs/readme/hero-dark.avif"><source media="(prefers-color-scheme: dark)" srcset="docs/readme/hero-dark.webp"><source type="image/avif" media="(prefers-reduced-motion: no-preference)" srcset="docs/readme/hero-light.avif"><img width="100%" src="docs/readme/hero-light.webp" alt="A plate of liquid metal ripples, settles into a record, and melts again"></picture></a></p>

<p align="center"><sub>“Seconds” is the Suno generation step, and it depends on Suno's queue at the time. Local work is extra: on the author's PC, a 45-second song took 13.9 seconds to master, and 39.7 to upgrade the backing and rebuild the mix from its stems. Allow about 8 to 10 minutes for a three-minute song.<br>“Release-grade” means what can be measured, such as loudness and true peak; whether it sounds good is still up to your ears. For commercial use, take the official download on a paid Suno plan and follow Suno's terms.</sub></p>

<br>

<h3 align="center"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/readme/why-en-dark.svg"><img width="846" src="docs/readme/why-en-light.svg" alt="It thinks a few steps ahead"></picture></h3>

<p align="center">Prompting Suno directly is mostly luck. suno-producer turns a record label’s production process into rules and scripts that Claude follows step by step.</p>

<p align="center"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/readme/flow-en-dark.svg"><img width="846" src="docs/readme/flow-en-light.svg" alt="The eight steps of a song: say it, plan, prompt, generate, split, repair, join, measure"></picture></p>

| On your own | With suno-producer |
| :--- | :--- |
| Ask for “a good R&B song” and hope for the best | Starts from a library of <b>2,517 concrete musical choices</b>, called atoms, across energy, form, harmony, lyrics, melody, production, rhythm, timbre, voice and texture. It picks a set before writing a word, guided by <b>66 genre profiles</b>, and gives a reason for every choice |
| Every song starts to sound like the last | Keeps a ledger of what your recent songs used, and changes course when they overlap too much |
| A long prompt that Suno ignores | Checks length, brackets, rhyme, line lengths, artist names and conflicting words before sending, and fixes what it finds. Afterwards it measures how much Suno actually followed |
| Lyrics bent out of shape to rhyme | Every line has to make sense before it is fitted to the beat. Rhyme and syllable checks for Chinese, English, Korean and Japanese |
| Pasting into the web page, box by box | Submits through Suno's official MCP if you have it connected. If not, it fills in the form in your browser, reads every field back, and clicks Create once |
| Something is off, so start over | Changes one thing at a time, least destructive first, three rounds at most. Every version is kept |
| A folder of stems and no idea what to do | One command mixes, masters and checks, then hands you the song, instrumental, vocals, stems and a REAPER project |

<p align="center"><sub>Nearly every atom is still marked “unverified”. They come from references and inference, and only songs that have been listened to can confirm them.</sub></p>

<br>

<h3 align="center"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/readme/write-en-dark.svg"><img width="846" src="docs/readme/write-en-light.svg" alt="One sentence grows into a prompt"></picture></h3>

<p align="center"><a href="https://j0912hq7-labs.github.io/suno-producer/en.html#write"><picture><source type="image/avif" media="(prefers-color-scheme: dark) and (prefers-reduced-motion: no-preference)" srcset="docs/readme/write-dark.avif"><source media="(prefers-color-scheme: dark)" srcset="docs/readme/write-dark.webp"><source type="image/avif" media="(prefers-reduced-motion: no-preference)" srcset="docs/readme/write-light.avif"><img width="86%" src="docs/readme/write-light.webp" alt="A record typeset from a prompt breaks into pixels, becomes ten columns made of 2,517 dots, spins back into a hand-drawn record, and turns to metal"></picture></a></p>

<p align="center">Style, lyrics, section tags and what to keep out, all in one go. An example. You say:</p>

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

<br>

<h3 align="center"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/readme/post-en-dark.svg"><img width="846" src="docs/readme/post-en-light.svg" alt="Post-production, on your own machine"></picture></h3>

<p align="center"><a href="https://j0912hq7-labs.github.io/suno-producer/en.html#split"><picture><source type="image/avif" media="(prefers-color-scheme: dark) and (prefers-reduced-motion: no-preference)" srcset="docs/readme/post-dark.avif"><source media="(prefers-color-scheme: dark)" srcset="docs/readme/post-dark.webp"><source type="image/avif" media="(prefers-reduced-motion: no-preference)" srcset="docs/readme/post-light.avif"><img width="86%" src="docs/readme/post-light.webp" alt="A record bursts into particles that land as seven waveforms (vocals, drums, bass, guitar, keys, strings, effects), spin back into a record, show the tracks inside, and close"></picture></a></p>

<p align="center">Once the song exists, repairing it, putting it back together and measuring it all happen on your own computer. Nothing is uploaded.<br>Just ask Claude. To type it yourself, import the song and choose a take first; this one command covers the first four steps in the table:</p>

```powershell
.\.venv\Scripts\python.exe .claude\skills\suno-producer\scripts\sp.py post "song" --upgrade
```

| Step | What it does | Command |
| :--- | :--- | :--- |
| <b>Measure</b> | Loudness, true peak, dynamics, band balance, sibilance, breaths, clipping. What is fine stays untouched | `post` |
| <b>Vocals</b> | De-essing, resonance control, level riding, compression, EQ, reverb, delay, synthesized harmonies. Tuning is off by default | `post` |
| <b>Instruments</b> | Firmer bass, layered drums, sampled instruments playing the same part, restored highs. Each layer has its own switch | `post` |
| <b>Mix and master</b> | −14.0 LUFS for the main version, true peak no higher than −1.0 dBTP. Sample rate as measured, never resampled | `post` |
| <b>Checks</b> | True peak after encoding, mono fold-down, phone speakers, estimated playback loudness on each platform, all written into a report | `gates` |
| <b>Transcription</b> | MIDI for each track, plus lead sheet, drums, bass, keys, tablature, chords, numbered notation and full score | `notes` `score` |
| <b>Delivery</b> | WAV, FLAC, MP3, M4A, time-synced lyrics, a TV mix (backing with harmonies), 30- and 60-second cuts | `deliver` |

<b>If it measures worse, it is undone.</b> Every step is measured again; the few that no number can judge are marked in the report and left to your ears. The new version and the original are compared at the same loudness, and if the numbers got worse, it recommends the original. You get both.<br>Already have a song and only want to try the post-production? <a href="INSTALL.en.md"><b>INSTALL.en.md</b></a> has every step, starting from a single WAV.

<br>

<h3 align="center"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/readme/join-en-dark.svg"><img width="846" src="docs/readme/join-en-light.svg" alt="Post is unfinished. Let’s finish it together"></picture></h3>

<p align="center"><a href="https://j0912hq7-labs.github.io/suno-producer/en.html#together"><picture><source type="image/avif" media="(prefers-color-scheme: dark) and (prefers-reduced-motion: no-preference)" srcset="docs/readme/join-dark.avif"><source media="(prefers-color-scheme: dark)" srcset="docs/readme/join-dark.webp"><source type="image/avif" media="(prefers-reduced-motion: no-preference)" srcset="docs/readme/join-light.avif"><img width="86%" src="docs/readme/join-light.webp" alt="A metal record with one piece missing; inside the gap it is still a pencil sketch"></picture></a></p>

<p align="center">Local post-production is the newest part. All 61 effects work. Of its 300 processing rules, 207 run directly; the rest need another command or work by hand.<br>The self-tests pass, but the default settings still need more people listening on their own songs.<br>You can help without writing code.</p>

- **Listen.** Run it on your own song, compare both versions at the same loudness, and say which one you prefer and at which second something is wrong
- **Send a number.** If you have finished songs in some genre, tell us their loudness and band balance. Numbers only, no audio
- **Add a sound.** A new effect, a sampled instrument that is safe to use, or how vocals should be treated in your genre
- **Check a score.** Try the transcription on a song whose notes you know, and see which instrument it gets wrong
- **Install it.** Every computer is different. If it fails on yours, please say so. There is no macOS or Linux installer yet

<p align="center"><a href="https://github.com/j0912hq7-Labs/suno-producer/issues/new/choose"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/readme/go-issue-en-dark.svg"><img height="40" src="docs/readme/go-issue-en-light.svg" alt="Share an idea"></picture></a></p>

<p align="center">How to change and test the code is in <a href="CONTRIBUTING.md"><b>CONTRIBUTING.md</b></a>.</p>

<br>

<h3 align="center"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/readme/no-en-dark.svg"><img width="846" src="docs/readme/no-en-light.svg" alt="Some things it will not do"></picture></h3>

<p align="center">No captcha bypass<br>No reading or exporting cookies<br>No removing Suno's watermark<br>No unofficial APIs; audio comes from official downloads only<br>Create is clicked once, and it asks before spending credits<br>Sign-in, payment and terms always stay with you</p>

<br>

<a id="install"></a>

<h3 align="center"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/readme/install-en-dark.svg"><img width="846" src="docs/readme/install-en-light.svg" alt="Three steps to install"></picture></h3>

1. **Get it onto your computer**\
   Press the green Code button, choose Download ZIP and unpack it, or use <code>git clone</code>.
2. **Double-click `install.cmd`**\
   It lists every download with its source and size and asks first. Programs and tools stay in this folder: no system changes, no administrator rights.
3. **Say one sentence**\
   Open Claude Code in this folder and say “make a song, but show me the plan and lyrics first and don’t spend credits yet”. When you like what you see, tell it to generate.

You need 64-bit Windows 10 or 11, Claude Code, Git for Windows and a Suno account of your own. Suno’s newest flagship model and WAV downloads require a paid plan. Max Mode is on by default and doubles the credits; tell it if you would rather leave it off.

How to connect Suno, a walk through your first song, and the extra tools for separation and transcription are in <a href="INSTALL.en.md"><b>INSTALL.en.md</b></a>. The skill’s internal notes are written in Chinese; Claude reads them and answers in your language.

> [!NOTE]
> <b>What has and has not been tested</b>\
> It has only run on Windows 11. Every post-production threshold is an unconfirmed assumption, and automatic transcription is a draft.
>
> Filling in and checking the form in your browser was tested on the real page; the automatic click on Create was only tested on a mock page. When Suno changes its website, the script may need to follow. Whether browser automation fits Suno’s terms is not settled. If that matters to you, use the official MCP, or paste the finished card by hand.

<br>

<h3 align="center"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/readme/chat-en-dark.svg"><img width="846" src="docs/readme/chat-en-light.svg" alt="Stuck on a song? Talk to me"></picture></h3>

<p align="center">Open an issue, or find my WeChat on my profile page. Chinese, English and Korean are all fine.</p>

<p align="center"><a href="https://github.com/j0912hq7-Labs/suno-producer/issues/new/choose"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/readme/go-issue-en-dark.svg"><img height="40" src="docs/readme/go-issue-en-light.svg" alt="Share an idea"></picture></a>&nbsp;&nbsp;<a href="https://j0912hq7-labs.github.io/j0912hq7-Labs/en.html#contact"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/readme/go-me-en-dark.svg"><img height="40" src="docs/readme/go-me-en-light.svg" alt="My profile page"></picture></a></p>

<br>

<p align="center"><sub>An independent project, not affiliated with or endorsed by Suno. The record in the animations is a 3D render computed by this project; the seven waveforms come from a real song. No licence has been chosen yet, see <a href="NOTICE.md">NOTICE.md</a>.</sub></p>

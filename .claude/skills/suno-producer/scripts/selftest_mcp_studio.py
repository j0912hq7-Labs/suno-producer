"""Offline automated regression tests for MCP I/O, offline lyrics, smart cuts, 12-stem takes, and cleanup (sp.py selftest-mcp)."""
from __future__ import annotations

import csv
import io
import json
import os
import struct
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

import numpy as np
import soundfile as sf

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import common  # noqa: E402
import cut_audio  # noqa: E402
import finish  # noqa: E402
import ingest_audio  # noqa: E402
import lyric_tools  # noqa: E402
import mcp_io  # noqa: E402
import new_project  # noqa: E402
import sp  # noqa: E402
import stems_build  # noqa: E402
import studio_export  # noqa: E402
import temp_cleanup  # noqa: E402
from common import utf8_stdio  # noqa: E402


def _make_wav_bytes(*, sr: int = 44100, sec: float = 1.5, freq: float = 220.0, subtype: str = "PCM_24") -> bytes:
    n = int(round(sr * sec))
    t = np.arange(n, dtype=np.float64) / sr
    sig = (0.3 * np.sin(2.0 * np.pi * freq * t)).astype(np.float32)
    stereo = np.stack([sig, sig], axis=1)
    buf = io.BytesIO()
    sf.write(buf, stereo, sr, format="WAV", subtype=subtype)
    return buf.getvalue()


def _make_min_midi_bytes() -> bytes:
    track = b"\x00\x90\x3c\x40\x60\x80\x3c\x00\x00\xff\x2f\x00"
    hdr = b"MThd" + struct.pack(">IHHH", 6, 0, 1, 480)
    trk = b"MTrk" + struct.pack(">I", len(track)) + track
    return hdr + trk


class _FakeResp:
    def __init__(self, status: int, body: bytes, final_url: str, headers: dict[str, str] | None = None):
        self.status = status
        self._buf = io.BytesIO(body)
        self._url = final_url
        self.headers = headers or {}

    def getcode(self) -> int:
        return self.status

    def geturl(self) -> str:
        return self._url

    def read(self, n: int = -1) -> bytes:
        return self._buf.read(n)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class _MockOpener:
    """In-memory HTTPS transport stub reusing mcp_io redirect handlers."""

    def __init__(self, *, allow_redirects: bool = True, allowed_hosts=mcp_io.DEFAULT_FETCH_HOSTS):
        self.requests: list[dict] = []
        self.routes: dict[str, tuple[int, bytes, dict[str, str]]] = {}
        self.redirects: dict[str, str] = {}
        self.redir_handler = (
            mcp_io._AllowlistRedirectHandler(allowed_hosts, check_dns=False)
            if allow_redirects
            else mcp_io._NoRedirectHandler()
        )

    def open(self, req: urllib.request.Request, timeout: float = 30.0):  # noqa: ARG002
        url = req.full_url
        body = bytes(req.data or b"")
        self.requests.append({"url": url, "method": req.get_method(), "headers": dict(req.header_items()), "body": body})
        hops = 0
        while url in self.redirects:
            target = self.redirects[url]
            req = self.redir_handler.redirect_request(req, None, 302, "Found", {}, target)
            url = req.full_url
            hops += 1
            if hops > 10:
                raise RuntimeError("too many mock redirects")
        if url not in self.routes:
            raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
        code, payload, hdrs = self.routes[url]
        if code >= 400:
            raise urllib.error.HTTPError(url, code, "Error", hdrs, io.BytesIO(payload))
        return _FakeResp(code, payload, url, hdrs)


def _run_checks() -> list[tuple[str, bool, str]]:
    results: list[tuple[str, bool, str]] = []

    def chk(name: str, ok: bool, detail: str = "") -> None:
        results.append((name, bool(ok), detail))

    old_suno_root = common.SUNO_ROOT
    old_proj_dir = common.PROJECTS_DIR
    old_env_suno_root = os.environ.get("SUNO_ROOT")
    with tempfile.TemporaryDirectory(prefix="suno-mcp-selftest-") as td:
        root = Path(td)
        common.SUNO_ROOT = root
        common.PROJECTS_DIR = root / "projects"
        os.environ["SUNO_ROOT"] = str(root)
        try:
            # 0. new_project baseline
            rc_new = new_project.main(["demo-mcp", "--genre", "pop-mandopop", "--mode", "B", "--atoms"])
            proj = root / "projects" / "demo-mcp"
            chk("new_project 创建临时测试项目", rc_new == 0 and (proj / "project.json").is_file(), f"rc={rc_new}")

            # 1. mcp-upload (allowlist + --spec-json + --project idempotent PUT + MIDI POST fields-before-file + <=256KB)
            up_op = _MockOpener(allow_redirects=False)
            good_wav = root / "stem_seed.wav"
            good_wav.write_bytes(_make_wav_bytes(sr=44100, sec=1.6, freq=330.0))
            put_url = "https://s3.us-east-1.amazonaws.com/suno-upload/test.wav?X-Amz-Signature=SECRET999"
            up_op.routes[put_url] = (200, b"", {})

            # Host allowlist must block non-Suno hosts and IP literals on upload
            up_blocked_evil = False
            up_blocked_ip = False
            try:
                mcp_io.upload_one(good_wav, "https://evil.example.com/u.wav", opener=up_op)
            except mcp_io.TransportError:
                up_blocked_evil = True
            try:
                mcp_io.upload_one(good_wav, "https://127.0.0.1/u.wav", opener=up_op)
            except mcp_io.TransportError:
                up_blocked_ip = True

            # CLI --spec-json (wrapped in MCP content[].text envelope) + --project
            up_spec = root / "upload_spec.json"
            up_spec.write_text(json.dumps({
                "content": [{"type": "text", "text": json.dumps({"upload_id": "sess-001", "upload_url": put_url})}]
            }), encoding="utf-8")
            rc_up1 = mcp_io.upload_main([str(good_wav), "--spec-json", str(up_spec), "--project", str(proj)], opener=up_op)
            rc_up2 = mcp_io.upload_main([str(good_wav), "--spec-json", str(up_spec), "--project", str(proj)], opener=up_op)
            receipt_data = json.loads((proj / "01_analysis" / "mcp-upload-receipts.json").read_text(encoding="utf-8"))
            receipt_txt = json.dumps(receipt_data, ensure_ascii=False)
            r_entry = next(iter(receipt_data["uploads"].values()))
            chk(
                "mcp-upload 域名白名单 + --spec-json/--project PUT、签名脱敏与幂等跳过",
                up_blocked_evil
                and up_blocked_ip
                and rc_up1 == 0
                and rc_up2 == 0
                and len(up_op.requests) == 1
                and "SECRET999" not in receipt_txt
                and r_entry["file"] == "stem_seed.wav"
                and "\\" not in r_entry["file"],
                f"req={len(up_op.requests)} file={r_entry['file']}",
            )

            mid_file = root / "chords.mid"
            mid_file.write_bytes(_make_min_midi_bytes())
            mid_url = "https://cdn1.suno.ai/midi-upload?token=TOK123"
            up_op.routes[mid_url] = (204, b"", {})
            res_mid = mcp_io.upload_one(
                mid_file,
                mid_url,
                kind="midi",
                upload_fields={"key": "uploads/chords.mid", "policy": "abc"},
                session_id=12345,
                opener=up_op,
            )
            mid_body = up_op.requests[-1]["body"]
            idx_key = mid_body.find(b'name="key"')
            idx_file = mid_body.find(b'name="file"')
            chk(
                "mcp-upload MIDI multipart 字段顺序 (fields 先于 file)",
                res_mid["method"] == "POST" and 0 <= idx_key < idx_file,
                f"method={res_mid['method']} key={idx_key} file={idx_file}",
            )

            big_mid = root / "too_big.mid"
            big_mid.write_bytes(b"MThd" + b"\x00" * (mcp_io.MAX_MIDI_BYTES + 100))
            mid_rejected = False
            try:
                mcp_io.upload_one(big_mid, mid_url, kind="midi", opener=up_op)
            except mcp_io.TransportError:
                mid_rejected = True
            chk("mcp-upload 拒绝超过 256 KB 的 MIDI", mid_rejected)

            # 2. mcp-fetch (CLI --spec-json credit gate + lossless + dedup/_2 + redirects + corrupt wav + batch routing)
            dl_dir = proj / "inbox"
            wav44 = _make_wav_bytes(sr=44100, sec=1.2, freq=440.0, subtype="PCM_24")
            wav_diff = _make_wav_bytes(sr=44100, sec=1.2, freq=520.0, subtype="PCM_24")
            dl_url = "https://cdn1.suno.ai/song1.wav?sig=DLSECRET"
            diff_url = "https://cdn1.suno.ai/song1_diff.wav"
            bad_host_url = "https://untrusted.example.org/song1.wav"
            html_url = "https://cdn1.suno.ai/login.wav"
            corrupt_url = "https://cdn1.suno.ai/corrupt.wav"
            redir_src = "https://cdn1.suno.ai/hop1.wav"
            redir_evil = "https://cdn1.suno.ai/evil_redir.wav"

            fetch_op = _MockOpener(allow_redirects=True)
            fetch_op.routes[dl_url] = (200, wav44, {"Content-Type": "audio/wav", "Content-Length": str(len(wav44))})
            fetch_op.routes[diff_url] = (200, wav_diff, {"Content-Type": "audio/wav"})
            fetch_op.routes[html_url] = (200, b"<!doctype html><html>error</html>", {"Content-Type": "text/html"})
            fetch_op.routes[corrupt_url] = (200, b"RIFF\x10\x00\x00\x00WAVEfmt_CORRUPT_DATA", {"Content-Type": "audio/wav"})
            fetch_op.redirects[redir_src] = dl_url
            fetch_op.redirects[redir_evil] = bad_host_url

            # Test --spec-json requires_credit gate
            credit_spec = root / "dl_credit.json"
            credit_spec.write_text(json.dumps({"status": "requires_credit", "id": "11112222-3333"}), encoding="utf-8")
            rc_credit = mcp_io.fetch_main(["--spec-json", str(credit_spec), "--project", str(proj)], opener=fetch_op)

            dl_spec = root / "dl_spec.json"
            dl_spec.write_text(json.dumps({
                "structuredContent": {"id": "11112222-aaaa-bbbb", "title": "My Song", "download_url": dl_url}
            }), encoding="utf-8")
            rc_dl = mcp_io.fetch_main(["--spec-json", str(dl_spec), "--project", str(proj)], opener=fetch_op)
            f1_path = dl_dir / "My-Song_11112222.wav"
            sfi = sf.info(str(f1_path))
            f1_report = json.loads((dl_dir / "mcp-fetch-report.json").read_text(encoding="utf-8"))
            chk(
                "mcp-fetch --spec-json 额度门禁与原样保真落盘 (44100 Hz / PCM_24 / 相对路径)",
                rc_credit == 2
                and rc_dl == 0
                and f1_path.is_file()
                and f1_path.read_bytes() == wav44
                and sfi.samplerate == 44100
                and sfi.subtype == "PCM_24"
                and f1_report["items"][0]["path"] == f1_path.name
                and "\\" not in f1_report["items"][0]["path"],
                f"rc_credit={rc_credit} sr={sfi.samplerate} sub={sfi.subtype}",
            )

            f_dup = mcp_io.fetch_one(redir_src, dl_dir, filename=f1_path.name, opener=fetch_op)
            f_nc = mcp_io.fetch_one(diff_url, dl_dir, filename=f1_path.name, opener=fetch_op)
            chk(
                "mcp-fetch 重定向同哈希去重与异内容不覆盖改名 (_2)",
                f_dup["status"] == "dedup_existing" and f_nc["status"] == "downloaded" and f_nc["file"].endswith("_2.wav"),
                f"dup={f_dup['status']} nc={f_nc['file']}",
            )

            blocked_flags = []
            for test_u in (bad_host_url, "http://cdn1.suno.ai/a.wav", html_url, redir_evil, corrupt_url, "https://cdn1.suno.ai:8443/a.wav"):
                blocked = False
                try:
                    mcp_io.fetch_one(test_u, dl_dir, opener=fetch_op, retries=0)
                except mcp_io.TransportError:
                    blocked = True
                blocked_flags.append(blocked)
            # Test redirect loop cap strictly with _AllowlistRedirectHandler
            fetch_op.redirects["https://cdn1.suno.ai/loop_a.wav"] = "https://cdn1.suno.ai/loop_b.wav"
            fetch_op.redirects["https://cdn1.suno.ai/loop_b.wav"] = "https://cdn1.suno.ai/loop_a.wav"
            loop_blocked = False
            try:
                mcp_io.fetch_one("https://cdn1.suno.ai/loop_a.wav", dl_dir, opener=fetch_op, retries=0)
            except mcp_io.TransportError:
                loop_blocked = True
            chk("mcp-fetch SSRF/非443/重定向环路/HTML/损坏音频拦截", all(blocked_flags) and loop_blocked, f"{blocked_flags} loop={loop_blocked}")

            # Test mixed batch routing (full mix -> inbox/, Take 1+2 stems -> inbox/stems/ with (Take N))
            mix_b = _make_wav_bytes(sr=44100, sec=1.2, freq=210.0)
            st1_b = _make_wav_bytes(sr=44100, sec=1.2, freq=230.0)
            st2_b = _make_wav_bytes(sr=44100, sec=1.2, freq=250.0)
            fetch_op.routes["https://cdn1.suno.ai/batch_mix.wav"] = (200, mix_b, {"Content-Type": "audio/wav"})
            fetch_op.routes["https://cdn1.suno.ai/batch_st1.wav"] = (200, st1_b, {"Content-Type": "audio/wav"})
            fetch_op.routes["https://cdn1.suno.ai/batch_st2.wav"] = (200, st2_b, {"Content-Type": "audio/wav"})
            batch_json = root / "batch_dl.json"
            batch_json.write_text(json.dumps({
                "items": [
                    {"url": "https://cdn1.suno.ai/batch_mix.wav", "clip_id": "bbbb1111", "title": "Batch Full"},
                    {"url": "https://cdn1.suno.ai/batch_st1.wav", "clip_id": "st1", "role": "drums", "take": 1},
                    {"url": "https://cdn1.suno.ai/batch_st2.wav", "clip_id": "st2", "stem_type": "drums", "take": 2},
                ]
            }), encoding="utf-8")
            rc_batch = mcp_io.fetch_main(["--batch", str(batch_json), "--project", str(proj)], opener=fetch_op)
            chk(
                "mcp-fetch 批量区分整曲 (inbox/) 与双套分轨 (inbox/stems/drums (Take 1|2))",
                rc_batch == 0
                and (dl_dir / "Batch-Full_bbbb1111.wav").is_file()
                and (dl_dir / "stems" / "drums (Take 1).wav").is_file()
                and (dl_dir / "stems" / "drums (Take 2).wav").is_file(),
                f"rc={rc_batch}",
            )

            # Clean test inbox audio before 12-stem ingest test
            for fp in list(dl_dir.rglob("*.wav")):
                fp.unlink()

            # 3. library-sync (MCP content[].text envelope + sibling clips & stems)
            lib_json = root / "lib.json"
            lib_inner = {
                "items": [{
                    "id": "aaaaaaaa-1111-2222-3333-444455556666",
                    "title": "Cloud Take",
                    "status": "complete",
                    "song_url": "https://suno.com/song/aaaaaaaa-1111-2222-3333-444455556666",
                    "created_at": "2026-12-02T01:00:00Z",
                    "metadata": {"model": "v6", "style": "Mandopop, 96 BPM", "negative_style": "noise", "max_mode": False,
                                 "controls": {"variety": 0, "weirdness": 0.5}},
                }],
                "stems": [{"audio_id": "st-drum-1", "stem_type": "drums", "take": 1, "status": "complete"}],
            }
            lib_json.write_text(json.dumps({"content": [{"type": "text", "text": json.dumps(lib_inner)}]}), encoding="utf-8")
            dl_plan_json = root / "dl_plan.json"
            rc_lib = mcp_io.library_main([str(lib_json), "--project", str(proj), "--plan-downloads", str(dl_plan_json), "--format", "wav"])
            dl_plan = json.loads(dl_plan_json.read_text(encoding="utf-8"))
            with open(proj / "04_takes" / "takes.csv", "r", encoding="utf-8-sig", newline="") as fh:
                takes_rows = list(csv.DictReader(fh))
            chk(
                "library-sync 解包 MCP 信封、保留同级 stems 并生成 takes.csv + 下载清单",
                rc_lib == 0
                and len(takes_rows) == 3
                and any(r["notes"] == "via MCP" for r in takes_rows)
                and dl_plan["count"] == 2
                and dl_plan["items"][1].get("role") == "drums"
                and dl_plan["items"][1].get("take") == 1,
                f"rc={rc_lib} rows={len(takes_rows)} plan={dl_plan['count']}",
            )

            # 4. cut --smart-segments (true RMS valley + >=1.0s tail rebalance + sample-exact 0 fade/snap)
            sr = 22050
            parts = []
            for p_idx in range(3):
                t_tone = np.arange(int(sr * 1.4)) / sr
                parts.append((0.35 * np.sin(2.0 * np.pi * (220 + p_idx * 40) * t_tone)).astype(np.float32))
                if p_idx < 2:
                    parts.append(np.zeros(int(sr * 0.4), dtype=np.float32))
            mono_phrase = np.concatenate(parts)
            phrase_wav = root / "phrases.wav"
            sf.write(phrase_wav, np.stack([mono_phrase, mono_phrase], axis=1), sr, subtype="PCM_24")
            smart_dir = root / "smart_out"
            rc_cut = cut_audio.main([str(phrase_wav), "--smart-segments", "--target-len", "1.6", "--max-seg-len", "2.1",
                                     "--search-win", "0.5", "--overlap-ms", "0", "--out", str(smart_dir)])
            cut_man = json.loads((smart_dir / "cut.json").read_text(encoding="utf-8"))
            # Gaps sit at [1.4, 1.8] and [3.2, 3.6]; cuts must land inside those gaps!
            gap1 = cut_man["items"][0]["nominal_end_s"]
            gap2 = cut_man["items"][1]["nominal_end_s"]
            cuts_tail = cut_audio.plan_low_energy_cuts(np.zeros(int(sr * 35.2), dtype=np.float64), sr, 30.0, 34.5, 5.0)
            tail_segs = [cuts_tail[i] - cuts_tail[i - 1] for i in range(1, len(cuts_tail))]
            chk(
                "cut --smart-segments 命中静音谷底、默认零淡入并重平衡避免 <1s 尾段",
                rc_cut == 0
                and len(cut_man["items"]) == 3
                and (1.40 <= gap1 <= 1.80)
                and (3.20 <= gap2 <= 3.60)
                and all(not it["ops"] for it in cut_man["items"])
                and all(seg >= 1.0 - 1e-3 for seg in tail_segs),
                f"g1={gap1:.3f} g2={gap2:.3f} tail_segs={[round(x, 2) for x in tail_segs]}",
            )
            rc_micro = cut_audio.main([str(phrase_wav), "--smart-segments", "--target-len", "0.4", "--out", str(root / "bad_out")])
            err_len = False
            try:
                cut_audio._validate_smart_cuts([0.0, 0.7, 5.0], 5.0, 4.5)
            except cut_audio.CutValidationError:
                err_len = True
            chk("cut --smart-segments 拒绝 <1s 微碎片并校验最小段长", rc_micro == 2 and err_len)

            # 5. ingest --stem-take 1 persisted for finish() + instrumental_with_bgv + fast zero-decode cache
            stems_inbox = proj / "inbox" / "stems"
            stems_inbox.mkdir(parents=True, exist_ok=True)
            roles12 = ["Vocals", "Backing Vocals", "Drums", "Percussion", "Bass", "Guitar",
                       "Keyboard", "Strings", "Brass", "Woodwinds", "Synth", "FX"]
            for idx, rname in enumerate(roles12, 1):
                (stems_inbox / f"{idx:02d}_{rname} (Take 1).wav").write_bytes(
                    _make_wav_bytes(sr=44100, sec=1.2, freq=150.0 + idx * 19.0, subtype="PCM_24")
                )
                (stems_inbox / f"{idx:02d}_{rname} (Take 2).wav").write_bytes(
                    _make_wav_bytes(sr=44100, sec=1.2, freq=157.0 + idx * 19.0, subtype="PCM_24")
                )
            # Put a full mix whose filename itself has (Take 2) in inbox root: must NOT be excluded by --stem-take 1!
            mix_take2_bytes = _make_wav_bytes(sr=44100, sec=1.2, freq=110.0, subtype="PCM_24")
            (dl_dir / "My Song (Take 2).wav").write_bytes(mix_take2_bytes)

            spec = ingest_audio.ingest(proj, stem_take=1)
            pj_after = common.read_json(proj / "project.json", {})
            # Re-ingest without passing stem_take (like finish.py does): persisted stem_take=1 must keep it unblocked!
            spec_re = ingest_audio.ingest(proj)
            rep1 = stems_build.build(proj, reuse_cache=False)
            rep2 = stems_build.build(proj, reuse_cache=True)
            res_fin = finish.finish(proj, None, None, None, None)
            chk(
                "ingest --stem-take 1 持久化、finish 无冲突重入、不误杀整曲与缓存零解码复用",
                not spec["blocking"]
                and not spec_re["blocking"]
                and pj_after.get("stem_take") == 1
                and spec["summary"]["n_mix"] == 1
                and spec["summary"]["n_stems"] == 12
                and spec["summary"]["n_excluded"] == 12
                and (proj / "06_mix" / "instrumental_with_bgv.wav").is_file()
                and rep1["cached"] is False
                and rep2["cached"] is True
                and res_fin.get("steps", {}).get("ingest", {}).get("n_stems") == 12,
                f"stems={spec['summary'].get('n_stems')} mix={spec['summary'].get('n_mix')} cached={rep2.get('cached')}",
            )

            # 6. lyrics offline tools (spacing, ordinals, scoped normalize + trim-style splice)
            jp_out = lyric_tools.convert_cantonese("[Chorus]\n海阔天空love\n<!-- keep -->", keep_tones=True)
            py_out = lyric_tools.convert_mandarin("第一天重逢爱你baby", tone_style="mark")
            homo = lyric_tools.inspect_homophones("[Chorus]\n重逢好想你(气声)\n重重")
            card_in = (
                "## Settings\n- Variety: Off\n- Personalize: OFF\n\n"
                "## Style\nUK garage, tight drums, FX texture, EQ focus, late night glow, extra pad\n\n"
                "## Lyrics\n【Verse 1】\nCalling API now, OH baby\n"
            )
            norm = lyric_tools.normalize_card_text(card_in, trim_style=40)
            chk(
                "lyrics 粤拼/普通话序数与中英间距/重复字上下文/Scoped Normalize 完整卡",
                "hoi2 fut3 tin1 hung1 love" in jp_out
                and "dì yī" in py_out
                and "chóng féng ài nǐ baby" in py_out
                and homo["polyphone_count"] >= 3
                and len(homo["tone33_endings"]) >= 1
                and len(homo["stage_parens"]) == 1
                and "UK garage" in norm["text"]
                and "Personalize: OFF" in norm["text"]
                and "[Verse 1]" in norm["text"]
                and "A.P.I." in norm["text"]
                and ", OH baby" in norm["text"]
                and norm["budgets"]["style"]["chars"] <= 40,
                f"jp={jp_out!r} py={py_out!r} sb={norm['budgets']['style']['chars']}",
            )

            # 6b. lyrics: 无 `## ` 小节时 --trim-style 不裁剪；缩写加点只限无元音或 2–3 字母，标题行不动
            plain_lyrics = "[Verse]\n" + "这是一句很长很长的歌词，不能被当成 Style 截掉。" * 4
            norm_plain = lyric_tools.normalize_card_text(plain_lyrics, trim_style=20)
            norm_acr = lyric_tools.normalize_card_text(
                "# API LOVE SONG\n[Verse]\nBABY KISS NASA call the UFO, HTML on MTV\n"
            )
            acr_txt = norm_acr["text"]
            chk(
                "lyrics 无小节文本不裁剪只告警、缩写加点不误伤普通词与标题行",
                norm_plain["text"] == plain_lyrics
                and any("--trim-style" in w for w in norm_plain["warnings"])
                and acr_txt.splitlines()[0] == "# API LOVE SONG"
                and "BABY KISS NASA" in acr_txt
                and "U.F.O." in acr_txt
                and "H.T.M.L." in acr_txt
                and "M.T.V." in acr_txt,
                f"acr={acr_txt!r}",
            )

            # 6c. stems_build 只删上次报告登记过、这次不再产出的派生 WAV，用户放进 06_mix 的 .wav 不动
            mix_dir = proj / "06_mix"
            user_wav = mix_dir / "my_own_mix.wav"
            user_wav.write_bytes(_make_wav_bytes(sec=1.1))
            stale_wav = mix_dir / "bus_retired.wav"
            stale_wav.write_bytes(_make_wav_bytes(sec=1.1))
            rep_path = mix_dir / "stems-report.json"
            rep_old = json.loads(rep_path.read_text(encoding="utf-8"))
            rep_old.setdefault("outputs", {})["bus_retired"] = {"file": str(stale_wav)}
            rep_path.write_text(json.dumps(rep_old, ensure_ascii=False), encoding="utf-8")
            rep3 = stems_build.build(proj, reuse_cache=False)
            chk(
                "stems 清理只删旧报告登记的派生 WAV、保留用户文件",
                user_wav.is_file()
                and not stale_wav.exists()
                and (mix_dir / "instrumental.wav").is_file()
                and "bus_retired" not in rep3["outputs"],
                f"user={user_wav.is_file()} stale={stale_wav.exists()}",
            )

            # 6d. library-sync：列表输入一条都解析不出时与 dict 一样退出 2
            bad_list = root / "lib_bad_list.json"
            bad_list.write_text(json.dumps([{"foo": 1}, {"bar": 2}]), encoding="utf-8")
            good_list = root / "lib_good_list.json"
            good_list.write_text(json.dumps([{"id": "abc12345", "title": "T", "status": "complete"}]), encoding="utf-8")
            chk(
                "library-sync 列表输入零条目时退出 2",
                mcp_io.library_main([str(bad_list)]) == 2 and mcp_io.library_main([str(good_list)]) == 0,
            )

            # 7. cleanup CLI + fail-closed execution + strict _archive/<ts>/{05_stems,06_mix} protection
            stale_tmp = proj / "inbox" / ".stale_tmp.partial"
            stale_tmp.write_bytes(b"partial")
            arc_stems = proj / "_archive" / "20261202-000001" / "05_stems" / "old.wav"
            arc_stems.parent.mkdir(parents=True, exist_ok=True)
            arc_stems.write_bytes(b"old-stems")
            arc_master = proj / "_archive" / "20261202-000001" / "07_master" / "old_master.wav"
            arc_master.parent.mkdir(parents=True, exist_ok=True)
            arc_master.write_bytes(b"precious-old-master")
            master_keep = proj / "07_master" / "master.wav"
            master_keep.parent.mkdir(parents=True, exist_ok=True)
            master_keep.write_bytes(b"real-master")
            outside_keep = root / "suno-outside-keep.txt"
            outside_keep.write_text("do not delete", encoding="utf-8")

            # Positional CLI scan (`sp.py cleanup demo-mcp`) + tampered fail-closed execute
            rc_scan = temp_cleanup.main(["demo-mcp", "--min-age-hours", "0"])
            plan_file = proj / "01_analysis" / "cleanup-plan.json"
            clean_plan = json.loads(plan_file.read_text(encoding="utf-8"))
            tampered_plan = dict(clean_plan)
            tampered_plan["items"] = list(clean_plan["items"]) + [
                {"path": "07_master/master.wav"},
                {"path": "_archive/20261202-000001/07_master/old_master.wav"},
                {"path": str(outside_keep)},
            ]
            res_fail_closed = temp_cleanup.execute(proj, tampered_plan)
            stale_before_exec = stale_tmp.exists()
            # Clean execution via positional `--execute` (reads 01_analysis/cleanup-plan.json)
            rc_exec = temp_cleanup.main(["demo-mcp", "--execute", "--min-age-hours", "0"])
            chk(
                "cleanup Fail-Closed 拒删篡改计划并仅清理允许项、永不动归档/现行母带",
                rc_scan == 0
                and res_fail_closed["ok"] is False
                and res_fail_closed["aborted_on_rejected"] is True
                and res_fail_closed["deleted"] == 0
                and len(res_fail_closed["rejected"]) == 3
                and stale_before_exec
                and rc_exec == 0
                and not stale_tmp.exists()
                and not arc_stems.exists()
                and arc_master.exists()
                and master_keep.exists()
                and outside_keep.exists(),
                f"fail_del={res_fail_closed['deleted']} rej={len(res_fail_closed['rejected'])} rc_exec={rc_exec}",
            )

            # 8. mcp-payload (Mode C payload compiler + CB-22 / Max Mode gate)
            mc_card = root / "mode_c_card.md"
            mc_card.write_text(
                "## Title\nMode C Demo\n\n"
                "## Style\n<!-- comment -->\nIndie Pop, warm analog synth, 118 BPM, male vocal\n\n"
                "## Exclude\nEDM, trap hi-hats\n\n## Lyrics\n[Verse 1]\nLine one\n\n"
                "## Settings\n- Model: latest-flagship\n- Variety: Off\n- Weirdness: 50\n- Style Influence: 50\n- Vocal Gender: Male\n- Max Mode: On\n",
                encoding="utf-8",
            )
            p_mc = mcp_io.build_mcp_payload(mc_card, slug_base="mode-c-demo")
            p_mc_off_flag = mcp_io.build_mcp_payload(mc_card, slug_base="mode-c-demo", no_max_mode=True)
            mc_off_card = root / "mode_c_card_off.md"
            mc_off_card.write_text(mc_card.read_text(encoding="utf-8").replace("- Max Mode: On", "- Max Mode: Off"), encoding="utf-8")
            p_mc_off = mcp_io.build_mcp_payload(mc_off_card, slug_base="mode-c-demo")
            mc_none_card = root / "mode_c_card_none.md"
            mc_none_card.write_text(mc_card.read_text(encoding="utf-8").replace("- Max Mode: On\n", ""), encoding="utf-8")
            p_mc_none = mcp_io.build_mcp_payload(mc_none_card, slug_base="mode-c-demo")
            wild_card = root / "wild_card.md"
            wild_card.write_text(
                "## Title\nWild\n\n## Style\nJazz, 100 BPM\n\n## Lyrics\n[Verse]\nTest\n\n"
                "## Settings\n- Model: v6-wild\n",
                encoding="utf-8",
            )
            wild_blocked = False
            try:
                mcp_io.build_mcp_payload(wild_card)
            except mcp_io.TransportError:
                wild_blocked = True
            p_wild_ok = mcp_io.build_mcp_payload(wild_card, allow_wild=True)
            empty_title_card = root / "empty_title.md"
            empty_title_card.write_text("## Style\nJazz, 100 BPM\n\n## Lyrics\n[Verse]\nTest\n", encoding="utf-8")
            empty_title_blocked = False
            try:
                mcp_io.build_mcp_payload(empty_title_card)
            except mcp_io.TransportError:
                empty_title_blocked = True
            # Verify CB-22 rejects substring "wilderness" / "wild guitar" in user_requests
            wild_sub_proj = root / "wild_sub_proj"
            (wild_sub_proj / "02_brief").mkdir(parents=True)
            (wild_sub_proj / "project.json").write_text("{}", encoding="utf-8")
            (wild_sub_proj / "02_brief" / "brief-creative.md").write_text(
                "## 3 设计区\n- user_requests: wild guitar solo across the wilderness\n", encoding="utf-8",
            )
            wild_sub_card = wild_sub_proj / "suno-input.md"
            wild_sub_card.write_text(
                "## Title\nWildSub\n\n## Style\nRock, 120 BPM\n\n## Lyrics\n[Verse]\nHi\n\n## Settings\n- Model: v6-wild\n",
                encoding="utf-8",
            )
            wild_substr_blocked = False
            try:
                mcp_io.build_mcp_payload(wild_sub_card)
            except mcp_io.TransportError:
                wild_substr_blocked = True

            from char_budget import wild_asked  # noqa: PLC0415

            yes = ["wild", "用wild", "走 wild 模型", "用v6.1-wild", "这首试试 v6-wild", "use wild", "v6.1 wild 吧", "Wild", "“wild”", "用 wild，不要合唱", "不要合唱，用 wild",
                   "please use wild for this song", "wild please", "please wild", "I'd like wild", "用 wild v6.1", "wild v6.1", "能不能用 wild", "要不用 wild 吧", "用 wild 不要太吵",
                   "use the wild model", "这首用 wild 的模型", "switch to v6.1-wild", "wild 模型，鼓要重一点",
                   "不好听 用 wild", "不好听 换wild", "没感觉 换 wild", "不够炸 上wild", "没特色 用wild", "不满意 用wild重做", "这版不行 走 wild", "别的不变 用wild", "区别不大 用wild",
                   "v6.1不够野 用wild", "不过这首用 wild", "特别想用 wild", "不然用 wild 吧", "没问题 用wild", "别忘了用 wild", "不用v6.1用wild", "这首用 wild 的", "我想听听 wild 的效果",
                   "don't use v6.1 use wild", "don't forget to use wild", "use the wild one", "OK wild", "와일드로 해줘", "这版不好就用 wild", "不要用 v6.1，用 wild", "把 v6.1 换成 wild", "wild 和 v6.1 各出一版",
                   "先用 wild 试一版，不行再换回 v6.1", "先用 wild，再用 v6.1 各出一版", "“用 wild 再出一版”（2026-12-23，第 3 轮；第 1、2 轮用 v6.1）", "这首用 wild，其他的还用 v6.1",
                   "用 wild，B 档对照用 v6.1", "用 wild 找想法，再用 v6.1 精修", "无（用户 12-23 说“用 wild”）"]
            no = ["", "wild guitar solo across the wilderness", "wilderness", "go wild in the last chorus", "不要 wild", "不要用 v6.1-wild", "没有点名 wild",
                  "没有要求 v6-wild", "别用wild", "not wild", "no v6-wild", "用户没说 wild", "drums get wild", "不想用 wild", "别选 wild", "wild 就不用了",
                  "wild 不要", "鼓要 wild 一点", "wild一点", "鼓 wild 一些", "do not use the wild model", "never use wild", "avoid v6.1-wild", "don’t use wild", "don't use the wild model",
                  "wild 风格的吉他", "the wild", "call of the wild", "with wild drums", "唱得 wild", "更 wild", "v6.1，不是 wild",
                  "wild 太散了，换回 v6.1", "wild 不好听 换回 v6.1", "wild 不行，用 v6.1", "wild 这次不用", "wild 暂时不用", "wild 模型不要用", "wild 不想用", "wild 就算了", "wild 没必要",
                  "从 wild 换回 v6.1", "把 wild 换成 v6.1", "用 v6.1 代替 wild", "上次用 wild 太散了，这次用 v6.1", "v6.1-wild 那版太吵了", "wild 是什么", "wild 和 v6.1 有什么区别", "除了 wild 都行",
                  "歌名就叫 Wild", "歌词里加 wild 这个词", "副歌要 wild", "wild 鼓点", "anything but wild", "stop using wild", "wild 말고 v6.1로", "wild 쓰지 마", "wild는 싫어",
                  "用户没有在消息里要求 wild", "我不喜欢 wild", "不喜欢 wild，太散了", "暂时不考虑 wild", "上次用 wild 的那版不要了", "谁让你用 wild 的", "와일드하게 불러줘", "와일드한 느낌으로",
                  "“用 wild”；第 3 轮“还是用 v6.1 吧”", "“用 wild”；第 2 轮“wild 太散了，换回 v6.1”"]
            wrong = [x for x in yes if not wild_asked(x)] + [x for x in no if wild_asked(x)]
            chk("wild 授权：只写 wild 也算，形容词和否定句不算（check-input、mcp-payload、ego 同一个判断）" + (f"：{wrong}" if wrong else ""), not wrong)
            (wild_sub_proj / "02_brief" / "brief-creative.md").write_text("## 3 设计区\n- user_requests: 这首走 wild\n", encoding="utf-8")
            wild_sub_card.write_text(wild_sub_card.read_text(encoding="utf-8").replace("v6-wild", "v6.1-wild"), encoding="utf-8")
            chk("wild 授权：brief 抄了只写 wild 的原话，v6.1-wild 的卡就能用", mcp_io.build_mcp_payload(wild_sub_card)["mcp_args"]["model"] == "v6.1-wild")

            mc_out = root / "payload.json"
            rc_pay = mcp_io.payload_main([str(mc_card), "--out", str(mc_out), "--json"])
            chk(
                "mcp-payload 参数编译、控件 0-1 映射、Max Mode 默认开（2026-12-18）与 CB-22 严格拦截",
                p_mc["mcp_args"]["model"] == "v6.1"
                and p_mc["mcp_args"]["controls"] == {"variety": 0, "weirdness": 0.5, "style_influence": 0.5}
                and p_mc["mcp_args"].get("max_mode") is True
                and p_mc["requires_user_confirm"] == []
                and p_mc_none["mcp_args"].get("max_mode") is True
                and "max_mode" not in p_mc_off["mcp_args"]
                and "max_mode" not in p_mc_off_flag["mcp_args"]
                and wild_blocked and empty_title_blocked and wild_substr_blocked
                and p_wild_ok["mcp_args"]["model"] == "v6-wild"
                and rc_pay == 0 and mc_out.is_file(),
            )

            # 9. studio-export headless browser E2E mock (single-dialog WAV+MP3, credit check, Trash)
            has_browser = studio_export.find_browser_optional() is not None
            rc_se = studio_export._run_selftest(with_browser=has_browser)
            chk(
                "studio-export 单元测试与无头浏览器仿真（导出 WAV+MP3、核对积分、副本移入回收站）"
                + ("" if has_browser else " [本机无浏览器，跳过 E2E]"),
                rc_se == 0,
            )

            # 10. sp.py dispatch sanity check
            chk(
                "sp.py 命令表已注册全部新增子命令",
                all(k in sp.COMMANDS for k in (
                    "mcp-upload", "mcp-fetch", "mcp-payload", "studio-export",
                    "library-sync", "lyrics", "cleanup", "selftest-mcp",
                )),
            )
        finally:
            common.SUNO_ROOT = old_suno_root
            common.PROJECTS_DIR = old_proj_dir
            if old_env_suno_root is None:
                os.environ.pop("SUNO_ROOT", None)
            else:
                os.environ["SUNO_ROOT"] = old_env_suno_root
    return results


def main(argv=None) -> int:  # noqa: ARG001
    utf8_stdio()
    results = _run_checks()
    passed = sum(1 for _n, ok, _d in results if ok)
    for name, ok, detail in results:
        tag = "[PASS]" if ok else "[FAIL]"
        print(f"{tag} {name}" + (f"   {detail}" if detail else ""))
    print(f"\nMCP与工具箱自测: {passed}/{len(results)} 通过")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())

"""Official Suno MCP local transport & library bridge (sp.py mcp-upload / mcp-fetch / library-sync).

Cleanly separates what runs locally from what calls https://api.suno.com/mcp:
  * Suno MCP mints short-lived upload credentials (`upload_url` / `upload_fields`) or official
    download URLs (`audio-download` / `audio-retrieve`) under the user's OAuth session.
  * This module moves the actual audio / MIDI bytes, validates them with real probes (Iron
    Rules 7, 8, 11: byte-preserving, NO resampling, NO metadata stripping, NO stream decryption),
    and updates the workspace project (`inbox/`, `04_takes/takes.csv`, `ingest_audio`).
  * Uses Python stdlib only for HTTP (`urllib.request`) to obey Iron Rule 15.
"""
from __future__ import annotations

import argparse
import contextlib
import csv
import errno
import hashlib
import http.client
import ipaddress
import json
import os
import re
import shutil
import socket
import ssl
import struct
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from common import AUDIO_EXTS, now_iso, read_json, resolve_project, sha256_file, slugify, utf8_stdio, write_json  # noqa: E402

DEFAULT_UPLOAD_HOSTS = (
    "suno.com",
    "suno.ai",
    "s3.amazonaws.com",
    "r2.cloudflarestorage.com",
    "storage.googleapis.com",
)
DEFAULT_FETCH_HOSTS = (
    "suno.com",
    "suno.ai",
    "cloudfront.net",
    "s3.amazonaws.com",
    "r2.cloudflarestorage.com",
    "storage.googleapis.com",
)
MAX_BATCH_ITEMS = 100
MAX_AUDIO_BYTES = 250 * 1024 * 1024
MAX_MIDI_BYTES = 256 * 1024
MAX_REDIRECTS = 4
CHUNK_SIZE = 65536
MIN_AUDIO_SEC = 1.0
MAX_STEM_LEN = 80
FETCH_DEADLINE_S = 1800.0  # 单个文件下载（含重试）的总时长上限，防止慢速连接无限挂起
UPLOAD_RETRY_BACKOFF_S = (1.0, 3.0)  # 上传只在 5xx / 网络错误 / 超时时对同一签名 URL 重试，每次之前等这么久

_WINDOWS_RESERVED_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}
_CTL_OR_BS = re.compile(r"[\x00-\x20\x7f\\]")
_HTML_JSON_HEAD = (b"<!doctype", b"<html", b"<?xml", b"{", b"[")
_NON_RETRYABLE_ERRNOS = {
    val for name in ("ENOSPC", "EACCES", "EPERM", "EROFS")
    if (val := getattr(errno, name, None)) is not None
}
_CONTENT_TYPES = {
    ".wav": "audio/wav",
    ".flac": "audio/flac",
    ".mp3": "audio/mpeg",
    ".m4a": "audio/mp4",
    ".ogg": "audio/ogg",
    ".aif": "audio/aiff",
    ".aiff": "audio/aiff",
    ".mid": "audio/midi",
    ".midi": "audio/midi",
}


class TransportError(RuntimeError):
    """Raised when URL policy, HTTP transport, or media verification fails."""


def redact_url(url: str) -> str:
    """Strip query tokens, fragments, and userinfo before printing or persisting manifests."""
    try:
        p = urllib.parse.urlsplit(str(url or "").strip())
    except Exception:  # noqa: BLE001
        return "<invalid-url>"
    if not p.scheme or not p.hostname:
        return "<invalid-url>"
    host = f"[{p.hostname}]" if ":" in p.hostname else p.hostname
    if p.port:
        host = f"{host}:{p.port}"
    return f"{p.scheme.lower()}://{host}{p.path or '/'}"


def _is_ip_literal(host: str) -> bool:
    try:
        ipaddress.ip_address(host.strip("[]"))
        return True
    except ValueError:
        return False


def _validate_extra_host_pattern(pat: str) -> str:
    p = str(pat or "").strip().lower().lstrip(".")
    if not p or "." not in p or p.endswith(".") or "*" in p or _is_ip_literal(p):
        raise TransportError(f"无效的 --extra-host 主机后缀 (必须为合法多级域名): {pat!r}")
    labels = [lb for lb in p.split(".") if lb]
    if len(labels) < 2:
        raise TransportError(f"--extra-host 不允许单段顶级域: {pat!r}")
    return p


def _host_allowed(host: str, allowed_hosts: tuple[str, ...]) -> bool:
    h = host.lower().rstrip(".")
    allow_s3 = any(p.lower().strip().lstrip(".") in ("s3.amazonaws.com", "amazonaws.com") for p in allowed_hosts)
    if allow_s3 and h.endswith(".amazonaws.com"):
        if h == "s3.amazonaws.com" or h.startswith(("s3.", "s3-")) or ".s3." in h or ".s3-" in h:
            return True
    for pat in allowed_hosts:
        p = pat.lower().strip().lstrip(".")
        if not p:
            continue
        if h == p or h.endswith("." + p):
            return True
    return False


def _verify_public_dns(host: str, port: int) -> None:
    """Resolve DNS and reject private/loopback/link-local targets (SSRF guard)."""
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise TransportError(f"DNS 解析失败 ({host}): {exc}") from None
    for _fam, _type, _proto, _canon, sockaddr in infos:
        ip_s = sockaddr[0].split("%")[0]
        try:
            ip = ipaddress.ip_address(ip_s)
        except ValueError:
            continue
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved or ip.is_unspecified:
            raise TransportError(f"拒绝访问内网或保留地址 ({host} -> {ip})")


def validate_https_url(
    url: str,
    *,
    allowed_hosts: tuple[str, ...],
    check_dns: bool = False,
) -> urllib.parse.SplitResult:
    """Enforce strict HTTPS with allowlisted domains, no IP literals/creds/control chars."""
    if not isinstance(url, str) or not url.strip() or _CTL_OR_BS.search(url):
        raise TransportError("URL 格式无效或包含禁止字符")
    parsed = urllib.parse.urlsplit(url.strip())
    if parsed.scheme.lower() != "https" or not parsed.hostname:
        raise TransportError(f"只允许 HTTPS 地址: {redact_url(url)}")
    if parsed.username is not None or parsed.password is not None:
        raise TransportError(f"禁止 URL 内嵌用户名或密码: {redact_url(url)}")
    host = parsed.hostname.lower().rstrip(".")
    if parsed.port not in (None, 443):
        raise TransportError(f"只允许标准 HTTPS 443 端口: {redact_url(url)}")
    if _is_ip_literal(host) or host == "localhost" or host.endswith((".local", ".internal")) or "." not in host:
        raise TransportError(f"禁止 IP 字面量或内网主机名: {redact_url(url)}")
    if not _host_allowed(host, allowed_hosts):
        raise TransportError(f"目标主机不在允许域名内: {redact_url(url)}")
    if check_dns:
        _verify_public_dns(host, parsed.port or 443)
    return parsed


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ARG002
        if fp is not None:
            try:
                fp.close()
            except Exception:  # noqa: BLE001
                pass
        raise TransportError("上传请求禁止 HTTP 重定向")


class _AllowlistRedirectHandler(urllib.request.HTTPRedirectHandler):
    def __init__(self, allowed_hosts: tuple[str, ...], *, check_dns: bool = False):
        super().__init__()
        self._allowed = allowed_hosts
        self._check_dns = check_dns

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ARG002
        if fp is not None:
            try:
                fp.close()
            except Exception:  # noqa: BLE001
                pass
        hops = int(getattr(req, "_redirect_hops", 0)) + 1
        if hops > MAX_REDIRECTS:
            raise TransportError(f"下载重定向次数超过上限 ({MAX_REDIRECTS})")
        abs_url = urllib.parse.urljoin(req.full_url, newurl)
        validate_https_url(abs_url, allowed_hosts=self._allowed, check_dns=self._check_dns)
        new_req = urllib.request.Request(abs_url, method="GET")
        new_req._redirect_hops = hops  # type: ignore[attr-defined]
        return new_req


def _build_opener(*, allow_redirects: bool, allowed_hosts: tuple[str, ...] | None = None, check_dns: bool = True) -> urllib.request.OpenerDirector:
    ctx = ssl.create_default_context()
    handlers: list[Any] = [urllib.request.HTTPSHandler(context=ctx)]
    if allow_redirects and allowed_hosts is not None:
        handlers.append(_AllowlistRedirectHandler(allowed_hosts, check_dns=check_dns))
    else:
        handlers.append(_NoRedirectHandler())
    return urllib.request.build_opener(*handlers)


# ------------------------------------------------------------------ Envelope & Sanitization Helpers
def unwrap_mcp_json(payload: Any, _depth: int = 0) -> Any:
    """Unwrap standard MCP envelopes (`structuredContent`, `content[].text`, `result`, `data`)."""
    if _depth > 4:
        return payload
    if isinstance(payload, list):
        return [unwrap_mcp_json(item, _depth + 1) for item in payload]
    if not isinstance(payload, dict):
        return payload
    if "structuredContent" in payload and payload["structuredContent"] is not None:
        return unwrap_mcp_json(payload["structuredContent"], _depth + 1)
    if isinstance(payload.get("content"), list):
        parsed_parts: list[Any] = []
        for blk in payload["content"]:
            if isinstance(blk, dict) and blk.get("type") == "text" and isinstance(blk.get("text"), str):
                txt = blk["text"].strip()
                if txt.startswith(("{", "[")):
                    try:
                        parsed_parts.append(unwrap_mcp_json(json.loads(txt), _depth + 1))
                    except json.JSONDecodeError:
                        pass
        if len(parsed_parts) == 1:
            return parsed_parts[0]
        if parsed_parts:
            return parsed_parts
    for key in ("result", "data"):
        val = payload.get(key)
        if isinstance(val, (dict, list)) and not ("items" in payload or "clips" in payload or "stems" in payload):
            return unwrap_mcp_json(val, _depth + 1)
    return payload


def _sanitize_stem(raw: str, max_len: int = MAX_STEM_LEN) -> str:
    s = slugify(raw)
    if s.upper() in _WINDOWS_RESERVED_NAMES:
        s = f"{s}_file"
    if len(s) > max_len:
        s = s[:max_len].rstrip("-._") or "track"
    return s


# ------------------------------------------------------------------ Preflight & Multipart
def validate_midi_bytes(data: bytes, path: Path) -> dict[str, Any]:
    """Validate SMF .mid header & <=256 KB limit required by Suno midi-upload-create."""
    if not data:
        raise TransportError(f"MIDI 文件为空: {path.name}")
    if len(data) > MAX_MIDI_BYTES:
        raise TransportError(f"MIDI 超过 Suno MCP 256 KB 上限 ({len(data)} > {MAX_MIDI_BYTES}): {path.name}")
    if len(data) < 14 or data[:4] != b"MThd":
        raise TransportError(f"不是有效的标准 MIDI 文件 (缺少 MThd 头): {path.name}")
    hdr_len, fmt, ntracks, division = struct.unpack(">IHHH", data[4:14])
    if hdr_len < 6 or ntracks < 1 or division == 0:
        raise TransportError(f"MIDI 头字段损坏 (hdr={hdr_len}, tracks={ntracks}): {path.name}")
    if b"MTrk" not in data[14:]:
        raise TransportError(f"MIDI 文件缺少 MTrk 音轨数据: {path.name}")
    return {"format": fmt, "tracks": ntracks, "size_bytes": len(data)}


def validate_audio_for_upload(path: Path) -> dict[str, Any]:
    """Ensure local audio decodes cleanly and meets minimum usable duration before upload."""
    if not path.is_file():
        raise TransportError(f"上传音频不存在: {path.name}")
    fsize = path.stat().st_size
    if fsize <= 0:
        raise TransportError(f"上传音频为空: {path.name}")
    if fsize > MAX_AUDIO_BYTES:
        raise TransportError(f"音频文件超过单文件安全上限 ({MAX_AUDIO_BYTES // (1024 * 1024)} MB): {path.name}")
    from ingest_audio import probe  # noqa: PLC0415

    info = probe(path)
    dur = float(info.get("duration_s") or 0.0)
    if dur < MIN_AUDIO_SEC:
        raise TransportError(f"上传音频过短 ({dur:.2f}s < {MIN_AUDIO_SEC}s) 或无法读取时长: {path.name}")
    if not info.get("sample_rate") or not info.get("channels"):
        raise TransportError(f"无法解析音频采样率或声道信息: {path.name}")
    return {
        "sample_rate": info.get("sample_rate"),
        "channels": info.get("channels"),
        "duration_s": round(dur, 4),
        "codec": info.get("codec"),
    }


def _clean_header_token(val: str) -> str:
    return re.sub(r"[\r\n\"]+", "", str(val or "")).strip()


def build_multipart_body(fields: dict[str, str], filename: str, payload: bytes, content_type: str) -> tuple[bytes, str]:
    """Build multipart/form-data with all S3/MCP form fields placed STRICTLY before the file part."""
    boundary = f"----SunoProducerBoundary{uuid.uuid4().hex}"
    parts: list[bytes] = []
    for k, v in fields.items():
        safe_k = _clean_header_token(k)
        parts.append(
            (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="{safe_k}"\r\n\r\n'
                f"{v}\r\n"
            ).encode("utf-8")
        )
    safe_name = os.path.basename(_clean_header_token(filename)).replace("\\", "_").replace(";", "_") or "upload.bin"
    safe_ct = _clean_header_token(content_type).split(";")[0] or "application/octet-stream"
    parts.append(
        (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="file"; filename="{safe_name}"\r\n'
            f"Content-Type: {safe_ct}\r\n\r\n"
        ).encode("utf-8")
    )
    parts.append(payload)
    parts.append(f"\r\n--{boundary}--\r\n".encode("utf-8"))
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def _detect_mime(path: Path, kind: str) -> str:
    ext = path.suffix.lower()
    if ext in _CONTENT_TYPES:
        return _CONTENT_TYPES[ext]
    return "audio/midi" if kind == "midi" else "application/octet-stream"


def _receipt_key(session_id: Any, url: str, file_sha: str) -> str:
    sid = str(session_id).strip() if session_id is not None else ""
    scope = sid if sid else hashlib.sha256(redact_url(url).encode("utf-8")).hexdigest()[:16]
    return f"{scope}:{file_sha}"


def upload_one(
    file_path: Path,
    upload_url: str,
    *,
    kind: str = "audio",
    upload_fields: dict[str, str] | None = None,
    session_id: str | None = None,
    content_type: str | None = None,
    receipt_path: Path | None = None,
    allowed_hosts: tuple[str, ...] = DEFAULT_UPLOAD_HOSTS,
    timeout: float = 180.0,
    opener: Any = None,
) -> dict[str, Any]:
    """Upload one verified local audio (HTTP PUT/POST) or MIDI (multipart POST) file to Suno presigned URL."""
    path = Path(file_path).resolve()
    validate_https_url(upload_url, allowed_hosts=allowed_hosts, check_dns=(opener is None))
    if kind not in ("audio", "midi"):
        raise TransportError(f"不支持的上传类型: {kind}")
    if not path.is_file():
        raise TransportError(f"上传文件不存在: {path.name}")
    fsize = path.stat().st_size
    max_allowed = MAX_MIDI_BYTES if kind == "midi" else MAX_AUDIO_BYTES
    if fsize <= 0:
        raise TransportError(f"上传文件为空: {path.name}")
    if fsize > max_allowed:
        raise TransportError(f"上传文件超过上限 ({fsize} > {max_allowed}): {path.name}")

    file_sha = sha256_file(path)
    receipts: dict[str, Any] = read_json(receipt_path, {}) if receipt_path else {}
    if not isinstance(receipts, dict):
        receipts = {}
    items_map: dict[str, Any] = receipts.setdefault("uploads", {})
    rkey = _receipt_key(session_id, upload_url, file_sha)
    if file_sha and rkey in items_map:
        cached = dict(items_map[rkey])
        cached["skipped_idempotent"] = True
        return cached

    if kind == "midi":
        raw = path.read_bytes()
        meta = validate_midi_bytes(raw, path)
    else:
        meta = validate_audio_for_upload(path)
        raw = path.read_bytes()

    mime = _clean_header_token(content_type) if content_type else _detect_mime(path, kind)
    fields = {str(k): str(v) for k, v in (upload_fields or {}).items()}
    if fields or kind == "midi":
        body, ctype = build_multipart_body(fields, path.name, raw, mime)
        method = "POST"
    else:
        body, ctype = raw, mime
        method = "PUT"

    req = urllib.request.Request(
        upload_url.strip(),
        data=body,
        method=method,
        headers={
            "Content-Type": ctype,
            "Content-Length": str(len(body)),
        },
    )
    op = opener if opener is not None else _build_opener(allow_redirects=False, check_dns=True)
    # 同一个签名 URL 最多再试 len(UPLOAD_RETRY_BACKOFF_S) 次；4xx 一律不重试
    status = 0
    for attempt in range(len(UPLOAD_RETRY_BACKOFF_S) + 1):
        retry_err: str | None = None
        try:
            with op.open(req, timeout=timeout) as resp:
                status = int(getattr(resp, "status", None) or resp.getcode() or 200)
            if 200 <= status < 300:
                break
            if status < 500:
                raise TransportError(f"上传失败 HTTP {status}: {redact_url(upload_url)}")
            retry_err = f"上传失败 HTTP {status}: {redact_url(upload_url)}"
        except TransportError:
            raise
        except urllib.error.HTTPError as e:
            if e.code < 500:
                raise TransportError(f"上传被拒 HTTP {e.code}: {redact_url(upload_url)}") from None
            retry_err = f"上传失败 HTTP {e.code}: {redact_url(upload_url)}"
        except (urllib.error.URLError, OSError, http.client.HTTPException) as e:
            retry_err = f"上传网络错误 ({type(e).__name__}): {redact_url(upload_url)}"
        if attempt >= len(UPLOAD_RETRY_BACKOFF_S):
            raise TransportError(f"{retry_err}（同一 URL 已重试 {attempt} 次）")
        time.sleep(UPLOAD_RETRY_BACKOFF_S[attempt])

    record = {
        "file": path.name,
        "file_name": path.name,
        "kind": kind,
        "method": method,
        "session_id": str(session_id).strip() if session_id is not None else None,
        "sha256": file_sha,
        "size_bytes": len(raw),
        "meta": meta,
        "redacted_url": redact_url(upload_url),
        "http_status": status,
        "uploaded_at": now_iso(),
        "skipped_idempotent": False,
    }
    if receipt_path:
        items_map[rkey] = record
        receipts["updated"] = now_iso()
        write_json(receipt_path, receipts)
    return record


# ------------------------------------------------------------------ Fetch / Download
def _detect_audio_magic(head: bytes) -> str | None:
    if len(head) >= 12 and head[:4] == b"RIFF" and head[8:12] == b"WAVE":
        return ".wav"
    if head.startswith(b"fLaC"):
        return ".flac"
    if head.startswith(b"OggS"):
        return ".ogg"
    if len(head) >= 8 and head[4:8] == b"ftyp":
        return ".m4a"
    if head.startswith(b"ID3") or (len(head) >= 2 and head[0] == 0xFF and (head[1] & 0xE0) == 0xE0):
        return ".mp3"
    return None


def _guess_ext_from_url_and_ct(url: str, content_type: str | None) -> str:
    ct = (content_type or "").split(";")[0].strip().lower()
    if ct in ("audio/wav", "audio/x-wav", "audio/wave"):
        return ".wav"
    if ct == "audio/flac":
        return ".flac"
    if ct == "audio/mpeg":
        return ".mp3"
    if ct in ("audio/mp4", "audio/x-m4a", "audio/aac"):
        return ".m4a"
    if ct == "audio/ogg":
        return ".ogg"
    path_ext = Path(urllib.parse.urlsplit(url).path).suffix.lower()
    if path_ext in AUDIO_EXTS:
        return path_ext
    return ".wav"


def _looks_like_text_error(head: bytes, content_type: str | None) -> bool:
    ct = (content_type or "").lower()
    if "text/html" in ct or "application/json" in ct or "text/plain" in ct:
        return True
    s = head.lstrip()[:16].lower()
    return any(s.startswith(prefix) for prefix in _HTML_JSON_HEAD)


def _atomic_publish_noclobber(src_partial: Path, dest_dir: Path, base_name: str, file_sha: str) -> tuple[Path, str]:
    """Publish without ever overwriting differing bytes; deduplicate if same sha256 already exists."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    stem = Path(base_name).stem or "track"
    ext = Path(base_name).suffix or ".wav"
    candidate = dest_dir / f"{stem}{ext}"
    idx = 2
    while True:
        if candidate.exists():
            if candidate.is_file() and sha256_file(candidate) == file_sha:
                try:
                    src_partial.unlink()
                except OSError:
                    pass
                return candidate, "dedup_existing"
            candidate = dest_dir / f"{stem}_{idx}{ext}"
            idx += 1
            continue
        try:
            if os.name == "nt":
                os.rename(src_partial, candidate)
            else:
                os.link(src_partial, candidate)
                src_partial.unlink()
            return candidate, "downloaded"
        except FileExistsError:
            candidate = dest_dir / f"{stem}_{idx}{ext}"
            idx += 1


def _verify_real_audio_file(path: Path) -> dict[str, Any]:
    """Verify real decoded audio header & bounded sample frame without mapping whole file into RAM."""
    import soundfile as sf  # noqa: PLC0415

    from common import read_audio  # noqa: PLC0415
    from ingest_audio import probe  # noqa: PLC0415

    try:
        info = probe(path)
        try:
            with sf.SoundFile(str(path), "r") as sfile:
                if sfile.samplerate <= 0 or sfile.frames <= 0:
                    raise TransportError(f"下载文件未包含有效音频样本: {path.name}")
                sample = sfile.read(min(int(sfile.frames), 65536), dtype="float32", always_2d=True)
                if sample.size == 0:
                    raise TransportError(f"下载文件音频帧为空: {path.name}")
                info.setdefault("sample_rate", int(sfile.samplerate))
                info.setdefault("channels", int(sfile.channels))
                info.setdefault("duration_s", round(float(sfile.frames) / float(sfile.samplerate), 4))
                info.setdefault("subtype", sfile.subtype)
        except TransportError:
            raise
        except Exception as sf_exc:  # noqa: BLE001
            if path.stat().st_size > 64 * 1024 * 1024:
                raise TransportError(f"无法用 libsndfile 校验大体积音频 ({sf_exc}): {path.name}") from None
            arr, sr = read_audio(path)
            if arr.size == 0 or sr <= 0:
                raise TransportError(f"下载文件未包含有效音频样本: {path.name}")
            info.setdefault("sample_rate", int(sr))
            info.setdefault("channels", int(arr.shape[1]) if arr.ndim > 1 else 1)
            info.setdefault("duration_s", round(arr.shape[0] / float(sr), 4))
    except TransportError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise TransportError(f"下载文件不是有效的可解码音频 ({type(exc).__name__}): {path.name}") from None

    if float(info.get("duration_s") or 0.0) <= 0.0:
        raise TransportError(f"下载音频时长为 0: {path.name}")
    return info


def _choose_target_filename(
    *,
    filename: str | None,
    role: str | None,
    take: Any,
    title: str | None,
    clip_id: str | None,
    final_url: str,
    ct: str | None,
    head: bytes,
) -> tuple[str, str]:
    take_int: int | None = None
    if take is not None and str(take).strip() in ("1", "2"):
        take_int = int(str(take).strip())

    magic_ext = _detect_audio_magic(head)
    if filename:
        raw_p = Path(filename)
        raw_ext = raw_p.suffix.lower()
        ext = raw_ext if raw_ext in AUDIO_EXTS else (magic_ext or _guess_ext_from_url_and_ct(final_url, ct))
        if magic_ext and raw_ext in AUDIO_EXTS and magic_ext != raw_ext:
            ext = magic_ext
        base = _sanitize_stem(raw_p.stem or "suno_audio")
    else:
        ext = magic_ext or _guess_ext_from_url_and_ct(final_url, ct)
        if role:
            base = _sanitize_stem(role, max_len=64)
            if take_int in (1, 2) and "take" not in base.lower():
                base = f"{base} (Take {take_int})"
        elif title:
            base = _sanitize_stem(title, max_len=64) + (f"_{clip_id[:8]}" if clip_id else "")
        elif clip_id:
            base = _sanitize_stem(clip_id)
        else:
            base = _sanitize_stem(Path(urllib.parse.urlsplit(final_url).path).stem or "suno_audio")
    return base, ext


def fetch_one(
    url: str,
    dest_dir: Path,
    *,
    filename: str | None = None,
    title: str | None = None,
    role: str | None = None,
    take: Any = None,
    clip_id: str | None = None,
    allowed_hosts: tuple[str, ...] = DEFAULT_FETCH_HOSTS,
    timeout: float = 180.0,
    retries: int = 2,
    opener: Any = None,
    deadline_s: float = FETCH_DEADLINE_S,
) -> dict[str, Any]:
    """Download an official Suno audio URL atomically into `dest_dir` preserving original bytes."""
    check_dns = opener is None
    validate_https_url(url, allowed_hosts=allowed_hosts, check_dns=check_dns)
    dest_dir = Path(dest_dir).resolve()
    dest_dir.mkdir(parents=True, exist_ok=True)
    op = opener if opener is not None else _build_opener(allow_redirects=True, allowed_hosts=allowed_hosts, check_dns=True)

    deadline = time.monotonic() + float(deadline_s)
    last_err: Exception | None = None
    for attempt in range(max(1, retries + 1)):
        tmp_path: Path | None = None
        try:
            if time.monotonic() > deadline:
                raise TransportError(f"下载超过总时长上限 {deadline_s:.0f}s: {redact_url(url)}")
            req = urllib.request.Request(url.strip(), method="GET")
            with op.open(req, timeout=timeout) as resp:
                status = int(getattr(resp, "status", None) or resp.getcode() or 200)
                if not 200 <= status < 300:
                    raise TransportError(f"下载失败 HTTP {status}: {redact_url(url)}")
                final_url = str(getattr(resp, "geturl", lambda: url)() or url)
                validate_https_url(final_url, allowed_hosts=allowed_hosts, check_dns=check_dns)
                headers = getattr(resp, "headers", None)
                ct = headers.get("Content-Type") if headers else None
                cl_raw = headers.get("Content-Length") if headers else None
                if cl_raw and str(cl_raw).strip().isdigit():
                    if int(str(cl_raw).strip()) > MAX_AUDIO_BYTES:
                        raise TransportError(f"远端声明文件体积超过上限 {MAX_AUDIO_BYTES // (1024 * 1024)} MB")

                first_chunk = resp.read(CHUNK_SIZE)
                if not first_chunk:
                    raise TransportError(f"下载响应为空: {redact_url(url)}")
                head = first_chunk[:64]
                if _looks_like_text_error(head, ct):
                    raise TransportError(f"下载返回了网页或错误文本，而非音频: {redact_url(url)}")

                base_name, ext = _choose_target_filename(
                    filename=filename, role=role, take=take, title=title, clip_id=clip_id,
                    final_url=final_url, ct=ct, head=head,
                )
                target_name = f"{base_name}{ext}"

                fd, raw_tmp = tempfile.mkstemp(prefix=".dl.", suffix=".partial", dir=str(dest_dir))
                tmp_path = Path(raw_tmp)
                h = hashlib.sha256()
                total = 0
                with os.fdopen(fd, "wb") as fh:
                    chunk = first_chunk
                    while chunk:
                        total += len(chunk)
                        if total > MAX_AUDIO_BYTES:
                            raise TransportError(f"下载体积超过上限 {MAX_AUDIO_BYTES // (1024 * 1024)} MB")
                        h.update(chunk)
                        fh.write(chunk)
                        if time.monotonic() > deadline:
                            # 抛出后 finally 删掉 .partial，不会发布半截文件
                            raise TransportError(f"下载超过总时长上限 {deadline_s:.0f}s（已收 {total} 字节）: {redact_url(url)}")
                        chunk = resp.read(CHUNK_SIZE)
                    fh.flush()
                    os.fsync(fh.fileno())

                info = _verify_real_audio_file(tmp_path)
                file_sha = h.hexdigest()
                final_path, status_label = _atomic_publish_noclobber(tmp_path, dest_dir, target_name, file_sha)
                tmp_path = None
                return {
                    "clip_id": clip_id,
                    "title": title,
                    "role": role,
                    "take": int(take) if take is not None and str(take).strip() in ("1", "2") else None,
                    "path": final_path.name,
                    "rel_dir": dest_dir.name,
                    "file": final_path.name,
                    "status": status_label,
                    "sha256": file_sha,
                    "size_bytes": total,
                    "sample_rate": info.get("sample_rate"),
                    "channels": info.get("channels"),
                    "codec": info.get("codec"),
                    "subtype": info.get("subtype"),
                    "bits_per_sample": info.get("bits_per_raw_sample") or info.get("bits_per_sample"),
                    "duration_s": info.get("duration_s"),
                    "redacted_url": redact_url(final_url),
                    "fetched_at": now_iso(),
                }
        except TransportError:
            raise
        except urllib.error.HTTPError as e:
            if 400 <= e.code < 500 and e.code not in (408, 429):
                raise TransportError(f"下载被拒 HTTP {e.code}: {redact_url(url)}") from None
            last_err = e
        except OSError as e:
            if e.errno in _NON_RETRYABLE_ERRNOS:
                raise TransportError(f"本地写入失败 ({e.strerror}): {dest_dir}") from None
            last_err = e
        except (urllib.error.URLError, http.client.HTTPException) as e:
            last_err = e
        finally:
            if tmp_path is not None and tmp_path.exists():
                try:
                    tmp_path.unlink()
                except OSError:
                    pass
        if attempt < retries:
            time.sleep(0.35 * (attempt + 1))

    raise TransportError(f"下载失败 ({type(last_err).__name__ if last_err else 'unknown'}): {redact_url(url)}")


# ------------------------------------------------------------------ Library / takes.csv Sync
TAKES_BASE = (
    "timestamp", "take_id", "suno_clip_id_or_url", "model", "variety", "max_mode",
    "vocal_gender", "weirdness", "style_influence", "credits_used", "downloaded_by",
    "decision", "notes", "title", "style_text", "exclude_text", "edit_tool", "channel",
)


def _takes_fieldnames(csv_path: Path) -> list[str]:
    """The table's own columns in their order, then whatever the template has that an older table lacks."""
    tpl = _read_table(Path(__file__).resolve().parents[1] / "templates" / "takes.csv")[0] or list(TAKES_BASE)
    return list(dict.fromkeys([*load_takes(csv_path)[0], *tpl, "decision", "edit_tool", "channel"]))


class TakesUnreadable(OSError):
    """takes.csv is there but is no comma-separated UTF-8 table. It is left alone."""


def load_takes(csv_path: Path) -> tuple[list[str], list[dict[str, str]]]:
    """(columns, rows), or TakesUnreadable instead of a guess: Excel can save the table as GBK or with semicolons."""
    fix = "用 Excel 打开，另存为“CSV UTF-8（逗号分隔）”，存回原名。现在的文件没有动"
    try:
        cols, rows = _read_table(csv_path)
    except (UnicodeError, csv.Error) as exc:
        raise TakesUnreadable(f"{csv_path} 读不了（{type(exc).__name__}），多半不是 UTF-8。{fix}") from exc
    if cols and not set(cols) & set(TAKES_BASE):
        raise TakesUnreadable(f"{csv_path} 的表头认不出（{'、'.join(cols)[:60]}），多半是用分号或制表符分隔的。{fix}")
    return cols, rows


def takes_tables(project: Path) -> list[Path]:
    """The project's tables, 04_takes first. A project that so far only has the one in its root gets a copy of it in
    04_takes: `listen` and others read that one alone, and the older takes would vanish from it."""
    first, root = project / "04_takes" / "takes.csv", project / "takes.csv"
    if not root.is_file():
        return [first]
    if not first.is_file():
        load_takes(root)
        first.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(root, first)
    return [first, root]


def _read_table(p: Path) -> tuple[list[str], list[dict[str, str]]]:
    """(columns, rows) of a csv. A column with no name, a name used twice and cells past the last column all get a name of
    their own, so writing the table back loses nothing. Columns that are empty all the way down are dropped."""
    if not p.is_file():
        return [], []
    with open(p, "r", encoding="utf-8-sig", newline="") as fh:
        head, *body = [r for r in csv.reader(fh) if r] or [[]]
    cols: list[str] = []
    for i in range(max(map(len, [head, *body]))):
        name = head[i].strip() if i < len(head) else ""
        if not name and not any(i < len(r) and r[i].strip() for r in body):
            cols.append("")
            continue
        base, n = name or f"未命名列{i + 1}", 1
        name = base
        while name in cols:
            n += 1
            name = f"{base} ({n})"
        cols.append(name)
    return [c for c in cols if c], [{c: r[i] if i < len(r) else "" for i, c in enumerate(cols) if c} for r in body]


def edit_takes(csv_path: Path, change: Any) -> Any:
    """Read takes.csv, let change(fields, rows) edit both in place, write it back in one move and return what change
    returned. When another program saved the table in between, start over from the new content instead of losing its rows."""
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    stamp = lambda: (st.st_mtime_ns, st.st_size) if (st := csv_path.stat() if csv_path.is_file() else None) else None  # noqa: E731
    for _ in range(5):
        seen = stamp()
        fields, rows = _takes_fieldnames(csv_path), load_takes(csv_path)[1]
        result = change(fields, rows)
        fd, tmp_raw = tempfile.mkstemp(prefix=".takes.", suffix=".csv.tmp", dir=str(csv_path.parent))
        tmp_p = Path(tmp_raw)
        try:
            with os.fdopen(fd, "w", encoding="utf-8-sig", newline="") as fh:
                w = csv.DictWriter(fh, fieldnames=fields)
                w.writeheader()
                for r in rows:
                    w.writerow({f: r.get(f) or "" for f in fields})
                fh.flush()
                os.fsync(fh.fileno())
            if stamp() == seen:
                os.replace(tmp_p, csv_path)
                return result
        finally:
            with contextlib.suppress(OSError):
                tmp_p.unlink(missing_ok=True)
        time.sleep(0.2)
    raise OSError(f"{csv_path} 一直有别的程序在改，没有写进去")


def _upsert_takes_csv(
    csv_path: Path,
    clips: list[dict[str, Any]],
    *,
    downloaded_by: str = "",
    channel: str = "mcp",
) -> int:
    """Atomically append unseen clips into one takes.csv path, returning added count."""
    def change(fields: list[str], existing: list[dict[str, str]]) -> int:
        for clip in clips:                                     # a column of this clip that the table does not have yet
            fields.extend(k for k, v in (clip.get("columns") or {}).items() if v not in ("", None) and k not in fields)
        seen_ids: set[str] = set()
        for row in existing:
            cid_or_url = (row.get("suno_clip_id_or_url") or "").strip()
            if cid_or_url:
                seen_ids.add(cid_or_url)
                seen_ids.add(cid_or_url.split("?")[0].rstrip("/").rsplit("/", 1)[-1])
        added = 0
        for clip in clips:
            cid = str(clip.get("id") or clip.get("audio_id") or clip.get("clip_id") or "").strip()
            song_url = str(clip.get("song_url") or (f"https://suno.com/song/{cid}" if cid else "")).strip()
            if not cid and not song_url:
                continue
            if (cid and cid in seen_ids) or (song_url and song_url in seen_ids):
                continue
            meta = clip.get("metadata") if isinstance(clip.get("metadata"), dict) else {}
            ctrls = meta.get("controls") if isinstance(meta.get("controls"), dict) else {}
            row = {f: "" for f in fields}
            row.update({
                "timestamp": str(clip.get("created_at") or now_iso()),
                "take_id": f"{clip.get('take_prefix') or 'mcp'}-{cid[:8] if cid else len(existing) + added + 1}",
                "suno_clip_id_or_url": song_url or cid,
                "model": str(meta.get("model") or clip.get("model") or ""),
                "variety": str(ctrls.get("variety") if "variety" in ctrls else ""),
                "max_mode": str(meta.get("max_mode") if "max_mode" in meta else ""),
                "weirdness": str(ctrls.get("weirdness") if "weirdness" in ctrls else ""),
                "style_influence": str(ctrls.get("style_influence") if "style_influence" in ctrls else ""),
                "downloaded_by": downloaded_by,
                "notes": str(clip.get("note") or "via MCP"),
                "title": str(clip.get("title") or ""),
                "style_text": str(meta.get("style") or ""),
                "exclude_text": str(meta.get("negative_style") or ""),
                "channel": channel,
            })
            row.update({k: v for k, v in (clip.get("columns") or {}).items() if k in fields})      # what only the web form shows
            existing.append({f: row.get(f, "") for f in fields})
            if cid:
                seen_ids.add(cid)
            if song_url:
                seen_ids.add(song_url)
            added += 1
        return added

    return edit_takes(csv_path, change)


def merge_clips_into_takes(
    project: Path,
    clips: list[dict[str, Any]],
    *,
    downloaded_by: str = "",
    channel: str = "mcp",
) -> tuple[Path, int]:
    """Append unseen clip IDs/URLs into <project>/04_takes/takes.csv (and root takes.csv if present)."""
    primary, *more = takes_tables(project)
    added = _upsert_takes_csv(primary, clips, downloaded_by=downloaded_by, channel=channel)
    for p in more:
        _upsert_takes_csv(p, clips, downloaded_by=downloaded_by, channel=channel)
    return primary, added


def extract_mcp_clips(payload: Any) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Parse Suno MCP library-list / library-search / audio-retrieve / audio-stems-retrieve JSON."""
    payload = unwrap_mcp_json(payload)
    clips: list[dict[str, Any]] = []
    stems: list[dict[str, Any]] = []
    if isinstance(payload, list):
        for item in payload:
            c2, s2 = extract_mcp_clips(item)
            clips.extend(c2)
            stems.extend(s2)
        return clips, stems
    if not isinstance(payload, dict):
        return clips, stems
    for list_key in ("items", "clips", "results", "songs"):
        if isinstance(payload.get(list_key), list):
            c2, s2 = extract_mcp_clips(payload[list_key])
            clips.extend(c2)
            stems.extend(s2)
    if isinstance(payload.get("stems"), list):
        group_id = payload.get("id")
        for st in payload["stems"]:
            if isinstance(st, dict):
                stems.append({
                    "group_id": group_id,
                    "audio_id": st.get("audio_id") or st.get("id"),
                    "stem_type": st.get("stem_type") or st.get("stem_name") or st.get("role") or st.get("title"),
                    "take": st.get("take"),
                    "status": st.get("status"),
                })
    if payload.get("id") and any(k in payload for k in ("song_url", "status", "metadata", "title", "audio_url", "download_url")):
        clips.append(payload)
    return clips, stems


def _load_batch_entries(batch_path: Path, required_key: str) -> list[dict[str, Any]]:
    raw = unwrap_mcp_json(read_json(batch_path, None))
    entries = raw.get("items") if isinstance(raw, dict) else raw
    if not isinstance(entries, list) or not entries:
        raise TransportError(f"--batch JSON 里没有有效条目: {batch_path}")
    if len(entries) > MAX_BATCH_ITEMS:
        raise TransportError(f"单批最多处理 {MAX_BATCH_ITEMS} 个文件")
    for e in entries:
        if not isinstance(e, dict) or not e.get(required_key):
            raise TransportError(f"--batch 条目缺少 {required_key}")
    return entries


# ------------------------------------------------------------------ CLI Entrypoints
def upload_main(argv: list[str] | None = None, *, opener: Any = None) -> int:
    utf8_stdio()
    ap = argparse.ArgumentParser(prog="sp.py mcp-upload", description="通过 Suno MCP 返回的预签名 URL 上传本地音频或 MIDI")
    ap.add_argument("file", nargs="?", help="本地音频或 .mid 文件（与 --batch 二选一）")
    ap.add_argument("--url", help="Suno MCP (audio-upload-create / midi-upload-create) 返回的 upload_url")
    ap.add_argument("--spec-json", help="直接传入 Suno MCP audio-upload-create / midi-upload-create 的返回 JSON 文件")
    ap.add_argument("--project", help="可选：目标项目，默认把幂等回执存进 <项目>/01_analysis/mcp-upload-receipts.json")
    ap.add_argument("--kind", default="", choices=["", "audio", "midi"], help="上传类型（默认按后缀或 spec 推断）")
    ap.add_argument("--field", action="append", default=[], metavar="KEY=VAL", help="附加 multipart 表单字段（MIDI upload_fields）")
    ap.add_argument("--session-id", help="MCP upload session ID（用于本地幂等防重传）")
    ap.add_argument("--extra-host", action="append", default=[], help="额外允许的 HTTPS 上传主机后缀")
    ap.add_argument("--batch", help="批量上传 JSON 清单路径")
    ap.add_argument("--receipt", help="幂等回执 JSON 路径（记录已完成的 session）")
    ap.add_argument("--timeout", type=float, default=180.0, help="请求超时秒数（默认 180）")
    a = ap.parse_args(argv)

    try:
        extra_hosts = tuple(_validate_extra_host_pattern(h) for h in a.extra_host)
    except TransportError as exc:
        print(f"⛔ {exc}")
        return 2
    allowed_upload = DEFAULT_UPLOAD_HOSTS + extra_hosts

    proj = resolve_project(a.project) if a.project else None
    receipt_path = Path(a.receipt).resolve() if a.receipt else (
        (proj / "01_analysis" / "mcp-upload-receipts.json") if proj else None
    )

    jobs: list[dict[str, Any]] = []
    if a.batch:
        try:
            jobs = _load_batch_entries(Path(a.batch), "upload_url")
        except TransportError as exc:
            print(f"⛔ {exc}")
            return 2
        if any(not e.get("file") for e in jobs):
            print("⛔ --batch 条目缺少 file")
            return 2
    elif a.spec_json:
        if not a.file:
            print("⛔ 使用 --spec-json 时需要同时指定待上传的 <file>")
            return 2
        spec = unwrap_mcp_json(read_json(Path(a.spec_json), None))
        if not isinstance(spec, dict) or not (spec.get("upload_url") or spec.get("url")):
            print(f"⛔ --spec-json 里缺少 upload_url: {a.spec_json}")
            return 2
        fields = spec.get("fields") or spec.get("upload_fields") or {}
        if not isinstance(fields, dict):
            fields = {}
        headers_d = spec.get("headers") if isinstance(spec.get("headers"), dict) else {}
        ct_override = spec.get("content_type") or headers_d.get("Content-Type")
        sid = a.session_id or spec.get("id") or spec.get("upload_id") or spec.get("midi_upload_id")
        inferred_kind = a.kind or ("midi" if (Path(a.file).suffix.lower() in (".mid", ".midi") or spec.get("midi_upload_id")) else "audio")
        jobs.append({
            "file": a.file,
            "upload_url": spec.get("upload_url") or spec.get("url"),
            "kind": inferred_kind,
            "upload_fields": fields,
            "session_id": sid,
            "content_type": ct_override,
        })
    else:
        if not a.file or not a.url:
            print("⛔ 需要提供 <file> --url <upload_url>、--spec-json <mcp.json> 或 --batch <manifest.json>")
            return 2
        fields = {}
        for item in a.field:
            if "=" not in item:
                print(f"⛔ --field 必须写成 KEY=VAL: {item!r}")
                return 2
            k, v = item.split("=", 1)
            fields[k] = v
        inferred_kind = a.kind or ("midi" if Path(a.file).suffix.lower() in (".mid", ".midi") else "audio")
        jobs.append({
            "file": a.file,
            "upload_url": a.url,
            "kind": inferred_kind,
            "upload_fields": fields,
            "session_id": a.session_id,
        })

    for job in jobs:
        try:
            res = upload_one(
                Path(job["file"]),
                str(job["upload_url"]),
                kind=str(job.get("kind") or a.kind or "audio"),
                upload_fields=job.get("upload_fields") if isinstance(job.get("upload_fields"), dict) else None,
                session_id=job.get("session_id"),
                content_type=job.get("content_type"),
                receipt_path=receipt_path,
                allowed_hosts=allowed_upload,
                timeout=a.timeout,
                opener=opener,
            )
            tag = "幂等跳过" if res["skipped_idempotent"] else f"已上传 HTTP {res['http_status']}"
            print(f"✓ {res['file_name']} ({res['kind']}) -> {tag} ({res['redacted_url']})")
        except TransportError as exc:
            print(f"⛔ {exc}")
            return 1
    if a.batch and receipt_path:
        print(f"回执: {receipt_path.name}")
    return 0


def _jobs_from_spec(spec_raw: Any) -> list[dict[str, Any]]:
    spec = unwrap_mcp_json(spec_raw)
    if isinstance(spec, list):
        items = spec
    elif isinstance(spec, dict) and isinstance(spec.get("items"), list):
        items = spec["items"]
    elif isinstance(spec, dict):
        if str(spec.get("status") or "").lower() == "requires_credit" and not (
            spec.get("download_url") or spec.get("audio_url") or spec.get("url")
        ):
            raise TransportError("MCP audio-download 返回 requires_credit：请先向用户确认消耗下载额度后，再带 confirm=true 重新调用。")
        items = [spec]
    else:
        raise TransportError("--spec-json 内容格式无法识别")
    out: list[dict[str, Any]] = []
    for it in items:
        if not isinstance(it, dict):
            continue
        url = it.get("download_url") or it.get("audio_url") or it.get("url")
        if not url:
            if str(it.get("status") or "").lower() == "requires_credit":
                raise TransportError("包含 requires_credit 条目：需用户确认后再带 confirm=true 获取 download_url。")
            raise TransportError("--spec-json 里缺少 download_url / audio_url / url")
        out.append({
            "url": url,
            "clip_id": it.get("clip_id") or it.get("audio_id") or it.get("id"),
            "title": it.get("title"),
            "role": it.get("role") or it.get("stem_type") or it.get("stem_name"),
            "take": it.get("take"),
            "filename": it.get("filename"),
        })
    if not out:
        raise TransportError("--spec-json 里没有可下载条目")
    return out


def fetch_main(argv: list[str] | None = None, *, opener: Any = None) -> int:
    utf8_stdio()
    ap = argparse.ArgumentParser(prog="sp.py mcp-fetch", description="原样无损下载 Suno MCP 官方下载链接并可选直接入库")
    ap.add_argument("--url", help="Suno MCP audio-download 返回的官方下载 URL")
    ap.add_argument("--spec-json", help="直接传入 Suno MCP audio-download / batch 返回的 JSON 文件")
    ap.add_argument("--batch", help="批量下载清单 JSON（items: [{url, clip_id, title, role, take, filename}]）")
    ap.add_argument("--out", help="目标目录（默认写到项目的 inbox/ 或 inbox/stems/）")
    ap.add_argument("--project", help="目标项目（目录或歌名）；传入时会更新 takes.csv")
    ap.add_argument("--clip-id", help="clip ID")
    ap.add_argument("--title", help="歌名")
    ap.add_argument("--role", help="分轨角色（下载分轨时填，如 lead_vocals / drums / guitar）")
    ap.add_argument("--take", type=int, choices=[1, 2], help="分轨 Take 编号（1 或 2，用于双套分轨不重名）")
    ap.add_argument("--filename", help="指定文件名")
    ap.add_argument("--extra-host", action="append", default=[], help="额外允许的 HTTPS 主机后缀")
    ap.add_argument("--ingest", action="store_true", help="下载完成后立即运行 sp.py ingest")
    ap.add_argument("--stem-take", type=int, choices=[1, 2], help="传给 ingest 的 --stem-take (1 或 2)")
    ap.add_argument("--timeout", type=float, default=180.0, help="单文件超时秒数")
    a = ap.parse_args(argv)

    proj = resolve_project(a.project) if a.project else None
    if a.ingest and not proj:
        print("⛔ --ingest 需要配合 --project <歌名>")
        return 2
    if not a.out and not proj:
        print("⛔ 需要指定 --out <目录> 或 --project <歌名>")
        return 2

    try:
        extra_hosts = tuple(_validate_extra_host_pattern(h) for h in a.extra_host)
    except TransportError as exc:
        print(f"⛔ {exc}")
        return 2
    allowed = DEFAULT_FETCH_HOSTS + extra_hosts

    jobs: list[dict[str, Any]] = []
    if a.batch:
        try:
            jobs = _load_batch_entries(Path(a.batch), "url")
        except TransportError as exc:
            print(f"⛔ {exc}")
            return 2
    elif a.spec_json:
        raw_spec = read_json(Path(a.spec_json), None)
        if raw_spec is None:
            print(f"⛔ 无法读取 --spec-json: {a.spec_json}")
            return 2
        try:
            jobs = _jobs_from_spec(raw_spec)
        except TransportError as exc:
            print(f"⛔ {exc}")
            return 2
    else:
        if not a.url:
            print("⛔ 需要提供 --url <官方下载链接>、--spec-json <dl.json> 或 --batch <downloads.json>")
            return 2
        jobs.append({
            "url": a.url,
            "clip_id": a.clip_id,
            "title": a.title,
            "role": a.role,
            "take": a.take,
            "filename": a.filename,
        })

    downloaded: list[dict[str, Any]] = []
    failed_err: str | None = None
    last_out_dir: Path | None = None
    try:
        for job in jobs:
            job_role = job.get("role") or job.get("stem_type")
            if a.out:
                item_dir = Path(a.out)
            else:
                item_dir = (proj / "inbox" / "stems") if job_role else (proj / "inbox")  # type: ignore[operator]
            last_out_dir = item_dir
            res = fetch_one(
                str(job["url"]),
                item_dir,
                filename=job.get("filename"),
                title=job.get("title"),
                role=job_role,
                take=job.get("take") if job.get("take") is not None else a.take,
                clip_id=job.get("clip_id"),
                allowed_hosts=allowed,
                timeout=a.timeout,
                opener=opener,
            )
            downloaded.append(res)
            sr = res.get("sample_rate") or "?"
            bd = res.get("bits_per_sample") or res.get("subtype") or "?"
            print(f"✓ {res['file']} ({res['status']} · {sr} Hz · {bd} · {res.get('codec')}) -> {res['rel_dir']}/{res['file']}")
    except TransportError as exc:
        failed_err = str(exc)
        print(f"⛔ {exc}")
    finally:
        if downloaded:
            report_dir = Path(a.out) if a.out else (proj / "inbox" if proj else last_out_dir)  # type: ignore[union-attr]
            if report_dir is not None:
                write_json(report_dir / "mcp-fetch-report.json", {"generated": now_iso(), "count": len(downloaded), "items": downloaded})
            if proj:
                full_clips = [
                    {"id": d["clip_id"], "title": d.get("title") or Path(d["file"]).stem}
                    for d in downloaded
                    if d.get("clip_id") and not d.get("role")
                ]
                if full_clips:
                    csv_path, added = merge_clips_into_takes(proj, full_clips, downloaded_by="mcp-fetch", channel="mcp")
                    print(f"takes.csv: {csv_path.name}（新增 {added} 条）")

    if failed_err is not None:
        return 1

    if a.ingest and proj is not None:
        from ingest_audio import ingest  # noqa: PLC0415

        spec = ingest(proj, stem_take=a.stem_take)
        if spec.get("blocking"):
            for b in spec["blocking"]:
                print("⛔", b)
            return 1
        print(f"ingest 完成: 整曲 {spec['summary'].get('n_mix', 0)}，分轨 {spec['summary'].get('n_stems', 0)}")
    return 0


def library_main(argv: list[str] | None = None) -> int:
    utf8_stdio()
    ap = argparse.ArgumentParser(prog="sp.py library-sync", description="把 Suno MCP 曲库/分轨 JSON 转成结构化清单与待下载计划")
    ap.add_argument("input_json", help="MCP library-list / library-search / audio-retrieve / audio-stems-retrieve 的 JSON 文件")
    ap.add_argument("--project", help="可选：把新歌并入 <项目>/04_takes/takes.csv")
    ap.add_argument("--out", help="输出结构化摘要 JSON 路径")
    ap.add_argument("--plan-downloads", help="可选：生成 MCP audio-download 核对清单（标记 requires_credit_check=true）")
    ap.add_argument("--format", default="wav", choices=["wav", "mp3"], help="待下载计划的预期格式（默认 wav）")
    a = ap.parse_args(argv)

    src = Path(a.input_json)
    payload = read_json(src, None)
    if payload is None:
        print(f"⛔ 无法读取 JSON: {src}")
        return 2
    clips, stems = extract_mcp_clips(payload)
    if payload and not clips and not stems:  # dict、list 或其他非空内容一样：一条都解析不出就报错
        print(f"⛔ 未从 JSON 里解析出任何歌曲或分轨条目: {src.name}")
        return 2

    summary_clips = []
    for c in clips:
        meta = c.get("metadata") if isinstance(c.get("metadata"), dict) else {}
        summary_clips.append({
            "id": c.get("id"),
            "title": c.get("title"),
            "status": c.get("status"),
            "song_url": c.get("song_url"),
            "model": meta.get("model") or c.get("model"),
            "duration": meta.get("duration"),
            "style": meta.get("style"),
            "negative_style": meta.get("negative_style"),
            "max_mode": meta.get("max_mode"),
            "visibility": c.get("visibility"),
            "created_at": c.get("created_at"),
        })

    out_doc = {
        "generated": now_iso(),
        "source": src.name,
        "clip_count": len(summary_clips),
        "stem_count": len(stems),
        "clips": summary_clips,
        "stems": stems,
    }
    if a.out:
        write_json(Path(a.out), out_doc)
        print(f"曲库摘要: {a.out}（歌曲 {len(summary_clips)} 条，分轨 {len(stems)} 条）")
    else:
        print(f"曲库解析: 歌曲 {len(summary_clips)} 条，分轨 {len(stems)} 条")
        for c in summary_clips[:20]:
            print(f"  {c.get('id')}  {c.get('title') or ''}  [{c.get('status') or ''}]  {c.get('model') or ''}")
        for st in stems[:24]:
            print(f"  take {st.get('take')}  {st.get('stem_type')}  -> {st.get('audio_id')} [{st.get('status') or ''}]")

    if a.project and clips:
        proj = resolve_project(a.project)
        csv_path, added = merge_clips_into_takes(proj, clips, channel="mcp")
        print(f"已同步至 takes.csv: {csv_path}（新增 {added} 条）")

    if a.plan_downloads:
        dl_items = []
        for c in summary_clips:
            if c.get("id") and str(c.get("status") or "complete").lower() == "complete":
                dl_items.append({
                    "id": c["id"],
                    "title": c.get("title"),
                    "format": a.format,
                    "mcp_tool": "audio-download",
                    "initial_confirm": False,
                    "requires_credit_check": True,
                })
        for st in stems:
            if st.get("audio_id") and str(st.get("status") or "complete").lower() == "complete":
                dl_items.append({
                    "id": st["audio_id"],
                    "role": st.get("stem_type"),
                    "stem_type": st.get("stem_type"),
                    "take": st.get("take"),
                    "format": a.format,
                    "mcp_tool": "audio-download",
                    "initial_confirm": False,
                    "requires_credit_check": True,
                })
        plan_doc = {
            "generated": now_iso(),
            "policy": "先不带 confirm 调用 MCP audio-download；若返回 requires_credit 必须先向用户确认再传 confirm=true。",
            "count": len(dl_items),
            "items": dl_items,
        }
        write_json(Path(a.plan_downloads), plan_doc)
        print(f"待下载核对清单: {a.plan_downloads}（{len(dl_items)} 项）")
    return 0


# ------------------------------------------------------------------ MCP Payload Builder (Mode C / Mode A)
_VARIETY_TO_INT = {
    "off": 0, "끔": 0, "关": 0,
    "normal": 1, "보통": 1, "정상": 1, "正常": 1,
    "high": 2, "높음": 2, "高": 2,
    "extra": 3,
    "max": 4, "최대": 4,
}
_TRUE_VALS = {"on", "true", "yes", "y", "1", "开", "开启", "켬"}
_FALSE_VALS = {"off", "false", "no", "n", "0", "关", "关闭", "끔", ""}


def _strip_paren_note(val: str) -> str:
    return re.sub(r"\s*[（(][^()（）]*[)）]\s*$", "", str(val or "")).strip()


def _parse_bool_flag(val: str | None, name: str) -> bool:
    s = _strip_paren_note(val or "").lower()
    if s in _TRUE_VALS:
        return True
    if s in _FALSE_VALS:
        return False
    raise TransportError(f"Settings「{name}」需为 On/Off，收到 {val!r}")


def _parse_unit_slider(val: str | None, name: str) -> float | None:
    s = _strip_paren_note(val or "").rstrip("%").strip()
    if not s:
        return None
    try:
        num = float(s)
    except ValueError as exc:
        raise TransportError(f"Settings「{name}」需为 0–100 数值，收到 {val!r}") from exc
    if not 0.0 <= num <= 100.0:
        raise TransportError(f"Settings「{name}」超出 0–100 范围: {num}")
    return round(num / 100.0, 4)


def build_mcp_payload(
    card_path: Path,
    *,
    slug_base: str | None = None,
    round_num: int = 1,
    idx: int = 1,
    confirm_max_mode: bool = False,   # 2026-12-18 起不再需要：Max Mode 默认开（本项目约定），留着只为兼容旧调用
    allow_wild: bool = False,
    no_max_mode: bool = False,
    model_override: str | None = None,
) -> dict[str, Any]:
    """Convert a suno-input.md card into an official Suno MCP `audio-create` argument payload."""
    from char_budget import _brief_creative, _user_requests, parse_sections, parse_settings, wild_asked  # noqa: PLC0415

    if not card_path.is_file():
        raise TransportError(f"找不到输入卡: {card_path}")
    text = card_path.read_text(encoding="utf-8-sig", errors="replace")
    secs = parse_sections(text)
    st = parse_settings(secs.get("settings", ""))

    title = (secs.get("title") or "").strip()
    style = (secs.get("style") or "").strip()
    exclude = (secs.get("exclude") or "").strip()
    lyrics = (secs.get("lyrics") or "").strip()

    if not title:
        raise TransportError(f"输入卡缺少 ## Title: {card_path}")
    if not style:
        raise TransportError(f"输入卡缺少 ## Style: {card_path}")
    if len(title) > 256:
        raise TransportError(f"Title 超过 256 字符 ({len(title)}): {card_path.name}")
    if len(style) > 1000:
        raise TransportError(f"Style 超过 1000 字符 ({len(style)}): {card_path.name}")
    if len(exclude) > 1000:
        raise TransportError(f"Exclude 超过 1000 字符 ({len(exclude)}): {card_path.name}")

    instrumental = _parse_bool_flag(st.get("instrumental"), "Instrumental")
    if instrumental and lyrics:
        raise TransportError(f"Instrumental=On 时 ## Lyrics 必须留空: {card_path.name}")
    if not instrumental and not lyrics:
        raise TransportError(f"非纯器乐歌曲缺少 ## Lyrics: {card_path.name}")
    if len(lyrics) > 5000:
        raise TransportError(f"Lyrics 超过 5000 字符 ({len(lyrics)}): {card_path.name}")

    raw_model = _strip_paren_note(model_override or st.get("model") or secs.get("model") or "v6.1")
    ml = raw_model.lower()
    model_val = "v6.1" if ml in ("", "latest", "flagship", "latest-flagship") else raw_model

    proj = next((p for p in card_path.resolve().parents if (p / "project.json").is_file()), None)
    if "wild" in model_val.lower() and not allow_wild:
        brief_txt = _brief_creative(proj) if proj else ""
        if not wild_asked(_user_requests(brief_txt) if brief_txt else ""):
            raise TransportError("卡上写的是 wild 模型，但 02_brief/brief-creative.md 的 user_requests 里没有用户要求 wild 的原话，或者原话最后说的是不要、换回 (CB-22)。"
                                 "用户说过就把原话抄进那一行再跑；没说过就把 Model 改成 v6.1")

    controls: dict[str, Any] = {}
    if "variety" in st and st["variety"].strip():
        vk = _strip_paren_note(st["variety"]).lower()
        if vk not in _VARIETY_TO_INT:
            raise TransportError(f"Settings「Variety」取值无效: {st['variety']!r}")
        controls["variety"] = _VARIETY_TO_INT[vk]
    for card_k, mcp_k in (("weirdness", "weirdness"), ("style influence", "style_influence"), ("style_influence", "style_influence")):
        if card_k in st and st[card_k].strip():
            controls[mcp_k] = _parse_unit_slider(st[card_k], card_k)

    vg_raw = _strip_paren_note(st.get("vocal gender") or st.get("vocal_gender") or "").lower()
    vocal_gender = {"male": "male", "男": "male", "男声": "male", "남성": "male",
                    "female": "female", "女": "female", "女声": "female", "여성": "female"}.get(vg_raw, "")

    # Max Mode 默认开（本项目约定，2026-12-18；先按 references/ego-operator.md 得到使用者对积分的同意）：
    # 卡里写 On 或没写这一行都传 max_mode=true；只有卡里写 Off 或命令行加 --no-max-mode 才不传。
    raw_mm = st.get("max mode") or st.get("max_mode")
    max_req = True if not (raw_mm or "").strip() else _parse_bool_flag(raw_mm, "Max Mode")
    warnings: list[str] = []
    if no_max_mode:
        max_req = False
        warnings.append("加了 --no-max-mode：这次不传 max_mode（默认是开的）")
    elif not max_req:
        warnings.append("输入卡写了 Max Mode: Off：这次不传 max_mode（默认是开的，本项目约定，2026-12-18）")
    pers = _strip_paren_note(st.get("personalize") or "")
    if pers and pers.lower() not in ("off", "关", "끔", "false", "0"):
        warnings.append("Personalize 不是 Off：Suno MCP audio-create 无独立 personalize 参数，请确认账号默认设置")

    raw_base = (slug_base or (proj.name if proj else card_path.stem) or title).strip()
    ascii_slug = re.sub(r"[^a-z0-9-]+", "-", raw_base.lower()).strip("-")
    if not ascii_slug:
        ascii_slug = f"song-{hashlib.sha256(raw_base.encode('utf-8')).hexdigest()[:6]}"
    else:
        ascii_slug = ascii_slug[:32]
    content_blob = json.dumps(
        {
            "title": title, "style": style, "exclude": exclude, "lyrics": lyrics,
            "model": model_val, "instrumental": instrumental, "controls": controls,
            "vocal_gender": vocal_gender, "max_mode": bool(max_req),
        },
        ensure_ascii=False, sort_keys=True,
    )
    content_sig = hashlib.sha256(content_blob.encode("utf-8")).hexdigest()[:8]
    idem_key = f"{ascii_slug}-r{round_num}-{idx}-{content_sig}"[:64]
    args_dict: dict[str, Any] = {
        "title": title,
        "style": style,
        "model": model_val,
        "idempotency_key": idem_key,
    }
    if instrumental:
        args_dict["instrumental"] = True
    else:
        args_dict["lyrics"] = lyrics
    if exclude and exclude.lower() not in ("none", "(none)", "无", "n/a"):
        args_dict["negative_style"] = exclude
    if vocal_gender:
        args_dict["vocal_gender"] = vocal_gender
    if controls:
        args_dict["controls"] = controls
    if max_req:
        args_dict["max_mode"] = True

    return {
        "card": card_path.name,
        "title": title,
        "model_resolved": model_val,
        "max_mode_requested": max_req,
        "requires_user_confirm": [],
        "mcp_tool": "audio-create",
        "mcp_args": args_dict,
        "warnings": warnings,
    }


def payload_main(argv: list[str] | None = None) -> int:
    utf8_stdio()
    ap = argparse.ArgumentParser(prog="sp.py mcp-payload", description="将 suno-input.md 转换为官方 Suno MCP audio-create 参数 JSON")
    ap.add_argument("cards", nargs="*", help="suno-input.md 路径（省略时配合 --project 使用）")
    ap.add_argument("--project", help="项目名或目录（自动读取 03_suno_inputs/suno-input.md）")
    ap.add_argument("--round", type=int, default=1, help="轮次编号（用于 idempotency_key，默认 1）")
    ap.add_argument("--model", help="覆盖模型名（默认把 latest-flagship 当成 v6.1；卡上写了 v6 就照 v6 送）")
    ap.add_argument("--confirm-max-mode", action="store_true", help="已不需要（2026-12-18 起 Max Mode 默认开），留着兼容旧命令")
    ap.add_argument("--no-max-mode", action="store_true", help="这次不开 Max Mode（默认开；卡里写 Max Mode: Off 也一样）")
    ap.add_argument("--allow-wild", action="store_true", help="用户当次明确要求 wild（v6.1-wild / v6-wild）时放行")
    ap.add_argument("--out", help="将生成的 JSON 写入文件路径")
    ap.add_argument("--json", action="store_true", help="标准输出打印纯 JSON")
    a = ap.parse_args(argv)

    card_paths: list[Path] = [Path(c) for c in a.cards]
    if not card_paths and a.project:
        proj = resolve_project(a.project)
        card_paths = [proj / "03_suno_inputs" / "suno-input.md"]
    if not card_paths:
        print("⛔ 需要提供 suno-input.md 路径或 --project <歌名>")
        return 2

    items: list[dict[str, Any]] = []
    try:
        for i, cp in enumerate(card_paths, 1):
            items.append(build_mcp_payload(
                cp,
                slug_base=Path(a.project).resolve().name if a.project and len(card_paths) == 1 else None,
                round_num=a.round,
                idx=i,
                confirm_max_mode=a.confirm_max_mode,
                allow_wild=a.allow_wild,
                no_max_mode=a.no_max_mode,
                model_override=a.model,
            ))
    except TransportError as exc:
        print(f"⛔ {exc}")
        return 2

    doc = items[0] if len(items) == 1 else {"generated": now_iso(), "count": len(items), "items": items}
    if a.out:
        write_json(Path(a.out), doc)
        print(f"✓ MCP audio-create 参数已生成: {a.out}（{len(items)} 项）")
        if not a.json:
            for it in items:
                for w in it.get("warnings") or []:
                    print(f"[WARN] {it['card']}: {w}")
    if a.json or not a.out:
        print(json.dumps(doc, ensure_ascii=False, indent=2))
        if not a.json:
            for it in items:
                for w in it.get("warnings") or []:
                    print(f"[WARN] {it['card']}: {w}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    if len(sys.argv) >= 2 and sys.argv[1] in ("upload", "fetch", "library", "payload"):
        sub_cmd = sys.argv[1]
        rest = sys.argv[2:]
        if sub_cmd == "upload":
            sys.exit(upload_main(rest))
        if sub_cmd == "fetch":
            sys.exit(fetch_main(rest))
        if sub_cmd == "payload":
            sys.exit(payload_main(rest))
        sys.exit(library_main(rest))
    sys.exit(1)

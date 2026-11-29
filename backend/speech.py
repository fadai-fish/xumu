"""ASR and Edge-TTS speech services; never execute or modify decision tasks."""

import asyncio
import io
import re
import wave
from threading import Lock

import math
import os
from pathlib import Path
from urllib.parse import urlparse

from dotenv import dotenv_values
from openai import AsyncOpenAI, APIConnectionError, APIStatusError, APITimeoutError

from .db import PROJECT_ROOT

MAX_BYTES = 10 * 1024 * 1024
MAX_SECONDS = 60
# Local validation support, not a claim that an unconfigured provider accepts every format.
FORMATS = {
    "webm": ("audio/webm",),
    "wav": ("audio/wav", "audio/x-wav", "audio/wave"),
    "ogg": ("audio/ogg",),
    "mp4": ("audio/mp4", "audio/x-m4a"),
    "mp3": ("audio/mpeg", "audio/mp3"),
}
DEFAULT_FORMATS = "webm,wav,ogg,mp4,mp3"
_model_lock = Lock()
_recognizer = None
_model_directory = None


class SpeechError(Exception):
    def __init__(self, message, status_code=502):
        super().__init__(message)
        self.status_code = status_code


def config(require_service=True):
    local = dotenv_values(PROJECT_ROOT / ".env")

    def value(name, default=""):
        return (os.environ.get(name, local.get(name)) or default).strip()

    engine = value("ASR_BACKEND", "sensevoice")
    if engine not in ("sensevoice", "openai"):
        raise SpeechError("ASR_BACKEND须为sensevoice或openai。", 503)
    base, key, model = (value("ASR_" + name) for name in ("BASE_URL", "API_KEY", "MODEL"))
    formats = list(dict.fromkeys(x.strip().lower() for x in value("ASR_FORMATS", DEFAULT_FORMATS).split(",")))
    if not formats or any(x not in FORMATS for x in formats):
        raise SpeechError("ASR_FORMATS配置无效，可填写webm,wav,ogg,mp4,mp3中的格式。", 503)
    try:
        timeout = float(value("ASR_TIMEOUT", "60"))
        if not math.isfinite(timeout) or not 1 <= timeout <= 300:
            raise ValueError
    except ValueError:
        raise SpeechError("ASR_TIMEOUT须为1至300秒。", 503) from None
    if base:
        url = urlparse(base)
        if url.scheme not in ("http", "https") or not url.netloc or url.username or url.password or url.query or url.fragment:
            raise SpeechError("ASR_BASE_URL须为有效的HTTP(S)接口基础地址，不含认证信息或查询参数。", 503)
    if engine == "sensevoice":
        directory = Path(value("ASR_MODEL_DIR", "runtime/sensevoice"))
        if not directory.is_absolute():
            directory = PROJECT_ROOT / directory
        configured = all((directory / name).is_file() for name in ("model.int8.onnx", "tokens.txt"))
        if require_service and not configured:
            raise SpeechError("本地SenseVoiceSmall模型尚未安装，请按运行说明下载模型；仍可使用文字输入。", 503)
        return {"engine": engine, "directory": directory, "configured": configured,
                "timeout": timeout, "formats": ["wav"]}
    if require_service and not all((base, key, model)):
        raise SpeechError("语音识别服务尚未配置，请在本地.env设置ASR_BASE_URL、ASR_API_KEY和ASR_MODEL；可继续使用文字输入。", 503)
    return {"engine": engine, "configured": all((base, key, model)), "base": base, "key": key, "model": model, "timeout": timeout, "formats": formats}


def capabilities():
    settings = config(require_service=False)
    return {
        "configured": settings["configured"],
        "engine": settings["engine"],
        "formats": settings["formats"],
        "max_seconds": MAX_SECONDS,
        "max_bytes": MAX_BYTES,
    }


def validate_audio(data, filename, content_type):
    if not data:
        raise SpeechError("音频文件为空，请重新录音。", 422)
    if len(data) > MAX_BYTES:
        raise SpeechError("音频文件不能超过10MB，请缩短录音后重试。", 413)
    ext = Path(filename or "").suffix.lower().lstrip(".")
    ext = {"m4a": "mp4", "wave": "wav"}.get(ext, ext)
    mime = (content_type or "").split(";", 1)[0].strip().lower()
    if ext not in FORMATS or mime not in (*FORMATS[ext], "application/octet-stream"):
        raise SpeechError("音频格式不受支持或文件类型不一致，请使用WebM、WAV、OGG、MP4/M4A或MP3。", 415)
    # Basic container checks; decoding and transcription belong to the configured ASR service.
    valid = {
        "webm": data.startswith(b"\x1a\x45\xdf\xa3") and b"webm" in data[:4096],
        "wav": data.startswith(b"RIFF") and data[8:12] == b"WAVE",
        "ogg": data.startswith(b"OggS"),
        "mp4": data[4:8] == b"ftyp",
        "mp3": data.startswith(b"ID3") or (len(data) > 1 and data[0] == 255 and data[1] & 224 == 224),
    }[ext]
    if not valid:
        raise SpeechError("音频内容与声明的格式不一致或文件已损坏，请重新录音。", 415)
    return ext


def local_transcribe(data, directory):
    global _recognizer, _model_directory
    try:
        import numpy as np
        import sherpa_onnx
    except ImportError:
        raise SpeechError("本地语音依赖未安装，请安装backend/requirements.txt。", 503) from None
    try:
        with wave.open(io.BytesIO(data), "rb") as audio:
            if (audio.getnchannels(), audio.getsampwidth(), audio.getframerate(), audio.getcomptype()) != (1, 2, 16000, "NONE"):
                raise SpeechError("本地SenseVoiceSmall接收16kHz、单声道、16位PCM WAV；请通过页面重新录音。", 415)
            count = audio.getnframes()
            if not 0 < count <= 16000 * (MAX_SECONDS + 1):
                raise SpeechError("录音为空或超过60秒，请重新录音。", 422)
            pcm = audio.readframes(count)
            if len(pcm) != count * 2:
                raise SpeechError("WAV音频数据不完整，请重新录音。", 422)
    except (wave.Error, EOFError):
        raise SpeechError("WAV音频已损坏，请重新录音。", 415) from None
    # One shared local recognizer, no background queue; timed-out work cannot overlap it.
    if not _model_lock.acquire(blocking=False):
        raise SpeechError("本地语音识别仍在处理上一段录音，请稍后重试。", 503)
    try:
        if _recognizer is None or _model_directory != directory:
            _recognizer = sherpa_onnx.OfflineRecognizer.from_sense_voice(
                model=str(directory / "model.int8.onnx"), tokens=str(directory / "tokens.txt"),
                num_threads=2, use_itn=True, language="auto", provider="cpu",
            )
            _model_directory = directory
        stream = _recognizer.create_stream()
        stream.accept_waveform(16000, np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768)
        _recognizer.decode_stream(stream)
        text = re.sub(r"<\|[^|]*\|>", "", stream.result.text).strip()
        if not text:
            raise SpeechError("未识别到有效文字，请重新录音或使用文字输入。", 422)
        return {"text": text}
    except SpeechError:
        raise
    except Exception:
        raise SpeechError("本地SenseVoiceSmall识别失败，请检查模型文件或使用文字输入。") from None
    finally:
        _model_lock.release()


async def transcribe(data, filename, content_type):
    ext = validate_audio(data, filename, content_type)
    settings = config()
    if ext not in settings["formats"]:
        raise SpeechError("当前ASR服务未启用该音频格式，请核对ASR_FORMATS和服务支持范围。", 415)
    if settings["engine"] == "sensevoice":
        try:
            return await asyncio.wait_for(asyncio.to_thread(local_transcribe, data, settings["directory"]), settings["timeout"])
        except TimeoutError:
            raise SpeechError("本地语音识别超时，请稍后重试或使用文字输入。", 504) from None
    try:
        async with AsyncOpenAI(base_url=settings["base"], api_key=settings["key"],
                               timeout=settings["timeout"], max_retries=0) as client:
            result = await client.audio.transcriptions.create(
                model=settings["model"],
                file=("recording." + ext, data, FORMATS[ext][0]),
                response_format="json",
            )
    except APITimeoutError:
        raise SpeechError("语音识别服务请求超时，请重新录音或使用文字输入。", 504) from None
    except APIConnectionError:
        raise SpeechError("无法连接语音识别服务，请检查ASR地址及网络，或使用文字输入。") from None
    except APIStatusError as exc:
        if exc.status_code in (401, 403):
            message = "语音识别服务认证失败，请检查后端ASR密钥及访问权限。"
        elif exc.status_code in (400, 404, 415, 422):
            message = "语音识别服务拒绝请求，请核对audio/transcriptions接口、模型及音频格式。"
        elif exc.status_code == 429:
            message = "语音识别服务额度不足或请求受限，请稍后重试或使用文字输入。"
        else:
            message = "语音识别服务调用失败，请稍后重试或使用文字输入。"
        raise SpeechError(message) from None
    except Exception:
        # Provider responses/URLs may contain credentials; never return raw exceptions.
        raise SpeechError("语音识别服务返回异常，请检查服务配置或使用文字输入。") from None
    text = getattr(result, "text", None)
    if not isinstance(text, str) or not text.strip():
        raise SpeechError("未识别到有效文字，请靠近麦克风重新录音，或使用文字输入。", 422)
    return {"text": text.strip()}


TTS_MAX_CHARS = 1000
TTS_MAX_BYTES = 10 * 1024 * 1024


def tts_config():
    local = dotenv_values(PROJECT_ROOT / ".env")

    def value(name, default):
        return str(os.environ.get(name, local.get(name, default)) or default).strip()

    enabled = value("TTS_ENABLED", "true").lower()
    if enabled not in ("true", "false"):
        raise SpeechError("TTS启用配置无效，请设置为true或false。", 503)
    settings = {"enabled": enabled == "true", "voice": value("TTS_VOICE", "zh-CN-YunxiNeural"),
                "rate": value("TTS_RATE", "+0%"), "volume": value("TTS_VOLUME", "+0%"),
                "pitch": value("TTS_PITCH", "+0Hz")}
    if not re.fullmatch(r"[a-z]{2}-[A-Z]{2}-[A-Za-z]+Neural", settings["voice"]):
        raise SpeechError("TTS音色配置无效，请使用有效的Edge中文音色名称。", 503)
    for name, unit, low, high in (("rate", "%", -90, 100), ("volume", "%", -100, 100), ("pitch", "Hz", -100, 100)):
        if not re.fullmatch(r"[+-]\d+" + unit, settings[name]) or not low <= int(settings[name][:-len(unit)]) <= high:
            raise SpeechError("TTS语速、音量或音调配置无效，请检查后端配置。", 503)
    try:
        timeout = float(value("TTS_TIMEOUT", "30"))
        if not math.isfinite(timeout) or not 1 <= timeout <= 120:
            raise ValueError
    except ValueError:
        raise SpeechError("TTS请求超时配置须为1至120秒。", 503) from None
    return settings | {"timeout": timeout}


def tts_capabilities():
    return {"enabled": tts_config()["enabled"], "max_chars": TTS_MAX_CHARS, "max_bytes": TTS_MAX_BYTES}


async def synthesize(text):
    if not isinstance(text, str) or not text.strip():
        raise SpeechError("播报文本不能为空。", 422)
    if len(text) > TTS_MAX_CHARS:
        raise SpeechError("单次播报文本不能超过1000个字符。", 422)
    settings = tts_config()
    if not settings["enabled"]:
        raise SpeechError("语音播报未启用，文字报告和语音输入仍可使用。", 503)
    try:
        import edge_tts
        import aiohttp
    except ImportError:
        raise SpeechError("语音播报依赖未安装，请安装backend/requirements.txt。", 503) from None

    async def collect():
        audio = bytearray()
        communicator = edge_tts.Communicate(text.strip(), voice=settings["voice"],
                                           rate=settings["rate"], volume=settings["volume"], pitch=settings["pitch"])
        async for chunk in communicator.stream():
            if chunk["type"] == "audio":
                audio.extend(chunk["data"])
                if len(audio) > TTS_MAX_BYTES:
                    raise SpeechError("合成音频超过10MB，请缩短播报内容。", 413)
        if not audio:
            raise SpeechError("语音服务未返回音频，请稍后重试；文字结果仍可查看。")
        return bytes(audio)

    try:
        return await asyncio.wait_for(collect(), timeout=settings["timeout"])
    except SpeechError:
        raise
    except TimeoutError:
        raise SpeechError("语音合成超时，请稍后重试；文字结果仍可查看。", 504) from None
    except edge_tts.exceptions.NoAudioReceived:
        raise SpeechError("未取得语音音频，请检查音色是否可用或稍后重试。") from None
    except aiohttp.ClientError:
        raise SpeechError("无法连接Edge语音服务或服务拒绝请求，请检查网络或稍后重试。") from None
    except (ValueError, TypeError):
        raise SpeechError("语音合成参数无效，请检查后端音色和语速配置。", 503) from None
    except Exception:
        raise SpeechError("语音服务暂时不可用，可继续查看文字报告及使用语音输入。") from None

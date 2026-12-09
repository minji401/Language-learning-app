"""
stt_engine.py
음성을 글자로 바꾸는(STT) 모듈입니다.
'어...', '음...', '그니까', 반복 발화, 말 끊김 같은 비정형 말버릇이
자동 교정으로 삭제되지 않도록 보존하고 주석(메타데이터)을 함께 추출합니다.

동작 우선순위:
1) OPENAI_API_KEY가 있고 use_openai=True이면 OpenAI Audio Transcriptions API
   (whisper-1, verbose_json, 추임새·비정형 발화 보존 prompt)를 우선 호출합니다.
2) API 키가 없거나 네트워크/API 오류·오프라인 상황이면 기존 로컬 Whisper 모델로
   자동 fallback하여 파이프라인이 중단되지 않도록 합니다.
"""

import os
import re

import librosa
import requests
import whisper

import audio_processor
import habit_translator

OPENAI_TRANSCRIBE_URL = "https://api.openai.com/v1/audio/transcriptions"
DEFAULT_OPENAI_STT_MODEL = "whisper-1"

# 추임새, 머뭇거림, 반복, 말 끊김이 자동 삭제·교정되지 않도록 유도하는 구어체 프롬프트
VERBATIM_DISFLUENCY_PROMPT = (
    "어... 음... 그니까... 음, 저기... 아, 근데... "
    "뭔가 그... 말이 잠깐 끊기거나... 어어, 그러니까 이제... "
    "반복해서 말하거나 말이 중간에 끊겨도 그대로 적어 주세요."
)

# 한국어 구어체에서 자주 나타나는 추임새(간투사/담화표지) 목록
FILLER_WORDS = [
    "어",
    "어어",
    "음",
    "음음",
    "그",
    "그니까",
    "그러니까",
    "저기",
    "저기요",
    "뭐",
    "뭐지",
    "뭐랄까",
    "아",
    "아아",
    "에",
    "저",
    "뭔가",
    "있잖아",
    "있잖아요",
    "약간",
    "그냥",
    "어...",
    "음...",
    "그니까...",
    "음,",
    "저기...",
]

# 정규화된 추임새 집합 (단어 단위 정확 매칭용)
_CLEAN_FILLER_SET = None
_MODEL_CACHE = {}


def load_whisper_model(model_name="base"):
    """
    로컬 Whisper 모델을 불러옵니다.
    처음 실행 시 모델을 다운로드하며, 같은 프로세스 내에서는 메모리 캐시를 재사용합니다.
    """
    if model_name in _MODEL_CACHE:
        return _MODEL_CACHE[model_name]

    try:
        print("[정보] 로컬 Whisper 모델 로딩 중... (처음이면 다운로드에 시간이 걸릴 수 있습니다)")
        model = whisper.load_model(model_name)
        _MODEL_CACHE[model_name] = model
        print("[정보] 로컬 Whisper 모델 로드 완료:", model_name)
        return model
    except Exception as e:
        print("[오류] 로컬 Whisper 모델을 불러오지 못했습니다:", e)
        return None


def clean_word(word):
    """
    단어 끝의 마침표, 쉼표, 물음표 등을 제거합니다.
    예: "어..." -> "어", "그니까," -> "그니까"
    """
    result = word.strip()
    marks = [".", ",", "?", "!", "~", "…", "·", '"', "'", "(", ")", "-", "—"]
    for m in marks:
        result = result.replace(m, "")
    return result.strip()


def _get_clean_filler_set():
    global _CLEAN_FILLER_SET
    if _CLEAN_FILLER_SET is None:
        _CLEAN_FILLER_SET = {clean_word(f) for f in FILLER_WORDS if clean_word(f)}
    return _CLEAN_FILLER_SET


def extract_fillers(text):
    """
    원문 텍스트에서 삭제하지 않고 보존된 추임새 단어 목록을 추출합니다.
    글자 일부가 겹치는 오탐을 막기 위해 공백 기준 단어 단위로 정확히 비교합니다.
    """
    cleaned = text.strip()
    if not cleaned:
        return []

    filler_set = _get_clean_filler_set()
    found = []
    for raw_word in cleaned.split():
        w_clean = clean_word(raw_word)
        if w_clean and w_clean in filler_set:
            found.append(w_clean)
    return found


def is_filler_word(text):
    """
    주어진 텍스트 구간이 추임새(간투사) 위주의 독립 구간인지 판별합니다.
    """
    cleaned = text.strip()
    if not cleaned:
        return False

    words = [w for w in cleaned.split() if clean_word(w)]
    if not words:
        return False

    fillers = extract_fillers(cleaned)
    filler_hit = len(fillers)

    if len(words) <= 2 and filler_hit >= 1:
        return True

    if filler_hit > 0 and filler_hit >= (len(words) / 2):
        return True

    return False


def detect_disfluencies(text):
    """
    원문 텍스트를 수정하지 않고 비정형 발화 특징(추임새/반복/말 끊김)을 탐지합니다.
    반환값 예: ["filler", "repetition", "cutoff"]
    """
    tags = []
    stripped = text.strip()
    if not stripped:
        return tags

    # 1) 추임새 포함 여부
    fillers = extract_fillers(stripped)
    if fillers:
        tags.append("filler")

    # 2) 반복 발화 탐지: 인접 단어 반복("내가 내가") 또는 인접 구문 반복("속으로 생각합니다. 속으로 생각합니다.")
    words = [clean_word(w) for w in stripped.split() if clean_word(w)]
    has_repetition = False
    for i in range(len(words) - 1):
        if words[i] == words[i + 1]:
            has_repetition = True
            break
    if not has_repetition and len(words) >= 4:
        for i in range(len(words) - 3):
            if words[i : i + 2] == words[i + 2 : i + 4]:
                has_repetition = True
                break
    if not has_repetition:
        clauses = [clean_word(c) for c in re.split(r"[.?!,]+", stripped) if clean_word(c)]
        for i in range(len(clauses) - 1):
            if clauses[i] == clauses[i + 1]:
                has_repetition = True
                break
    if has_repetition:
        tags.append("repetition")

    # 3) 말 끊김 / 말줄임 탐지
    if (
        "..." in stripped
        or "…" in stripped
        or stripped.endswith("-")
        or stripped.endswith("—")
        or stripped.endswith(",")
    ):
        tags.append("cutoff")

    return tags


def annotate_stt_segment(segment):
    """
    데모 데이터나 외부 STT 세그먼트에도 동일한 추임새/비정형 발화 메타데이터를 채워 줍니다.
    원문 text는 절대 삭제하거나 수정하지 않습니다.
    """
    text = str(segment.get("text", "")).strip()
    start_ms = int(segment.get("start_ms", 0))
    end_ms = int(segment.get("end_ms", start_ms))
    if end_ms < start_ms:
        end_ms = start_ms

    fillers_found = extract_fillers(text)
    disfluencies = detect_disfluencies(text)
    is_filler = bool(segment.get("is_filler", False)) or is_filler_word(text)

    if is_filler and "filler" not in disfluencies:
        disfluencies.insert(0, "filler")

    annotated = dict(segment)
    annotated.update(
        {
            "start_ms": start_ms,
            "end_ms": end_ms,
            "text": text,
            "is_filler": is_filler,
            "fillers_found": fillers_found,
            "disfluencies": disfluencies,
        }
    )
    return annotated


def _transcribe_with_openai(wav_path, language="ko", openai_model=None):
    """
    OpenAI Audio Transcriptions API(whisper-1, verbose_json)로
    추임새·반복·말 끊김을 원문 그대로 보존해 구간별 타임스탬프와 함께 전사합니다.
    실패하거나 키가 없으면 None을 반환해 로컬 Whisper fallback으로 넘깁니다.
    """
    api_key, _ = habit_translator.load_api_config()
    if not api_key:
        return None

    model = (
        openai_model
        or os.environ.get("BETA_STT_OPENAI_MODEL")
        or os.environ.get("OPENAI_TRANSCRIBE_MODEL")
        or DEFAULT_OPENAI_STT_MODEL
    ).strip()

    # verbose_json 세그먼트 타임스탬프는 whisper-1에서 안정적으로 지원됩니다.
    if model != "whisper-1":
        model = DEFAULT_OPENAI_STT_MODEL

    try:
        print(f"[정보] OpenAI STT({model}, language={language}) 요청 중... (비정형 발화 원문 보존 모드)")
        form_data = {
            "model": model,
            "response_format": "verbose_json",
            "timestamp_granularities[]": "segment",
            "prompt": VERBATIM_DISFLUENCY_PROMPT,
            "temperature": "0",
        }
        if language:
            form_data["language"] = language

        with open(wav_path, "rb") as audio_file:
            resp = requests.post(
                OPENAI_TRANSCRIBE_URL,
                headers={"Authorization": f"Bearer {api_key}"},
                data=form_data,
                files={"file": ("audio.wav", audio_file, "audio/wav")},
                timeout=60,
            )

        if not resp.ok:
            print(
                f"[안내] OpenAI STT 응답 오류(HTTP {resp.status_code}), "
                "로컬 Whisper fallback으로 전환합니다."
            )
            return None

        body = resp.json()
        raw_segments = body.get("segments") or []
        result_segments = []

        for seg in raw_segments:
            text = str(seg.get("text", "")).strip()
            if not text:
                continue
            start_ms = int(float(seg.get("start", 0.0)) * 1000)
            end_ms = int(float(seg.get("end", 0.0)) * 1000)
            result_segments.append(
                annotate_stt_segment(
                    {
                        "start_ms": start_ms,
                        "end_ms": end_ms,
                        "text": text,
                        "stt_source": f"openai:{model}",
                    }
                )
            )

        # 세그먼트 배열이 비어 있지만 전체 text만 돌아온 경우 단일 구간으로 안전 보존
        if not result_segments and str(body.get("text", "")).strip():
            duration_ms = int(float(body.get("duration", 0.0)) * 1000)
            result_segments.append(
                annotate_stt_segment(
                    {
                        "start_ms": 0,
                        "end_ms": max(duration_ms, 0),
                        "text": str(body.get("text", "")).strip(),
                        "stt_source": f"openai:{model}",
                    }
                )
            )

        if not result_segments:
            print("[안내] OpenAI STT 결과가 비어 있어 로컬 Whisper fallback으로 전환합니다.")
            return None

        print("[정보] OpenAI STT 전사 완료 / 구간 개수:", len(result_segments))
        print("[정보] 보존 전사 전체 텍스트:", str(body.get("text", "")).strip())
        return result_segments
    except Exception as e:
        print(f"[안내] OpenAI STT 호출 실패({e}), 로컬 Whisper fallback으로 전환합니다.")
        return None


def _transcribe_with_local_whisper(wav_path, model_name="base", language="ko", max_seconds=None):
    """
    오프라인 또는 OpenAI API 실패 시 사용하는 로컬 Whisper 전사 fallback입니다.
    """
    result_segments = []
    model = load_whisper_model(model_name)
    if model is None:
        return result_segments

    try:
        audio_data, _ = librosa.load(wav_path, sr=16000)
        if max_seconds is not None and len(audio_data) > int(16000 * max_seconds):
            audio_data = audio_data[: int(16000 * max_seconds)]

        print("[정보] 로컬 Whisper 음성 전사(STT) 시작... (추임새·비정형 발화 보존 모드)")
        result = model.transcribe(
            audio_data,
            language=language,
            initial_prompt=VERBATIM_DISFLUENCY_PROMPT,
            condition_on_previous_text=False,
            verbose=False,
        )

        for seg in result.get("segments", []):
            text = seg.get("text", "").strip()
            if not text:
                continue
            start_ms = int(seg.get("start", 0) * 1000)
            end_ms = int(seg.get("end", 0) * 1000)
            result_segments.append(
                annotate_stt_segment(
                    {
                        "start_ms": start_ms,
                        "end_ms": end_ms,
                        "text": text,
                        "stt_source": f"local:{model_name}",
                    }
                )
            )

        print("[정보] 로컬 전사된 구간 개수:", len(result_segments))
        print("[정보] 보존 전사 전체 텍스트:", result.get("text", "").strip())
        return result_segments
    except Exception as e:
        print("[오류] 로컬 음성 전사 중 문제가 발생했습니다:", e)
        err_text = str(e)
        if "WinError 2" in err_text or "지정된 파일을 찾을 수 없습니다" in err_text:
            print("[안내] ffmpeg를 찾지 못했을 가능성이 큽니다.")
            print("[안내] winget install --id Gyan.FFmpeg -e 후 터미널을 재시작해 보세요.")
        else:
            print("[안내] 파일 형식(wav/mp3/m4a)과 용량을 확인해 주세요.")
        return result_segments


def transcribe_audio(
    file_path,
    model_name="base",
    language="ko",
    output_dir=None,
    max_seconds=None,
    use_openai=True,
    openai_model=None,
):
    """
    음성 파일을 글로 전사합니다.
    1순위: OpenAI API (whisper-1, verbose_json + 비정형 발화 보존 prompt)
    2순위: 로컬 Whisper fallback (API 키 없음/오프라인/호출 실패 시)

    반환값: 세그먼트 리스트
      각 항목: {"start_ms", "end_ms", "text", "is_filler", "fillers_found", "disfluencies"}
    """
    if not os.path.exists(file_path):
        print("[오류] STT할 음성 파일을 찾을 수 없습니다:", file_path)
        print("[안내] input 폴더에 .wav, .mp3, .m4a 파일을 넣어 주세요.")
        return []

    wav_path = audio_processor.convert_to_wav(
        file_path, output_dir=output_dir, max_seconds=max_seconds
    )
    if wav_path is None:
        print("[오류] STT용 wav 준비에 실패했습니다.")
        return []

    if use_openai:
        openai_segments = _transcribe_with_openai(
            wav_path,
            language=language,
            openai_model=openai_model,
        )
        if openai_segments is not None:
            return openai_segments

    return _transcribe_with_local_whisper(
        wav_path,
        model_name=model_name,
        language=language,
        max_seconds=max_seconds,
    )


class AttemptTranscriptionError(RuntimeError):
    """짧은 말하기 시도를 전사하지 못했을 때(엔진 실패) 발생합니다. 무음과 구분하기 위해 씁니다."""


def transcribe_attempt(file_path, language="en", output_dir=None, use_openai=True, model_name="base"):
    """
    '지금 말해보기'의 짧은 영어 발화를 전사합니다.
    기존 transcribe_audio와 달리 한국어 추임새 보존 프롬프트를 넣지 않고,
    실패(예외)와 무음(status='empty')을 구분해 돌려줍니다.

    반환: {"status": "ok" | "empty", "text": str, "stt_source": str}
    실패: AttemptTranscriptionError
    """
    if not os.path.exists(file_path):
        raise AttemptTranscriptionError("audio file not found")

    wav_path = audio_processor.convert_to_wav(file_path, output_dir=output_dir)
    if wav_path is None:
        raise AttemptTranscriptionError("could not prepare wav audio")

    errors = []

    if use_openai:
        api_key, _ = habit_translator.load_api_config()
        if api_key:
            model = (
                os.environ.get("BETA_STT_OPENAI_MODEL")
                or os.environ.get("OPENAI_TRANSCRIBE_MODEL")
                or DEFAULT_OPENAI_STT_MODEL
            ).strip()
            try:
                form_data = {"model": model, "response_format": "json", "temperature": "0"}
                if language:
                    form_data["language"] = language
                with open(wav_path, "rb") as audio_file:
                    resp = requests.post(
                        OPENAI_TRANSCRIBE_URL,
                        headers={"Authorization": f"Bearer {api_key}"},
                        data=form_data,
                        files={"file": ("attempt.wav", audio_file, "audio/wav")},
                        timeout=60,
                    )
                if resp.ok:
                    text = str(resp.json().get("text", "")).strip()
                    return {
                        "status": "ok" if text else "empty",
                        "text": text,
                        "stt_source": f"openai:{model}",
                    }
                errors.append(f"openai HTTP {resp.status_code}")
            except Exception as e:  # 네트워크 오류 등은 로컬 fallback으로 넘깁니다.
                errors.append(f"openai {type(e).__name__}")

    model = load_whisper_model(model_name)
    if model is None:
        errors.append("local whisper unavailable")
        raise AttemptTranscriptionError("; ".join(errors))
    try:
        audio_data, _ = librosa.load(wav_path, sr=16000)
        result = model.transcribe(
            audio_data,
            language=language,
            condition_on_previous_text=False,
            verbose=False,
        )
    except Exception as e:
        errors.append(f"local whisper {type(e).__name__}")
        raise AttemptTranscriptionError("; ".join(errors)) from e
    text = str(result.get("text", "")).strip()
    return {"status": "ok" if text else "empty", "text": text, "stt_source": f"local:{model_name}"}

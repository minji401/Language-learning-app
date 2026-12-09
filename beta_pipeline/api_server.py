"""
api_server.py
Expo 모바일 앱(apps/mobile)에서 beta_pipeline을 바로 테스트할 수 있도록
FastAPI HTTP 서버(/health, /api/v1/analyze)를 제공합니다.

실행 예:
  uvicorn api_server:app --app-dir beta_pipeline --host 0.0.0.0 --port 8000
"""

import base64
from collections import Counter
import os
from pathlib import Path
import sys
import tempfile

from fastapi import Depends, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

if __package__:
    from .api_security import require_analysis_access
else:
    from api_security import require_analysis_access

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

import audio_processor
import data_mapper
import diarizer
import habit_translator
import stt_engine

WHISPER_MODEL = os.environ.get("BETA_WHISPER_MODEL", "base")

FILLER_ENGLISH_MAP = {
    "어": "Uh / Um",
    "어어": "Uh...",
    "음": "Um / Well",
    "음음": "Um...",
    "그": "Like / Uh",
    "그니까": "I mean / So basically",
    "그러니까": "I mean / So",
    "저기": "Excuse me / Um",
    "저기요": "Excuse me",
    "뭐": "Like / Well",
    "뭐지": "What is it...",
    "뭐랄까": "How should I put it",
    "아": "Oh / Ah",
    "아아": "Oh...",
    "에": "Uh",
    "저": "Um / Well",
    "뭔가": "Kind of / Something like",
    "있잖아": "You know",
    "있잖아요": "You know",
    "약간": "Kind of / A bit",
    "그냥": "Just",
}

app = FastAPI(title="Contextual Echo Beta Speech Pipeline API", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _to_mobile_response(conversation, duration_ms):
    """
    beta_pipeline의 conversation 결과를 apps/mobile/lib/services/speechApi.ts의
    SpeechAnalysisResponse 스키마로 변환합니다.
    """
    summary = conversation.get("summary") or {}
    events = conversation.get("events") or []
    flows = conversation.get("utterance_flows") or []
    translation = conversation.get("translation") or {}
    validation = translation.get("validation") or {}
    overall = translation.get("overall_summary") or {}

    translation_by_utt = {
        item.get("utterance_id"): item for item in (translation.get("translations") or [])
    }

    mobile_events = []
    speaker_durations = Counter()
    filler_counts = Counter()
    hesitation_durations = []

    # 1) 발화 카드(speech/filler)는 utterance_flows와 1:1 매핑해 모든 발화에 원어민 표현이 빠짐없이 붙도록 구성
    for fl in flows:
        speaker_id = fl.get("speaker") or "SPEAKER_UNKNOWN"
        start_ms = int(fl.get("start_ms", 0))
        end_ms = int(fl.get("end_ms", start_ms))
        dur_ms = max(0, end_ms - start_ms)
        speaker_durations[speaker_id] += dur_ms

        for fw in fl.get("fillers") or []:
            filler_counts[fw] += 1

        disfluencies = fl.get("disfluencies") or []
        habit_tag = ", ".join(disfluencies) if disfluencies else "none"
        raw_text = (fl.get("raw_text") or "").strip()
        is_filler_only = stt_engine.is_filler_word(raw_text)

        tr = translation_by_utt.get(fl["utterance_id"])
        suggestion = None
        if tr and (tr.get("native_expression") or "").strip():
            val_info = tr.get("validation") or {}
            suggestion = {
                "expression": tr.get("native_expression") or "",
                "clean_expression": tr.get("clean_native_expression") or "",
                "korean_meaning": tr.get("korean_meaning") or "",
                "usage_context": tr.get("habit_context") or "",
                "coaching_tip": tr.get("learning_tip") or "",
                "validation_passed": bool(val_info.get("passed", True)),
            }

        mobile_events.append(
            {
                "speaker_id": speaker_id,
                "event_type": "filler" if is_filler_only else "speech",
                "start_ms": start_ms,
                "end_ms": end_ms,
                "duration_ms": dur_ms,
                "raw_text": raw_text,
                "preserved_habit_tag": habit_tag,
                "target_language_suggestion": suggestion,
            }
        )

    # 2) 침묵 이벤트는 스키마 호환 및 내부 통계용으로 유지 (UI에서는 pause 카드를 숨김)
    for idx, ev in enumerate(events):
        if ev["type"] != "silence":
            continue
        prev_speaker = "SPEAKER_UNKNOWN"
        next_speaker = None
        for back in range(idx - 1, -1, -1):
            if events[back]["type"] != "silence":
                prev_speaker = events[back].get("speaker") or "SPEAKER_UNKNOWN"
                break
        for fwd in range(idx + 1, len(events)):
            if events[fwd]["type"] != "silence":
                next_speaker = events[fwd].get("speaker") or "SPEAKER_UNKNOWN"
                break

        if ev["label"] == "hesitation":
            hesitation_durations.append(int(ev["duration_ms"]))

        is_transition = bool(next_speaker and next_speaker != prev_speaker)
        pause_item = {
            "speaker_id": prev_speaker,
            "event_type": "pause",
            "start_ms": int(ev["start_ms"]),
            "end_ms": int(ev["end_ms"]),
            "duration_ms": int(ev["duration_ms"]),
            "raw_text": "",
            "preserved_habit_tag": ev.get("label", "short_pause"),
            "target_language_suggestion": None,
            "pause_context": "speaker_transition" if is_transition else "within_turn",
        }
        if is_transition and next_speaker:
            pause_item["next_speaker_id"] = next_speaker
        mobile_events.append(pause_item)

    mobile_events.sort(key=lambda item: (item["start_ms"], 0 if item["event_type"] != "pause" else 1))

    total_speech_ms = sum(speaker_durations.values())
    if speaker_durations:
        speaker_stats = [
            {
                "speaker_id": spk,
                "speech_duration_ms": int(ms),
                "occupancy_ratio": round(ms / total_speech_ms, 3) if total_speech_ms > 0 else 1.0,
            }
            for spk, ms in speaker_durations.most_common()
        ]
    else:
        speaker_stats = [
            {
                "speaker_id": "SPEAKER_UNKNOWN",
                "speech_duration_ms": 0,
                "occupancy_ratio": 1.0,
            }
        ]

    top_fillers = [
        {
            "source_habit": word,
            "count": int(cnt),
            "english_equivalent": FILLER_ENGLISH_MAP.get(word, "Um / Like"),
        }
        for word, cnt in filler_counts.most_common(3)
    ]

    avg_hesitation_ms = (
        int(round(sum(hesitation_durations) / len(hesitation_durations)))
        if hesitation_durations
        else 0
    )

    tips = []
    if overall.get("habit_summary"):
        tips.append(overall["habit_summary"])
    for tip in overall.get("learning_feedback") or []:
        if tip not in tips:
            tips.append(tip)
    if overall.get("key_takeaway") and overall["key_takeaway"] not in tips:
        tips.append(overall["key_takeaway"])
    if not tips:
        tips.append("말버릇과 머뭇거림 구간을 원어민 필러(Um, Well, I mean)로 자연스럽게 연결해 연습해 보세요.")

    hesitation_count = int(summary.get("hesitation_count", 0))
    short_pause_count = int(summary.get("short_pause_count", 0))

    return {
        "total_duration_ms": int(duration_ms),
        "preserved_transcript": conversation.get("preserved_transcript") or "(전사된 텍스트가 없습니다)",
        "translation_status": {
            "mode": "ai" if translation.get("mode") == "ai" else "fallback",
            "model": translation.get("model"),
            "fallback_reason": translation.get("fallback_reason"),
            "validation_passed": bool(validation.get("passed", False)),
        },
        "speaker_stats": speaker_stats,
        "summary": {
            "speech_count": int(summary.get("speech_count", 0)),
            "filler_count": int(summary.get("filler_count", 0)),
            "hesitation_count": hesitation_count,
            "short_pause_count": short_pause_count,
            "pause_count": hesitation_count + short_pause_count,
            "total_silence_ms": int(summary.get("total_silence_ms", 0)),
            "total_events": len(mobile_events),
        },
        "learning_feedback": {
            "top_fillers": top_fillers,
            "average_hesitation_ms": avg_hesitation_ms,
            "hesitation_count": hesitation_count,
            "english_conversation_tips": tips,
        },
        "events": mobile_events,
    }


@app.get("/health")
def health():
    return {
        "status": "ok",
        "whisper_loaded": WHISPER_MODEL in stt_engine._MODEL_CACHE,
        "vad_loaded": True,
    }


class Base64AnalyzeRequest(BaseModel):
    filename: str = "audio.m4a"
    mime_type: str = "audio/mp4"
    audio_base64: str
    hesitation_threshold_ms: int = 500
    target_lang: str = "en"


def _run_analysis_bytes(data: bytes, filename: str, hesitation_threshold_ms: int):
    if not data:
        raise HTTPException(status_code=400, detail="업로드된 음성 파일이 비어 있습니다.")

    ext = os.path.splitext(filename or "audio.m4a")[1].lower() or ".m4a"

    with tempfile.TemporaryDirectory(prefix="beta_speech_") as tmpdir:
        input_path = os.path.join(tmpdir, f"upload{ext}")
        with open(input_path, "wb") as f:
            f.write(data)

        prev_threshold = audio_processor.HESITATION_THRESHOLD_MS
        try:
            audio_processor.HESITATION_THRESHOLD_MS = max(100, int(hesitation_threshold_ms))
            silence_list = audio_processor.measure_silence(input_path, output_dir=tmpdir)
            duration_ms = audio_processor.get_audio_duration_ms(input_path, output_dir=tmpdir)
        finally:
            audio_processor.HESITATION_THRESHOLD_MS = prev_threshold

        # 1) 비정형 발화 원문 보존 전사 (OpenAI whisper-1 우선, 실패 시 로컬 Whisper fallback)
        stt_segments = stt_engine.transcribe_audio(
            input_path,
            model_name=WHISPER_MODEL,
            output_dir=tmpdir,
            use_openai=True,
        )

        # 2) 화자 분리 (OpenAI gpt-4o-transcribe-diarize 우선, 실패 시 로컬 MFCC / SPEAKER_UNKNOWN fallback)
        diarization_result = diarizer.diarize_audio(
            file_path=input_path,
            stt_segments=stt_segments,
            output_dir=tmpdir,
            use_openai=True,
        )

        # 3) 타임스탬프 overlap으로 화자 라벨 결합 (원문 보존 STT 텍스트 유지)
        stt_with_speakers = diarizer.attach_speakers(stt_segments, diarization_result)

        conversation = data_mapper.build_conversation_data(
            silence_list,
            stt_with_speakers,
            diarization_result=diarization_result,
        )
        conversation["translation"] = habit_translator.translate_habits(conversation)

        return _to_mobile_response(conversation, duration_ms=duration_ms)


@app.post("/api/v1/analyze")
async def analyze_audio(
    file: UploadFile = File(...),
    hesitation_threshold_ms: int = Form(500),
    target_lang: str = Form("en"),
    _: None = Depends(require_analysis_access),
):
    data = await file.read()
    return _run_analysis_bytes(
        data=data,
        filename=file.filename or "audio.m4a",
        hesitation_threshold_ms=hesitation_threshold_ms,
    )


@app.post("/api/v1/analyze-base64")
async def analyze_audio_base64(
    payload: Base64AnalyzeRequest,
    _: None = Depends(require_analysis_access),
):
    raw_b64 = payload.audio_base64.strip()
    if "," in raw_b64 and raw_b64.startswith("data:"):
        raw_b64 = raw_b64.split(",", 1)[1]
    try:
        data = base64.b64decode(raw_b64)
    except Exception:
        raise HTTPException(status_code=400, detail="음성 파일 base64 디코딩에 실패했습니다.")

    return _run_analysis_bytes(
        data=data,
        filename=payload.filename,
        hesitation_threshold_ms=payload.hesitation_threshold_ms,
    )

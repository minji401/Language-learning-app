"""FastAPI adapter for the mobile speech-analysis beta."""

import asyncio
import logging
import os
import sys
import tempfile
from collections import Counter
from pathlib import Path

from fastapi import Body, Depends, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware

if __package__:
    from .api_security import (
        require_analysis_access,
        require_cards_access,
        require_transcribe_access,
    )
else:
    from api_security import (
        require_analysis_access,
        require_cards_access,
        require_transcribe_access,
    )

BASE_DIR = Path(__file__).resolve().parent
MAX_UPLOAD_BYTES = 50 * 1024 * 1024
ALLOWED_EXTENSIONS = {
    ".aac",
    ".caf",
    ".flac",
    ".m4a",
    ".mp3",
    ".mp4",
    ".ogg",
    ".wav",
    ".webm",
    ".3gp",
}
UNKNOWN_SPEAKER = "SPEAKER_UNKNOWN"
FILLER_ENGLISH = {
    "어": "Uh",
    "어어": "Uh",
    "음": "Um",
    "음음": "Um",
    "그": "Well",
    "그니까": "I mean",
    "그러니까": "I mean",
    "저기": "Well",
    "저기요": "Excuse me",
    "뭐": "Well",
    "뭐지": "What was it",
    "뭐랄까": "How can I put it",
    "아": "Oh",
    "아아": "Oh",
    "에": "Uh",
    "저": "Um",
    "뭔가": "Kind of",
    "있잖아": "You know",
    "있잖아요": "You know",
    "약간": "Kind of",
    "그냥": "Just",
}

app = FastAPI(title="Contextual Echo Speech Analysis Beta", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=os.environ.get("BETA_CORS_ORIGINS", "*").split(","),
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)


@app.get("/health")
def health():
    return {"status": "ok"}


def _mobile_response(conversation):
    source_events = conversation.get("events") or []
    summary = conversation.get("summary") or {}
    translation = conversation.get("translation") or {}
    translation_mode = translation.get("mode")
    validation = translation.get("validation")
    if translation_mode not in ("ai", "fallback"):
        raise ValueError(f"Unsupported translation mode: {translation_mode}")
    if not isinstance(validation, dict) or not isinstance(validation.get("passed"), bool):
        raise ValueError("Translation validation status is missing or invalid")
    translated_items = translation.get("translations") or []
    translation_by_id = {
        item.get("utterance_id"): item
        for item in translated_items
        if isinstance(item, dict) and item.get("utterance_id")
    }

    suggestions_by_event = {}
    for flow in conversation.get("utterance_flows") or []:
        translated = translation_by_id.get(flow.get("utterance_id"))
        if not translated:
            continue
        flow_start = int(flow.get("start_ms", 0))
        flow_end = int(flow.get("end_ms", flow_start))
        matching_events = [
            index
            for index, event in enumerate(source_events)
            if event.get("type") in ("speech", "filler")
            and index not in suggestions_by_event
            and (
                (int(event.get("start_ms", 0)) < flow_end and int(event.get("end_ms", 0)) > flow_start)
                or (
                    int(event.get("start_ms", 0)) == flow_start
                    and int(event.get("end_ms", 0)) == flow_end
                )
            )
        ]
        if matching_events:
            best_index = max(
                matching_events,
                key=lambda idx: min(int(source_events[idx].get("end_ms", 0)), flow_end)
                - max(int(source_events[idx].get("start_ms", 0)), flow_start),
            )
            suggestions_by_event[best_index] = {
                "expression": translated.get("native_expression", ""),
                "clean_expression": translated.get("clean_native_expression", ""),
                "korean_meaning": translated.get("korean_meaning", ""),
                "usage_context": translated.get("habit_context", ""),
                "coaching_tip": translated.get("learning_tip", ""),
                "validation_passed": bool((translated.get("validation") or {}).get("passed")),
            }

    output_events = []
    speaker_duration = Counter()
    filler_counts = Counter()
    last_speaker = UNKNOWN_SPEAKER
    hesitation_durations = []

    for index, event in enumerate(source_events):
        source_type = event.get("type")
        is_pause = source_type == "silence"
        event_type = "pause" if is_pause else source_type
        if event_type not in ("speech", "filler", "pause"):
            raise ValueError(f"Unsupported pipeline event type: {source_type}")

        speaker = event.get("speaker") or last_speaker
        if not is_pause:
            last_speaker = speaker
            speaker_duration[speaker] += max(0, int(event.get("duration_ms", 0)))
            for filler in event.get("fillers_found") or []:
                if isinstance(filler, str) and filler:
                    filler_counts[filler] += 1
        elif event.get("label") == "hesitation":
            hesitation_durations.append(max(0, int(event.get("duration_ms", 0))))

        disfluencies = event.get("disfluencies") or []
        if is_pause:
            habit_tag = event.get("label") or "pause"
        elif event_type == "filler" and "filler" not in disfluencies:
            habit_tag = ",".join(["filler", *disfluencies])
        else:
            habit_tag = ",".join(disfluencies) or "none"

        output_event = {
            "speaker_id": speaker,
            "event_type": event_type,
            "start_ms": int(event.get("start_ms", 0)),
            "end_ms": int(event.get("end_ms", 0)),
            "duration_ms": max(0, int(event.get("duration_ms", 0))),
            "raw_text": event.get("text", ""),
            "preserved_habit_tag": habit_tag,
            "target_language_suggestion": suggestions_by_event.get(index),
        }
        if is_pause:
            output_event["pause_context"] = event.get("label") or "pause"
        output_events.append(output_event)

    total_duration_ms = int(
        (conversation.get("meta") or {}).get("duration_ms")
        or max((event["end_ms"] for event in output_events), default=0)
    )
    speaker_ids = list((conversation.get("diarization") or {}).get("speakers") or [])
    for speaker in speaker_duration:
        if speaker not in speaker_ids:
            speaker_ids.append(speaker)

    overall = translation.get("overall_summary") or {}
    tips = [
        tip
        for tip in (overall.get("learning_feedback") or [])
        if isinstance(tip, str) and tip
    ]
    takeaway = overall.get("key_takeaway")
    if isinstance(takeaway, str) and takeaway:
        tips.append(takeaway)

    hesitation_count = int(summary.get("hesitation_count", 0))
    average_hesitation_ms = (
        round(sum(hesitation_durations) / len(hesitation_durations))
        if hesitation_durations
        else 0
    )

    return {
        "total_duration_ms": total_duration_ms,
        "preserved_transcript": conversation.get("preserved_transcript", ""),
        "translation_status": {
            "mode": translation_mode,
            "model": translation.get("model"),
            "fallback_reason": translation.get("fallback_reason"),
            "validation_passed": validation["passed"],
        },
        "speaker_stats": [
            {
                "speaker_id": speaker,
                "speech_duration_ms": speaker_duration[speaker],
                "occupancy_ratio": (
                    speaker_duration[speaker] / total_duration_ms if total_duration_ms else 0
                ),
            }
            for speaker in speaker_ids
        ],
        "summary": {
            "speech_count": int(summary.get("speech_count", 0)),
            "filler_count": int(summary.get("inline_filler_hit_count", 0)),
            "hesitation_count": hesitation_count,
            "short_pause_count": int(summary.get("short_pause_count", 0)),
            "pause_count": int(summary.get("hesitation_count", 0))
            + int(summary.get("short_pause_count", 0)),
            "total_silence_ms": int(summary.get("total_silence_ms", 0)),
            "total_events": len(output_events),
        },
        "learning_feedback": {
            "top_fillers": [
                {
                    "source_habit": filler,
                    "count": count,
                    "english_equivalent": FILLER_ENGLISH.get(filler, "Um"),
                }
                for filler, count in filler_counts.most_common(3)
            ],
            "average_hesitation_ms": average_hesitation_ms,
            "hesitation_count": hesitation_count,
            "english_conversation_tips": tips[:5],
        },
        "events": output_events,
        "cards": conversation.get("cards") or [],
        "card_status": conversation.get("card_status")
        or {"status": "skipped", "reason": "카드 단계가 실행되지 않음", "excluded": []},
        "card_input": _card_input(conversation),
    }


def _load_card_selector():
    if str(BASE_DIR) not in sys.path:
        sys.path.insert(0, str(BASE_DIR))
    import card_selector

    return card_selector


def _card_input(conversation):
    return _load_card_selector().card_input(conversation)


@app.post("/api/v1/analyze")
async def analyze(
    file: UploadFile = File(...),
    hesitation_threshold_ms: int = Form(default=500, ge=50, le=5000),
    target_lang: str = Form(default="en"),
    self_speaker: str | None = Form(default=None),
    _: None = Depends(require_analysis_access),
):
    if target_lang.strip().lower() != "en":
        raise HTTPException(
            status_code=422,
            detail="This beta endpoint currently supports target_lang='en' only",
        )

    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in ALLOWED_EXTENSIONS:
        raise HTTPException(status_code=415, detail="Unsupported audio format")

    try:
        with tempfile.TemporaryDirectory(prefix="speech-analysis-") as work_dir:
            audio_path = Path(work_dir) / f"upload{suffix}"
            size = 0
            with audio_path.open("wb") as target:
                while chunk := await file.read(1024 * 1024):
                    size += len(chunk)
                    if size > MAX_UPLOAD_BYTES:
                        raise HTTPException(
                            status_code=413,
                            detail="Audio file exceeds the 50 MB beta limit",
                        )
                    target.write(chunk)
            if size == 0:
                raise HTTPException(status_code=400, detail="Audio file is empty")

            if str(BASE_DIR) not in sys.path:
                sys.path.insert(0, str(BASE_DIR))
            from main import run

            conversation = await asyncio.to_thread(
                run,
                audio_path=str(audio_path),
                use_demo_if_missing=False,
                output_dir=work_dir,
                save_output=False,
                hesitation_threshold_ms=hesitation_threshold_ms,
                self_speaker=(self_speaker or "").strip() or None,
                confirm_speaker=True,
            )
            if conversation is None:
                raise HTTPException(
                    status_code=503,
                    detail="Speech pipeline dependencies are unavailable or the audio could not be analyzed",
                )
            if not conversation.get("events"):
                raise HTTPException(status_code=422, detail="No speech or pause events were detected")
            return _mobile_response(conversation)
    except HTTPException:
        raise
    except Exception as error:
        logging.exception("Speech analysis pipeline failed")
        raise HTTPException(status_code=500, detail=f"Speech analysis failed: {error}") from error
    finally:
        await file.close()


ATTEMPT_MAX_BYTES = 5 * 1024 * 1024
ATTEMPT_MAX_MS = 30_000


@app.post("/api/v1/transcribe-attempt")
async def transcribe_attempt(
    file: UploadFile = File(...),
    _: None = Depends(require_transcribe_access),
):
    """'지금 말해보기'의 짧은 영어 발화를 전사합니다. 맞고 틀림은 판정하지 않습니다.

    200 {status: "ok" | "empty", text, duration_ms, stt_source}
    5xx 전사 실패 (무음과 구분됩니다)
    """
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in ALLOWED_EXTENSIONS:
        raise HTTPException(status_code=415, detail="Unsupported audio format")

    try:
        with tempfile.TemporaryDirectory(prefix="speech-attempt-") as work_dir:
            audio_path = Path(work_dir) / f"attempt{suffix}"
            size = 0
            with audio_path.open("wb") as target:
                while chunk := await file.read(1024 * 1024):
                    size += len(chunk)
                    if size > ATTEMPT_MAX_BYTES:
                        raise HTTPException(status_code=413, detail="Attempt audio exceeds 5 MB")
                    target.write(chunk)
            if size == 0:
                raise HTTPException(status_code=400, detail="Audio file is empty")

            if str(BASE_DIR) not in sys.path:
                sys.path.insert(0, str(BASE_DIR))
            import audio_processor
            import stt_engine

            duration_ms = await asyncio.to_thread(
                audio_processor.get_audio_duration_ms, str(audio_path), output_dir=work_dir
            )
            if duration_ms and duration_ms > ATTEMPT_MAX_MS:
                raise HTTPException(status_code=413, detail="Attempt audio exceeds 30 seconds")

            try:
                result = await asyncio.to_thread(
                    stt_engine.transcribe_attempt, str(audio_path), language="en", output_dir=work_dir
                )
            except stt_engine.AttemptTranscriptionError as error:
                logging.warning("Attempt transcription failed: %s", error)
                raise HTTPException(status_code=502, detail=f"Transcription failed: {error}") from error
            return {**result, "duration_ms": int(duration_ms or 0)}
    except HTTPException:
        raise
    except Exception as error:
        logging.exception("Attempt transcription crashed")
        raise HTTPException(status_code=500, detail=f"Transcription failed: {error}") from error
    finally:
        await file.close()


MAX_CARD_INPUT_FLOWS = 400


@app.post("/api/v1/select-cards")
async def select_cards(
    card_input: dict = Body(...),
    self_speaker: str = Body(..., min_length=1, max_length=64),
    _: None = Depends(require_cards_access),
):
    """본인 화자를 지정한 뒤, 녹음을 다시 분석하지 않고 카드만 다시 고릅니다.

    입력: 분석 응답의 card_input 그대로 + 진행자가 고른 self_speaker
    200 {cards, card_status}  (카드 단계 실패는 card_status.status == "error")
    422 입력 형식이 맞지 않거나 self_speaker 가 녹음에 없는 화자
    """
    flows = card_input.get("utterance_flows")
    events = card_input.get("events")
    if not isinstance(flows, list) or not isinstance(events, list):
        raise HTTPException(status_code=422, detail="card_input must contain utterance_flows and events")
    if not flows or len(flows) > MAX_CARD_INPUT_FLOWS:
        raise HTTPException(status_code=422, detail="card_input has no utterances or too many")
    if not all(isinstance(item, dict) for item in flows + events):
        raise HTTPException(status_code=422, detail="card_input items must be objects")

    card_selector = _load_card_selector()
    conversation = {
        "utterance_flows": flows,
        "events": events,
        "diarization": card_input.get("diarization") if isinstance(card_input.get("diarization"), dict) else {},
    }
    speaker = self_speaker.strip()
    if speaker not in card_selector.known_speakers(conversation):
        raise HTTPException(status_code=422, detail="self_speaker is not a speaker in this recording")

    try:
        return await asyncio.to_thread(card_selector.select_cards, conversation, self_speaker=speaker)
    except Exception as error:
        logging.exception("Card re-selection failed")
        raise HTTPException(status_code=500, detail=f"Card selection failed: {error}") from error

"""
diarizer.py
베타 테스트용 화자 분리 모듈입니다.

우선순위:
1) OPENAI_API_KEY가 설정되어 있고 실제 오디오 파일이 있으면
   OpenAI `gpt-4o-transcribe-diarize`로 실제 화자 분리(SPEAKER_A, SPEAKER_B, ...)를 수행합니다.
2) API 키가 없거나 API 호출이 실패하면 로컬 MFCC 음색 군집화(경량 화자 분리)를 시도합니다.
3) 발화 구간이 부족하거나 화자 구분이 불확실하면 파이프라인이 막히지 않도록
   'SPEAKER_UNKNOWN' 미식별 fallback 결과를 반환합니다.
"""

import os
import re

import numpy as np
import requests

import habit_translator

DEFAULT_UNKNOWN_SPEAKER = "SPEAKER_UNKNOWN"
MIN_SEGMENT_DURATION_MS = 400
MIN_SILHOUETTE_FOR_SPLIT = 0.22
OPENAI_TRANSCRIBE_URL = "https://api.openai.com/v1/audio/transcriptions"


def _normalize_speaker_label(raw_speaker):
    raw = str(raw_speaker or "").strip().upper()
    raw = re.sub(r"^SPEAKER[_\s-]*", "", raw)
    if re.fullmatch(r"[A-Z]", raw):
        return f"SPEAKER_{raw}"
    if raw.isdigit():
        idx = int(raw)
        if 0 <= idx < 26:
            return f"SPEAKER_{chr(ord('A') + idx)}"
    return DEFAULT_UNKNOWN_SPEAKER


def _fallback_result(stt_segments, reason, status="fallback_unidentified"):
    segments = []
    for seg in stt_segments or []:
        segments.append(
            {
                "start_ms": int(seg.get("start_ms", 0)),
                "end_ms": int(seg.get("end_ms", 0)),
                "speaker": seg.get("speaker") or DEFAULT_UNKNOWN_SPEAKER,
                "confidence": 0.0,
            }
        )

    unique_speakers = (
        sorted({s["speaker"] for s in segments}) if segments else [DEFAULT_UNKNOWN_SPEAKER]
    )
    return {
        "status": status,
        "method": "fallback",
        "fallback_used": True,
        "speaker_count": len(unique_speakers),
        "speakers": unique_speakers,
        "reason": reason,
        "segments": segments,
        "diarized_stt_segments": [],
    }


def _merge_consecutive_same_speaker(diarized_stt_segments, max_gap_ms=1500):
    """
    같은 화자가 짧은 간격(기본 1.5초 이내)으로 이어 말한 조각을 하나의 자연스러운 턴으로 묶습니다.
    단, 서로 다른 화자의 발화는 절대 합치지 않습니다.
    """
    merged = []
    for seg in diarized_stt_segments:
        text = str(seg.get("text", "")).strip()
        if not text:
            continue
        start_ms = int(seg.get("start_ms", 0))
        end_ms = int(seg.get("end_ms", start_ms))
        speaker = seg.get("speaker") or DEFAULT_UNKNOWN_SPEAKER

        if (
            merged
            and merged[-1]["speaker"] == speaker
            and start_ms - merged[-1]["end_ms"] <= max_gap_ms
            and len(merged[-1]["text"]) + len(text) <= 140
        ):
            merged[-1]["text"] = f"{merged[-1]['text']} {text}".strip()
            merged[-1]["end_ms"] = max(merged[-1]["end_ms"], end_ms)
        else:
            merged.append(
                {
                    "start_ms": start_ms,
                    "end_ms": end_ms,
                    "text": text,
                    "speaker": speaker,
                }
            )
    return merged


def _try_openai_diarize(file_path, output_dir=None, max_seconds=None, language="ko"):
    """
    OpenAI gpt-4o-transcribe-diarize API로 화자 분리 + 화자별 전사 구간을 가져옵니다.
    language='ko'를 명시해 한국어 대화가 영어로 오인식/번역되지 않도록 고정합니다.
    실패 시 None을 반환해 로컬 fallback으로 자연스럽게 넘어갑니다.
    """
    api_key, _ = habit_translator.load_api_config()
    if not api_key:
        return None

    try:
        import audio_processor

        target_path = audio_processor.convert_to_wav(
            file_path, output_dir=output_dir, max_seconds=max_seconds
        )
        if target_path is None or not os.path.exists(target_path):
            return None

        print(f"[정보] OpenAI 화자 분리(gpt-4o-transcribe-diarize, language={language}) 요청 중...")
        form_data = {
            "model": "gpt-4o-transcribe-diarize",
            "response_format": "diarized_json",
            "chunking_strategy": "auto",
        }
        if language:
            form_data["language"] = language

        with open(target_path, "rb") as audio_file:
            resp = requests.post(
                OPENAI_TRANSCRIBE_URL,
                headers={"Authorization": f"Bearer {api_key}"},
                data=form_data,
                files={"file": ("audio.wav", audio_file, "audio/wav")},
                timeout=60,
            )

        if not resp.ok:
            print(f"[안내] OpenAI 화자 분리 응답 오류(HTTP {resp.status_code}), 로컬 방식으로 전환합니다.")
            return None

        body = resp.json()
        raw_segments = body.get("segments") or []
        if not raw_segments:
            return None

        raw_stt = []
        for seg in raw_segments:
            text = str(seg.get("text", "")).strip()
            if not text:
                continue
            start_ms = int(float(seg.get("start", 0.0)) * 1000)
            end_ms = int(float(seg.get("end", 0.0)) * 1000)
            if end_ms < start_ms:
                end_ms = start_ms
            speaker = _normalize_speaker_label(seg.get("speaker"))
            raw_stt.append(
                {
                    "start_ms": start_ms,
                    "end_ms": end_ms,
                    "text": text,
                    "speaker": speaker,
                }
            )

        diarized_stt_segments = _merge_consecutive_same_speaker(raw_stt)
        if not diarized_stt_segments:
            return None

        diarized_segments = [
            {
                "start_ms": s["start_ms"],
                "end_ms": s["end_ms"],
                "speaker": s["speaker"],
                "confidence": 0.95,
            }
            for s in diarized_stt_segments
        ]

        speakers = sorted({s["speaker"] for s in diarized_segments})
        print(
            f"[정보] OpenAI 화자 분리 완료: {speakers} "
            f"(원본 {len(raw_stt)}개 -> 턴 정리 {len(diarized_segments)}개)"
        )
        return {
            "status": "ok",
            "method": "openai_diarize",
            "fallback_used": False,
            "speaker_count": len(speakers),
            "speakers": speakers,
            "reason": f"OpenAI 화자 분리 성공 ({len(speakers)}명 감지: {', '.join(speakers)})",
            "segments": diarized_segments,
            "diarized_stt_segments": diarized_stt_segments,
        }
    except Exception as e:
        print("[안내] OpenAI 화자 분리 중 예외 발생, 로컬 방식으로 전환합니다:", e)
        return None


def _extract_mfcc_vector(y_slice, sr):
    import librosa

    if len(y_slice) < int(sr * 0.25):
        return None
    mfcc = librosa.feature.mfcc(y=y_slice, sr=sr, n_mfcc=13)
    mean_vec = np.mean(mfcc, axis=1)
    std_vec = np.std(mfcc, axis=1)
    return np.concatenate([mean_vec, std_vec])


def diarize_audio(
    file_path=None,
    stt_segments=None,
    output_dir=None,
    max_seconds=None,
    use_openai=True,
    language="ko",
):
    """
    음성 파일과 STT 구간을 바탕으로 화자를 분리합니다.
    분리가 어렵거나 실패해도 예외를 던지지 않고 SPEAKER_UNKNOWN fallback을 반환합니다.
    """
    stt_segments = stt_segments or []

    if file_path and os.path.exists(file_path) and use_openai:
        ai_result = _try_openai_diarize(
            file_path, output_dir=output_dir, max_seconds=max_seconds, language=language
        )
        if ai_result is not None:
            return ai_result

    if not stt_segments:
        return _fallback_result(
            [],
            reason="전사된 발화 구간이 없어 화자 분리를 건너뛰고 미식별 fallback을 적용했습니다.",
        )

    if not file_path or not os.path.exists(file_path):
        return _fallback_result(
            stt_segments,
            reason="실제 오디오 파일이 없어(데모 모드 등) 미식별 화자(SPEAKER_UNKNOWN) fallback을 적용했습니다.",
        )

    if len(stt_segments) < 3:
        return _fallback_result(
            stt_segments,
            reason="발화 구간이 적어(3개 미만) 화자 분리를 확정할 수 없어 SPEAKER_UNKNOWN fallback을 적용했습니다.",
        )

    try:
        import librosa
        from sklearn.cluster import AgglomerativeClustering
        from sklearn.metrics import silhouette_score
        from sklearn.preprocessing import StandardScaler

        import audio_processor

        wav_path = audio_processor.convert_to_wav(
            file_path, output_dir=output_dir, max_seconds=max_seconds
        )
        if wav_path is None:
            return _fallback_result(
                stt_segments,
                reason="화자 분리용 wav 준비에 실패해 SPEAKER_UNKNOWN fallback을 적용했습니다.",
            )

        y, sr = librosa.load(wav_path, sr=16000)
        if max_seconds is not None and len(y) > int(sr * max_seconds):
            y = y[: int(sr * max_seconds)]

        valid_indices = []
        feature_rows = []
        for idx, seg in enumerate(stt_segments):
            start_ms = int(seg.get("start_ms", 0))
            end_ms = int(seg.get("end_ms", start_ms))
            if end_ms - start_ms < MIN_SEGMENT_DURATION_MS:
                continue
            start_sample = max(0, int((start_ms / 1000.0) * sr))
            end_sample = min(len(y), int((end_ms / 1000.0) * sr))
            vec = _extract_mfcc_vector(y[start_sample:end_sample], sr)
            if vec is not None:
                valid_indices.append(idx)
                feature_rows.append(vec)

        if len(feature_rows) < 3:
            return _fallback_result(
                stt_segments,
                reason="유효 길이(400ms 이상) 발화 구간이 부족해 SPEAKER_UNKNOWN fallback을 적용했습니다.",
            )

        X = StandardScaler().fit_transform(np.vstack(feature_rows))
        clustering = AgglomerativeClustering(n_clusters=2)
        labels = clustering.fit_predict(X)

        if len(set(labels)) < 2:
            return _fallback_result(
                stt_segments,
                reason="단일 화자 음색으로 판단되어 SPEAKER_UNKNOWN fallback을 적용했습니다.",
                status="single_speaker_fallback",
            )

        score = float(silhouette_score(X, labels))
        if score < MIN_SILHOUETTE_FOR_SPLIT:
            return _fallback_result(
                stt_segments,
                reason=(
                    f"화자 음색 분리도({score:.2f})가 기준({MIN_SILHOUETTE_FOR_SPLIT:.2f}) 미만이라 "
                    "단일/미식별 화자(SPEAKER_UNKNOWN) fallback을 적용했습니다."
                ),
                status="fallback_unidentified",
            )

        label_map = {}
        next_code = ord("A")
        assigned = {}
        for idx, raw_label in zip(valid_indices, labels):
            raw_int = int(raw_label)
            if raw_int not in label_map:
                label_map[raw_int] = f"SPEAKER_{chr(next_code)}"
                next_code += 1
            assigned[idx] = label_map[raw_int]

        diarized_segments = []
        last_known = DEFAULT_UNKNOWN_SPEAKER
        for idx, seg in enumerate(stt_segments):
            speaker = assigned.get(idx, last_known)
            if idx in assigned:
                last_known = speaker
            diarized_segments.append(
                {
                    "start_ms": int(seg.get("start_ms", 0)),
                    "end_ms": int(seg.get("end_ms", 0)),
                    "speaker": speaker,
                    "confidence": round(score, 3),
                }
            )

        speakers = sorted({s["speaker"] for s in diarized_segments})
        print(f"[정보] 로컬 MFCC 화자 분리 완료: {speakers} (분리도={score:.2f})")
        return {
            "status": "ok",
            "method": "mfcc_cluster",
            "fallback_used": False,
            "speaker_count": len(speakers),
            "speakers": speakers,
            "reason": f"MFCC 기반 경량 화자 분리 성공 (silhouette={score:.2f})",
            "segments": diarized_segments,
            "diarized_stt_segments": [],
        }

    except Exception as e:
        print("[안내] 화자 분리 중 예외 발생, fallback으로 계속 진행합니다:", e)
        return _fallback_result(
            stt_segments,
            reason=f"화자 분리 오류({type(e).__name__})로 인해 SPEAKER_UNKNOWN fallback을 적용했습니다.",
        )


def _best_overlap_speaker(start_ms, end_ms, diarized_segments, max_nearest_gap_ms=500):
    best_speaker = None
    best_overlap = 0
    for dseg in diarized_segments:
        d_start = int(dseg.get("start_ms", 0))
        d_end = int(dseg.get("end_ms", d_start))
        overlap = max(0, min(end_ms, d_end) - max(start_ms, d_start))
        if overlap > best_overlap:
            best_overlap = overlap
            best_speaker = dseg.get("speaker")
    if best_overlap > 0 and best_speaker:
        return best_speaker

    # 겹침이 없더라도 아주 인접한(기본 500ms 이내) 구간이면 해당 화자로 정렬, 그 외는 미식별 fallback
    if diarized_segments:
        nearest = None
        nearest_gap = None
        for dseg in diarized_segments:
            d_start = int(dseg.get("start_ms", 0))
            d_end = int(dseg.get("end_ms", d_start))
            gap = min(abs(start_ms - d_end), abs(d_start - end_ms))
            if nearest_gap is None or gap < nearest_gap:
                nearest_gap = gap
                nearest = dseg
        if nearest is not None and nearest_gap is not None and nearest_gap <= max_nearest_gap_ms:
            return nearest.get("speaker") or DEFAULT_UNKNOWN_SPEAKER

    return DEFAULT_UNKNOWN_SPEAKER


def attach_speakers(stt_segments, diarization_result):
    """
    화자 분리 결과를 STT 세그먼트에 결합합니다.
    - stt_segments(비정형 발화 원문 보존 전사)가 있으면 원문을 절대 덮어쓰지 않고
      타임스탬프 겹침(overlap) 기준으로 각 구간에 speaker를 부여합니다.
    - 겹치는 화자 구간이 없거나 미식별이면 SPEAKER_UNKNOWN fallback을 유지합니다.
    - stt_segments가 비어 있고 diarized_stt_segments만 있는 경우에만 이를 fallback으로 사용합니다.
    """
    diarization_result = diarization_result or {}
    diarized_segments = diarization_result.get("segments") or []
    diarized_stt = diarization_result.get("diarized_stt_segments") or []

    if not stt_segments and diarized_stt:
        import stt_engine

        return [stt_engine.annotate_stt_segment(seg) for seg in diarized_stt]

    use_index_map = (
        diarization_result.get("method") in ("mfcc_cluster", "fallback")
        and len(diarized_segments) == len(stt_segments or [])
    )

    attached = []
    for idx, seg in enumerate(stt_segments or []):
        speaker = seg.get("speaker")
        if not speaker:
            if use_index_map:
                speaker = diarized_segments[idx].get("speaker") or DEFAULT_UNKNOWN_SPEAKER
            elif diarized_segments:
                speaker = _best_overlap_speaker(
                    int(seg.get("start_ms", 0)),
                    int(seg.get("end_ms", 0)),
                    diarized_segments,
                )
            else:
                speaker = DEFAULT_UNKNOWN_SPEAKER

        enriched = dict(seg)
        enriched["speaker"] = speaker or DEFAULT_UNKNOWN_SPEAKER
        attached.append(enriched)

    return attached

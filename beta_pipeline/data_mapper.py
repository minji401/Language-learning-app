"""
data_mapper.py
침묵 측정 결과, STT 전사 결과(추임새·비정형 발화 보존), 화자 분리 결과를
시간순으로 합쳐 하나의 대화 데이터 구조(dict)로 만드는 모듈입니다.
"""

import stt_engine

DEFAULT_SPEAKER = "SPEAKER_UNKNOWN"


def make_speech_events(stt_segments):
    """
    STT 구간 리스트를 공통 이벤트 형식으로 바꿉니다.
    type: "speech" (일반 발화) 또는 "filler" (추임새 위주 구간)
    """
    events = []

    for seg in stt_segments:
        enriched = stt_engine.annotate_stt_segment(seg)
        event_type = "filler" if enriched.get("is_filler", False) else "speech"
        start_ms = int(enriched.get("start_ms", 0))
        end_ms = int(enriched.get("end_ms", start_ms))

        event = {
            "type": event_type,
            "start_ms": start_ms,
            "end_ms": end_ms,
            "duration_ms": max(0, end_ms - start_ms),
            "text": enriched.get("text", ""),
            "label": event_type,
            "speaker": enriched.get("speaker") or DEFAULT_SPEAKER,
            "fillers_found": enriched.get("fillers_found", []),
            "disfluencies": enriched.get("disfluencies", []),
        }
        events.append(event)

    return events


def make_silence_events(silence_list):
    """
    침묵 구간 리스트를 공통 이벤트 형식으로 바꿉니다.
    type: "silence"
    label: "hesitation"(머뭇거림) 또는 "short_pause"(짧은 쉼)
    """
    events = []

    for sil in silence_list:
        start_ms = int(sil.get("start_ms", 0))
        end_ms = int(sil.get("end_ms", start_ms))
        duration_ms = int(sil.get("duration_ms", max(0, end_ms - start_ms)))
        event = {
            "type": "silence",
            "start_ms": start_ms,
            "end_ms": end_ms,
            "duration_ms": duration_ms,
            "text": "",
            "label": sil.get("label", "short_pause"),
            "speaker": None,
        }
        events.append(event)

    return events


def merge_and_sort_events(silence_list, stt_segments):
    """
    침묵 이벤트와 발화/추임새 이벤트를 하나로 합친 뒤,
    start_ms 기준으로 시간순 정렬합니다.
    """
    speech_events = make_speech_events(stt_segments)
    silence_events = make_silence_events(silence_list)

    all_events = speech_events + silence_events
    all_events.sort(key=lambda item: (item["start_ms"], 0 if item["type"] != "silence" else 1))

    print("[정보] 합쳐진 전체 이벤트 개수:", len(all_events))
    return all_events


def build_utterance_flows(events):
    """
    시간순 이벤트에서 '추임새 + 머뭇거림 + 발화'가 자연스럽게 이어진
    학습/번역 단위(utterance_flows)를 구성합니다.

    - 단독 추임새("어...", "음... 그니까")와 직후 침묵(hesitation)이 같은 화자의
      본 발화 바로 앞에 나오면 한 흐름으로 묶어 원어민 표현 변환 맥락을 살립니다.
    - 어떤 추임새나 침묵도 버리지 않고 preserved_text에 그대로 남깁니다.
    """
    flows = []
    pending_parts = []
    pending_raw = []
    pending_fillers = []
    pending_hesitations = []
    pending_disfluencies = []
    pending_start = None
    pending_end = None
    pending_speaker = None

    def flush_pending():
        nonlocal pending_parts, pending_raw, pending_fillers, pending_hesitations
        nonlocal pending_disfluencies, pending_start, pending_end, pending_speaker
        if not pending_parts:
            return
        flow_id = f"utt_{len(flows) + 1:02d}"
        flows.append(
            {
                "utterance_id": flow_id,
                "speaker": pending_speaker or DEFAULT_SPEAKER,
                "start_ms": pending_start or 0,
                "end_ms": pending_end or (pending_start or 0),
                "preserved_text": " ".join(pending_parts).strip(),
                "raw_text": " ".join(pending_raw).strip(),
                "fillers": list(dict.fromkeys(pending_fillers)),
                "hesitations_ms": list(pending_hesitations),
                "disfluencies": list(dict.fromkeys(pending_disfluencies)),
            }
        )
        pending_parts = []
        pending_raw = []
        pending_fillers = []
        pending_hesitations = []
        pending_disfluencies = []
        pending_start = None
        pending_end = None
        pending_speaker = None

    for event in events:
        etype = event["type"]

        if etype == "silence":
            duration_ms = event["duration_ms"]
            if event["label"] == "hesitation":
                marker = f"[머뭇거림 {duration_ms}ms]"
                if pending_parts:
                    pending_parts.append(marker)
                    pending_hesitations.append(duration_ms)
                    pending_disfluencies.append("hesitation")
                    pending_end = max(pending_end or 0, event["end_ms"])
                elif flows:
                    # 직전 발화 내부 또는 직후에 발생한 머뭇거림을 기록
                    prev = flows[-1]
                    if event["start_ms"] <= prev["end_ms"] + 600:
                        prev["preserved_text"] = f"{prev['preserved_text']} {marker}".strip()
                        prev["hesitations_ms"].append(duration_ms)
                        if "hesitation" not in prev["disfluencies"]:
                            prev["disfluencies"].append("hesitation")
                        prev["end_ms"] = max(prev["end_ms"], event["end_ms"])
                    else:
                        pending_parts.append(marker)
                        pending_hesitations.append(duration_ms)
                        pending_disfluencies.append("hesitation")
                        pending_start = event["start_ms"]
                        pending_end = event["end_ms"]
                else:
                    pending_parts.append(marker)
                    pending_hesitations.append(duration_ms)
                    pending_disfluencies.append("hesitation")
                    pending_start = event["start_ms"]
                    pending_end = event["end_ms"]
            continue

        speaker = event.get("speaker") or DEFAULT_SPEAKER
        text = event.get("text", "").strip()
        if not text:
            continue

        # 화자가 바뀌면 이전 대기 버퍼를 먼저 마감
        if pending_parts and pending_speaker and pending_speaker != speaker:
            flush_pending()

        if pending_start is None:
            pending_start = event["start_ms"]
        pending_end = max(pending_end or 0, event["end_ms"])
        pending_speaker = speaker
        pending_parts.append(text)
        pending_raw.append(text)
        pending_fillers.extend(event.get("fillers_found", []))
        pending_disfluencies.extend(event.get("disfluencies", []))

        # 일반 발화(speech)가 도착하면 현재까지의 [추임새 + 머뭇거림 + 발화]를 한 흐름으로 확정
        if etype == "speech":
            flush_pending()

    # 끝에 추임새만 남은 경우에도 삭제하지 않고 보존
    if pending_raw:
        flush_pending()

    return flows


def build_preserved_transcript(events):
    """
    침묵(머뭇거림)과 추임새·비정형 발화가 시간순으로 모두 살아 있는 원문 문자열을 생성합니다.
    """
    parts = []
    last_speaker = None

    for event in events:
        if event["type"] == "silence":
            if event["label"] == "hesitation":
                parts.append(f"[머뭇거림 {event['duration_ms']}ms]")
            elif event["duration_ms"] >= 250:
                parts.append(f"[짧은쉼 {event['duration_ms']}ms]")
            continue

        text = event.get("text", "").strip()
        if not text:
            continue

        speaker = event.get("speaker") or DEFAULT_SPEAKER
        if speaker != last_speaker:
            parts.append(f"\n[{speaker}] {text}" if parts else f"[{speaker}] {text}")
            last_speaker = speaker
        else:
            parts.append(text)

    return " ".join(parts).replace(" \n", "\n").strip()


def summarize_data(events):
    """
    최종 이벤트 리스트를 요약하는 통계 dict를 만듭니다.
    """
    speech_count = 0
    filler_count = 0
    inline_filler_hit_count = 0
    disfluency_event_count = 0
    hesitation_count = 0
    short_pause_count = 0
    total_silence_ms = 0
    speakers = []

    for e in events:
        if e["type"] == "speech":
            speech_count += 1
        elif e["type"] == "filler":
            filler_count += 1
        elif e["type"] == "silence":
            total_silence_ms += e["duration_ms"]
            if e["label"] == "hesitation":
                hesitation_count += 1
            else:
                short_pause_count += 1

        if e["type"] in ("speech", "filler"):
            inline_filler_hit_count += len(e.get("fillers_found", []))
            if e.get("disfluencies"):
                disfluency_event_count += 1
            spk = e.get("speaker")
            if spk and spk not in speakers:
                speakers.append(spk)

    return {
        "speech_count": speech_count,
        "filler_count": filler_count,
        "inline_filler_hit_count": inline_filler_hit_count,
        "disfluency_event_count": disfluency_event_count,
        "hesitation_count": hesitation_count,
        "short_pause_count": short_pause_count,
        "total_silence_ms": total_silence_ms,
        "total_events": len(events),
        "speakers_detected": speakers,
    }


def build_conversation_data(silence_list, stt_segments, diarization_result=None):
    """
    main.py에서 호출하는 최종 조립 함수입니다.
    이벤트 리스트, 요약 통계, 보존 원문, 발화 흐름을 함께 담은 dict를 반환합니다.
    """
    events = merge_and_sort_events(silence_list, stt_segments)
    summary = summarize_data(events)
    preserved_transcript = build_preserved_transcript(events)
    utterance_flows = build_utterance_flows(events)

    result = {
        "summary": summary,
        "preserved_transcript": preserved_transcript,
        "utterance_flows": utterance_flows,
        "events": events,
    }
    if diarization_result is not None:
        result["diarization"] = diarization_result
    return result

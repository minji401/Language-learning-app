"""
card_selector.py
1단계 내부 시제품용 '추천 카드 고르기' 단계입니다.

habit_translator가 모든 발화를 번역한 뒤, 이 모듈이 말버릇의 기능
(time_buying / reformulating / softening)이 분명한 순간만 골라 카드 0~3장을 만듭니다.

- 모델: 기능과 확신도를 판별합니다. 그 맥락에서 정말 그 역할이었는지는 모델이 판단합니다.
- 코드: 모델이 high를 줘도 입력에 근거가 있는지 다시 확인합니다.
  time_buying은 '직전 발화'와 '대상 발화에 연결된 쉼'이 입력에 있어야 합니다.
  쉼이 발화 시작부에 있는지 중간에 있는지는 보지 않습니다.
- 카드가 0장인 것은 정상 결과입니다. 카드 단계가 실패해도 분석 응답은 유지되고,
  card_status.status 로 '0장(ok)'·'생성 안 함(skipped)'·'실패(error)'를 구분합니다.
"""

import json
import os
import re
from collections import Counter

import requests

import habit_translator

FUNCTIONS = ("time_buying", "reformulating", "softening")
JUDGED_FUNCTIONS = FUNCTIONS + ("none",)
CONFIDENCES = ("high", "medium", "low")
MAX_CARDS = 3
MAX_EVIDENCE = 2
SAMPLE_MAX_MS = 6000
UNKNOWN_SPEAKER = "SPEAKER_UNKNOWN"
PAUSE_LABELS = ("hesitation", "short_pause")
DEFAULT_CARD_MODEL = "gpt-4o-mini"

CARD_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "judgments": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "utterance_id": {"type": "string"},
                    "habit_text": {"type": "string"},
                    "function": {"type": "string", "enum": list(JUDGED_FUNCTIONS)},
                    "confidence": {"type": "string", "enum": list(CONFIDENCES)},
                    "why": {"type": "string"},
                },
                "required": ["utterance_id", "habit_text", "function", "confidence", "why"],
            },
        },
        "cards": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "function": {"type": "string", "enum": list(FUNCTIONS)},
                    "confidence": {"type": "string", "enum": list(CONFIDENCES)},
                    "evidence_utterance_ids": {"type": "array", "items": {"type": "string"}},
                    "habit_text": {"type": "string"},
                    "reason_ko": {"type": "string"},
                    "native_expression": {"type": "string"},
                    "habit_phrase_en": {"type": "string"},
                    "clean_expression": {"type": "string"},
                },
                "required": [
                    "function",
                    "confidence",
                    "evidence_utterance_ids",
                    "habit_text",
                    "reason_ko",
                    "native_expression",
                    "habit_phrase_en",
                    "clean_expression",
                ],
            },
        },
    },
    "required": ["judgments", "cards"],
}

SYSTEM_PROMPT = """당신은 한국어 화자의 말버릇이 대화에서 어떤 역할을 하는지 읽고, 같은 역할을 하는 원어민 구어체 영어 표현을 추천하는 스피킹 코치입니다.

[할 일]
utterance_flows에서 self_speaker의 말버릇(추임새, [머뭇거림 Nms], [짧은쉼 Nms], 반복, 말 끊김)이 나온 순간을 찾고, 각 순간의 기능을 아래 네 가지 중 하나로 판별하세요.
- time_buying: 직전 대화와 함께 보고, 추임새·쉼이 다음 말을 준비하는 역할을 했다는 근거가 있다.
- reformulating: 말버릇 뒤에 직전 발화의 내용을 다른 말로 다시 말한다.
- softening: 부탁, 거절, 반대, 불만처럼 부담 있는 내용을 누그러뜨려 말한다.
- none: 위 세 가지 근거가 약하거나 전사가 불확실하다.
같은 단어(예: "그니까")라도 직전 대화와 앞뒤 흐름을 함께 보고 판별하세요. 단어 목록만 보고 판별하지 마세요. 직전 대화가 없어 역할을 확정할 수 없으면 confidence를 medium 이하로 두세요.
직전 내용에서 결론을 이어주는 "그니까"는 time_buying도 reformulating도 아닐 수 있습니다.

[카드 고르기]
- 기능이 time_buying, reformulating, softening 중 하나이고, confidence가 high이며, 화자가 self_speaker인 순간만 카드로 만드세요. self_speaker가 null이면 모든 발화를 본인 발화로 봅니다.
- 카드는 최대 3장입니다. 같은 기능은 가장 선명한 하나만 고르세요.
- 조건을 만족하는 순간이 없으면 cards를 빈 배열로 반환하세요. 장수를 채우려고 기준을 낮추지 마세요.
- 카드가 되지 않은 순간도 judgments에 모두 남기세요.

[카드 작성]
- evidence_utterance_ids: 말버릇과 그 판별 근거가 들어 있는 발화 id. 최대 2개, 이웃한 발화만. 말버릇이 있는 본인 발화를 마지막에 두세요.
- habit_text: 카드의 대상이 된 말버릇 원문(예: "그니까", "음...").
- reason_ko: 이 순간에 말버릇이 무슨 역할을 했는지 한국어 한 문장. 30자 이내, "~하는 순간이에요" 체.
- native_expression: 같은 역할을 하는 영어 표현을 살려 원문 의미를 원어민 구어체로 말한 한 문장. 입으로 말할 수 있는 길이(25단어 이내).
- habit_phrase_en: native_expression 안에서 말버릇의 역할을 맡은 구절(예: "What I mean is").
- clean_expression: 같은 의미를 말버릇 없이 매끄럽게 말한 한 문장.

[절대 규칙 - 환각 방지]
1. 입력에 실제로 있는 발화만 사용하세요. 원문에 없는 대사, 대답, 숫자, 시간, 고유명사를 지어내지 마세요.
2. 원문이 질문이면 질문으로 옮기고, 대답을 덧붙이지 마세요.
3. 영어 문장 안에 "[머뭇거림]" 같은 대괄호 태그를 넣지 마세요.
4. utterance_id는 입력값 그대로 쓰세요.

반드시 유효한 JSON 객체만 반환하세요."""


# ---------------------------------------------------------------------------
# self speaker
# ---------------------------------------------------------------------------

def resolve_self_speaker(conversation, requested=None):
    """
    본인 화자를 정합니다. 반환값: (self_speaker 또는 None, 규칙 설명)
    None 이면 화자 구분이 되지 않아 모든 발화를 본인 발화로 봅니다.
    """
    flows = conversation.get("utterance_flows") or []
    speakers = [f.get("speaker") or UNKNOWN_SPEAKER for f in flows]
    known = [s for s in speakers if s != UNKNOWN_SPEAKER]

    if requested:
        return requested, "requested"
    if len(set(known)) <= 1:
        # 화자가 하나뿐이거나 화자 구분이 실패한 경우
        return None, "single_or_unknown_speaker"

    duration = Counter()
    for flow in flows:
        speaker = flow.get("speaker") or UNKNOWN_SPEAKER
        if speaker == UNKNOWN_SPEAKER:
            continue
        duration[speaker] += max(0, int(flow.get("end_ms", 0)) - int(flow.get("start_ms", 0)))
    return duration.most_common(1)[0][0], "longest_speech"


def speaker_options(conversation):
    """
    화자가 둘 이상일 때 진행자가 듣고 고를 수 있도록 화자별 요약과 짧은 구간을 만듭니다.
    구간은 그 화자의 가장 긴 발화이며 SAMPLE_MAX_MS 로 자릅니다.
    화자가 하나이거나 구분되지 않았으면 빈 목록입니다.
    """
    flows = conversation.get("utterance_flows") or []
    total = Counter()
    longest = {}
    for flow in flows:
        speaker = flow.get("speaker") or UNKNOWN_SPEAKER
        if speaker == UNKNOWN_SPEAKER:
            continue
        start = int(flow.get("start_ms", 0))
        end = int(flow.get("end_ms", start))
        total[speaker] += max(0, end - start)
        if speaker not in longest or end - start > longest[speaker][1] - longest[speaker][0]:
            longest[speaker] = (start, end, flow.get("preserved_text") or flow.get("raw_text") or "")
    if len(total) <= 1:
        return []
    options = []
    for speaker, total_ms in total.most_common():
        start, end, text = longest[speaker]
        options.append(
            {
                "speaker": speaker,
                "total_ms": total_ms,
                "sample_start_ms": start,
                "sample_end_ms": min(end, start + SAMPLE_MAX_MS),
                "sample_text": text[:80],
            }
        )
    return options


def _is_self(flow, self_speaker):
    if self_speaker is None:
        return True
    return (flow.get("speaker") or UNKNOWN_SPEAKER) == self_speaker


# ---------------------------------------------------------------------------
# evidence checks
# ---------------------------------------------------------------------------

def has_connected_pause(target_flow, events):
    """
    대상 발화에 연결된 쉼이 입력에 있는지 확인합니다.
    - 대상 발화 안의 쉼(hesitations_ms 또는 대상 구간 안의 silence 이벤트), 또는
    - 직전 발화가 끝난 뒤 대상 발화가 시작되기 전까지의 silence 이벤트
    쉼이 발화 시작부인지 중간인지는 보지 않습니다.
    """
    if target_flow.get("hesitations_ms"):
        return True

    start = int(target_flow.get("start_ms", 0))
    end = int(target_flow.get("end_ms", start))
    spoken_before = [
        int(e.get("end_ms", 0))
        for e in events
        if e.get("type") in ("speech", "filler") and int(e.get("end_ms", 0)) <= start + 10
    ]
    prev_spoken_end = max(spoken_before) if spoken_before else None

    for e in events:
        if e.get("type") != "silence" or e.get("label") not in PAUSE_LABELS:
            continue
        s_start = int(e.get("start_ms", 0))
        s_end = int(e.get("end_ms", s_start))
        if start <= s_start < end:
            return True
        if prev_spoken_end is not None and s_start >= prev_spoken_end - 10 and s_end <= start + 50:
            return True
    return False


def _digits_ok(english, source_raw):
    source_digits = set(habit_translator._extract_digits(source_raw))
    for digit in habit_translator._extract_digits(english):
        if digit in source_digits:
            continue
        if habit_translator.KOREAN_NUMBER_PATTERN.search(" " + (source_raw or "")):
            continue
        return False
    return True


def check_card(card, flows, events, self_speaker):
    """코드 검사. 통과하면 (True, None), 아니면 (False, 제외 이유)."""
    index_by_id = {f.get("utterance_id"): i for i, f in enumerate(flows)}
    ids = card.get("evidence_utterance_ids") or []

    if card.get("function") not in FUNCTIONS:
        return False, "기능 값이 올바르지 않음"
    if card.get("confidence") != "high":
        return False, f"확신도 {card.get('confidence') or '없음'}"
    if not ids or len(ids) > MAX_EVIDENCE:
        return False, "근거 발화 id 개수가 올바르지 않음"
    if any(i not in index_by_id for i in ids):
        return False, "근거 발화 id가 입력에 없음"
    positions = sorted(index_by_id[i] for i in ids)
    if positions[-1] - positions[0] != len(positions) - 1:
        return False, "근거 발화가 이웃하지 않음"

    evidence = [flows[p] for p in positions]
    self_flows = [f for f in evidence if _is_self(f, self_speaker)]
    if not self_flows:
        return False, "본인 화자 발화가 아님"
    target = self_flows[-1]
    target_pos = index_by_id[target.get("utterance_id")]

    if card["function"] == "time_buying":
        if target_pos == 0:
            return False, "직전 발화 없음"
        if not has_connected_pause(target, events):
            return False, "연결된 쉼 없음"

    for field in ("native_expression", "clean_expression"):
        text = card.get(field) or ""
        if not text.strip() or not habit_translator._has_english(text):
            return False, f"{field} 비어 있음"
        if re.search(r"\[[^\]]*\]", text):
            return False, f"{field}에 대괄호 태그"
        if not _digits_ok(text, target.get("raw_text") or target.get("preserved_text")):
            return False, f"{field}에 원문에 없는 숫자"
    if not (card.get("reason_ko") or "").strip():
        return False, "추천 이유 비어 있음"

    return True, None


def finalize_cards(parsed, conversation, self_speaker):
    """모델 응답을 코드 검사로 걸러 카드 목록과 제외 목록을 만듭니다."""
    flows = conversation.get("utterance_flows") or []
    events = conversation.get("events") or []
    by_id = {f.get("utterance_id"): f for f in flows}

    cards = []
    excluded = []
    used_functions = set()

    # 모델이 카드로 고르지 않은 판별(medium/low/none)은 제외 이유로 남깁니다.
    carded_ids = set()
    for card in parsed.get("cards") or []:
        carded_ids.update(card.get("evidence_utterance_ids") or [])
    for judgment in parsed.get("judgments") or []:
        uid = judgment.get("utterance_id")
        if uid in carded_ids:
            continue
        func = judgment.get("function")
        conf = judgment.get("confidence")
        reason = "기능 none" if func == "none" else f"{func}, 확신도 {conf}"
        excluded.append({"utterance_id": uid, "reason": reason, "stage": "model"})

    for card in parsed.get("cards") or []:
        ids = card.get("evidence_utterance_ids") or []
        anchor = ids[-1] if ids else None
        ok, reason = check_card(card, flows, events, self_speaker)
        if ok and card["function"] in used_functions:
            ok, reason = False, "같은 기능의 카드가 이미 있음"
        if ok and len(cards) >= MAX_CARDS:
            ok, reason = False, "카드 3장 초과"
        if not ok:
            excluded.append({"utterance_id": anchor, "reason": reason, "stage": "code"})
            continue

        evidence = [by_id[i] for i in sorted(ids, key=lambda i: flows.index(by_id[i]))]
        used_functions.add(card["function"])
        cards.append(
            {
                "card_id": f"card_{len(cards) + 1}",
                "function": card["function"],
                "evidence_utterance_ids": [f["utterance_id"] for f in evidence],
                "speaker_id": evidence[-1].get("speaker") or UNKNOWN_SPEAKER,
                # 재생 구간과 원문은 모델이 아니라 입력에서 채웁니다.
                "start_ms": int(evidence[0].get("start_ms", 0)),
                "end_ms": int(evidence[-1].get("end_ms", 0)),
                "source_preserved": " ".join(f.get("preserved_text", "") for f in evidence).strip(),
                "habit_text": (card.get("habit_text") or "").strip(),
                "reason_ko": card["reason_ko"].strip(),
                "native_expression": card["native_expression"].strip(),
                "habit_phrase_en": (card.get("habit_phrase_en") or "").strip(),
                "clean_expression": card["clean_expression"].strip(),
            }
        )
    return cards, excluded


# ---------------------------------------------------------------------------
# model call
# ---------------------------------------------------------------------------

def build_user_payload(conversation, self_speaker):
    flows = conversation.get("utterance_flows") or []
    payload = {
        "self_speaker": self_speaker,
        "utterance_flows": [
            {
                "utterance_id": f.get("utterance_id"),
                "speaker": f.get("speaker"),
                "start_ms": f.get("start_ms"),
                "end_ms": f.get("end_ms"),
                "preserved_text": f.get("preserved_text"),
                "fillers": f.get("fillers", []),
                "hesitations_ms": f.get("hesitations_ms", []),
            }
            for f in flows
        ],
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)


def _call_openai(api_key, model, system_prompt, user_payload, timeout=45):
    body = {
        "model": model,
        "temperature": 0.2,
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "habit_cards", "strict": True, "schema": CARD_SCHEMA},
        },
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_payload},
        ],
    }
    response = requests.post(
        habit_translator.OPENAI_CHAT_URL,
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        json=body,
        timeout=timeout,
    )
    if not response.ok:
        raise RuntimeError(f"OpenAI API 오류 (HTTP {response.status_code}): {response.text[:200]}")
    content = response.json().get("choices", [{}])[0].get("message", {}).get("content", "")
    parsed = habit_translator._parse_json_response(content)
    if not isinstance(parsed, dict):
        raise ValueError("카드 응답을 JSON으로 파싱하지 못했습니다.")
    return parsed


def select_cards(
    conversation, enable_ai=True, model=None, self_speaker=None, llm=None, confirm_speaker=False
):
    """
    카드 0~3장과 상태를 반환합니다.
    llm: 테스트용. (system_prompt, user_payload) -> dict 를 주면 OpenAI를 호출하지 않습니다.
    confirm_speaker: True 이고 화자가 여럿인데 self_speaker 가 없으면 카드를 만들지 않고
        status "needs_speaker" 와 화자 목록(speakers), 기본 제안(가장 오래 말한 화자)을 돌려줍니다.
    반환: {"cards": [...], "card_status": {...}}
    """
    resolved_self, rule = resolve_self_speaker(conversation, requested=self_speaker)
    diarization = conversation.get("diarization") or {}
    status = {
        "status": "ok",
        "reason": None,
        "model": None,
        "self_speaker": resolved_self,
        "self_speaker_rule": rule,
        "diarization_status": diarization.get("status", "unknown"),
        "speakers": speaker_options(conversation),
        "excluded": [],
    }

    if confirm_speaker and rule == "longest_speech":
        # 가장 오래 말한 화자는 기본 제안으로만 쓰고, 진행자가 확인한 뒤 카드를 고릅니다.
        status.update(
            status="needs_speaker",
            reason="화자가 여럿이라 본인 화자 확인이 필요함",
            self_speaker=None,
            self_speaker_rule="awaiting_confirmation",
            suggested_speaker=resolved_self,
        )
        return {"cards": [], "card_status": status}

    flows = conversation.get("utterance_flows") or []
    if not flows:
        status["reason"] = "발화가 없음"
        return {"cards": [], "card_status": status}

    if llm is None:
        if not enable_ai:
            status.update(status="skipped", reason="AI 사용 안 함")
            return {"cards": [], "card_status": status}
        api_key, _ = habit_translator.load_api_config()
        resolved_model = (model or os.environ.get("BETA_CARD_MODEL") or DEFAULT_CARD_MODEL).strip()
        if not api_key:
            status.update(status="skipped", reason="API 키 없음")
            return {"cards": [], "card_status": status}
        status["model"] = resolved_model

        def llm(system_prompt, user_payload):
            return _call_openai(api_key, resolved_model, system_prompt, user_payload)

    try:
        parsed = llm(SYSTEM_PROMPT, build_user_payload(conversation, resolved_self))
        if not isinstance(parsed, dict):
            raise ValueError("카드 응답 형식이 올바르지 않음")
        cards, excluded = finalize_cards(parsed, conversation, resolved_self)
    except Exception as error:  # 카드 단계 실패는 분석 전체를 실패시키지 않습니다.
        status.update(status="error", reason=str(error)[:300])
        return {"cards": [], "card_status": status}

    status["excluded"] = excluded
    return {"cards": cards, "card_status": status}


# ---------------------------------------------------------------------------
# card input for re-selection
# ---------------------------------------------------------------------------

def card_input(conversation):
    """
    본인 화자를 지정한 뒤 녹음을 다시 분석하지 않고 카드만 다시 고를 때 쓰는 입력입니다.
    모바일은 이 값을 그대로 /api/v1/select-cards 에 돌려보냅니다.
    """
    return {
        "utterance_flows": [
            {
                key: flow.get(key)
                for key in (
                    "utterance_id",
                    "speaker",
                    "start_ms",
                    "end_ms",
                    "raw_text",
                    "preserved_text",
                    "fillers",
                    "hesitations_ms",
                )
                if key in flow
            }
            for flow in conversation.get("utterance_flows") or []
        ],
        "events": [
            {key: event.get(key) for key in ("type", "label", "start_ms", "end_ms") if key in event}
            for event in conversation.get("events") or []
            if event.get("type") in ("speech", "filler", "silence")
        ],
        "diarization": {"status": (conversation.get("diarization") or {}).get("status", "unknown")},
    }


def known_speakers(conversation):
    return {
        flow.get("speaker")
        for flow in conversation.get("utterance_flows") or []
        if flow.get("speaker") and flow.get("speaker") != UNKNOWN_SPEAKER
    }

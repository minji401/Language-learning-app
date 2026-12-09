"""
habit_translator.py
추임새·침묵(머뭇거림)·반복/말 끊김이 보존된 원문 흐름을 바탕으로
자연스러운 원어민 영어 표현과 간단한 학습 피드백/요약을 생성하는 모듈입니다.

핵심 기능:
1) 말버릇·침묵 맥락을 반영한 원어민 구어체 영어 변환 (OpenAI API 호출)
2) 원문에 없는 사실/답변/숫자/과도한 부연을 지어내지 않도록 경량 검증 및 1회 재요청 제한
3) API 키가 없거나 --no-ai / 네트워크 오류 시에도 베타 흐름이 끊기지 않는 안전 fallback
"""

import json
import os
import re
from pathlib import Path

import requests
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
OPENAI_CHAT_URL = "https://api.openai.com/v1/chat/completions"
DEFAULT_MODEL = "gpt-4o-mini"

# 한국어 숫자 표현이 원문에 있을 때 영어 숫자 표기(예: "2", "10")를 허용하기 위한 패턴
KOREAN_NUMBER_PATTERN = re.compile(
    r"(?:^|\s)(?:하나|둘|셋|넷|다섯|여섯|일곱|여덟|아홉|열|영|공|일|이|삼|사|오|육|칠|팔|구|십|백|천|만|한|두|세|네|첫|절반|반)"
    r"(?=$|\s|개|명|번|시|분|초|원|년|월|일|주|번째)"
)

# 모델 응답 JSON 스키마 (strict json_schema 우선 시도, 실패 시 json_object fallback)
TRANSLATION_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "overall_summary": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "habit_summary": {"type": "string"},
                "learning_feedback": {
                    "type": "array",
                    "items": {"type": "string"},
                },
                "key_takeaway": {"type": "string"},
            },
            "required": ["habit_summary", "learning_feedback", "key_takeaway"],
        },
        "translations": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "utterance_id": {"type": "string"},
                    "speaker": {"type": "string"},
                    "source_preserved": {"type": "string"},
                    "habit_context": {"type": "string"},
                    "native_expression": {"type": "string"},
                    "clean_native_expression": {"type": "string"},
                    "korean_meaning": {"type": "string"},
                    "learning_tip": {"type": "string"},
                },
                "required": [
                    "utterance_id",
                    "speaker",
                    "source_preserved",
                    "habit_context",
                    "native_expression",
                    "clean_native_expression",
                    "korean_meaning",
                    "learning_tip",
                ],
            },
        },
    },
    "required": ["overall_summary", "translations"],
}


def load_api_config(api_key=None, model=None):
    """
    환경 변수 -> beta_pipeline/.env -> ../apps/api/.env 순으로
    OpenAI API 키와 모델 설정을 찾아 반환합니다.
    """
    env_candidates = [
        BASE_DIR / ".env",
        BASE_DIR.parent / "apps" / "api" / ".env",
    ]
    for env_file in env_candidates:
        if env_file.exists():
            load_dotenv(dotenv_path=env_file, override=False)

    resolved_key = (api_key or os.environ.get("OPENAI_API_KEY") or "").strip()
    resolved_model = (
        model
        or os.environ.get("BETA_TRANSLATION_MODEL")
        or os.environ.get("OPENAI_ANALYSIS_MODEL")
        or DEFAULT_MODEL
    ).strip()

    return resolved_key, resolved_model


def _strip_timing_markers(text):
    return re.sub(r"\[(?:머뭇거림|짧은쉼)\s+\d+ms\]", "", text or "").strip()


def _normalize_loose(text):
    cleaned = _strip_timing_markers(text).lower()
    cleaned = re.sub(r"[^\w\s가-힣]", " ", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def _has_english(text):
    return bool(re.search(r"[A-Za-z]", text or ""))


def _extract_digits(text):
    return re.findall(r"\d+", text or "")


def _count_sentences(text):
    parts = [p.strip() for p in re.split(r"[.?!]+", text or "") if p.strip()]
    return max(1, len(parts)) if (text or "").strip() else 0


def _build_system_prompt():
    return """당신은 한국어 구어체 말버릇(추임새, 머뭇거림, 반복, 말 끊김)을 살려 자연스러운 원어민 구어체 영어 표현으로 바꿔 주는 영어 스피킹 코치입니다.

[절대 규칙 - 환각 방지]
1. 입력으로 주어진 utterance_flows에 실제로 있는 발화만 변환하세요. 새로운 대사, 대답, 후속 조언, 배경 사연, 원문에 없는 숫자·시간·고유명사를 절대 지어내지 마세요.
2. 원문이 질문이면 질문 그대로 영어로 옮기세요. 질문에 대한 대답을 덧붙이지 마세요.
3. 입력에 없는 새로운 화자를 만들지 말고, 각 항목의 utterance_id와 speaker를 입력값 그대로 유지하세요.
4. source_preserved는 입력의 preserved_text를 한 글자도 바꾸지 말고 그대로 복사하세요.
5. native_expression은 원문의 추임새("어...", "음...", "그니까"), 머뭇거림([머뭇거림 Nms]), 망설임/조심스러움의 뉘앙스를 원어민 구어체(예: "Um...", "I mean,", "Well,", "kind of", "...")로 자연스럽게 살리되, 의미는 원문과 100% 같아야 합니다. 절대 "[700ms hesitation]"이나 "[머뭇거림]" 같은 대괄호 메타 태그를 영어 문장 안에 넣지 마세요. 실제 입으로 말할 수 있는 자연스러운 영어 문장만 쓰세요.
6. clean_native_expression은 같은 의미를 군더더기 없이 매끄럽게 말한 원어민 구어체입니다. 역시 원문에 없는 내용은 추가하지 마세요.
7. habit_context, korean_meaning, learning_tip, overall_summary는 모두 한국어로 간결하고 실용적으로 작성하세요.
8. 입력 utterance_flows에 들어 있는 모든 utterance_id를 하나도 빠뜨리지 말고 순서대로 번역하세요. 발화가 짧거나 불명확해도 생략하지 말고 원문 의미 그대로 짧고 자연스럽게 옮기세요.

반드시 유효한 JSON 객체만 반환하세요."""


def _build_user_payload(conversation_data, flows_subset):
    summary = conversation_data.get("summary") or {}
    diarization = conversation_data.get("diarization") or {}

    payload = {
        "summary_stats": {
            "speech_count": summary.get("speech_count", 0),
            "filler_count": summary.get("filler_count", 0),
            "inline_filler_hit_count": summary.get("inline_filler_hit_count", 0),
            "hesitation_count": summary.get("hesitation_count", 0),
            "total_silence_ms": summary.get("total_silence_ms", 0),
            "diarization_status": diarization.get("status", "unknown"),
        },
        "utterance_flows": [
            {
                "utterance_id": f["utterance_id"],
                "speaker": f["speaker"],
                "preserved_text": f["preserved_text"],
                "fillers": f.get("fillers", []),
                "hesitations_ms": f.get("hesitations_ms", []),
                "disfluencies": f.get("disfluencies", []),
            }
            for f in flows_subset
        ],
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)


def _strip_json_fences(content):
    cleaned = (content or "").strip().lstrip("\ufeff")
    match = re.search(r"```(?:json|JSON)?\s*([\s\S]*?)```", cleaned)
    if match:
        return match.group(1).strip()
    return cleaned


def _parse_json_response(content):
    cleaned = _strip_json_fences(content)
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end != -1 and end > start:
            try:
                return json.loads(cleaned[start : end + 1])
            except json.JSONDecodeError:
                return None
        return None


def _request_openai(api_key, model, messages, use_schema=True, timeout=45):
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    response_format = (
        {
            "type": "json_schema",
            "json_schema": {
                "name": "habit_translation_result",
                "strict": True,
                "schema": TRANSLATION_SCHEMA,
            },
        }
        if use_schema
        else {"type": "json_object"}
    )
    body = {
        "model": model,
        "temperature": 0.2,
        "response_format": response_format,
        "messages": messages,
    }
    return requests.post(OPENAI_CHAT_URL, headers=headers, json=body, timeout=timeout)


def validate_translation_result(parsed, utterance_flows, preserved_transcript):
    """
    원문에 없는 추가 내용(환각)을 가볍게 검증하고 제한합니다.
    - 입력 utterance_id에 없는 발화는 제거(drop)
    - speaker / source_preserved는 실제 원문 값으로 고정(grounding)
    - 과도한 길이 팽창, 원문 없는 숫자 추가, 질문에 대한 임의 답변 생성, 영어 누락을 검사
    """
    flow_by_id = {f["utterance_id"]: f for f in utterance_flows}
    transcript_norm = _normalize_loose(preserved_transcript)

    raw_translations = parsed.get("translations") if isinstance(parsed, dict) else []
    if not isinstance(raw_translations, list):
        raw_translations = []

    validated_items = []
    seen_ids = set()
    dropped_count = 0
    flagged_count = 0
    hard_issues = []
    all_warnings = []

    for item in raw_translations:
        if not isinstance(item, dict):
            dropped_count += 1
            continue

        utt_id = str(item.get("utterance_id", "")).strip()
        source_flow = flow_by_id.get(utt_id)

        # utterance_id가 어긋나면 source_preserved 텍스트로 원문 매칭 시도
        if source_flow is None:
            candidate_norm = _normalize_loose(str(item.get("source_preserved", "")))
            for f in utterance_flows:
                if f["utterance_id"] in seen_ids:
                    continue
                flow_norm = _normalize_loose(f["preserved_text"])
                if candidate_norm and (candidate_norm in flow_norm or flow_norm in candidate_norm):
                    source_flow = f
                    utt_id = f["utterance_id"]
                    break

        if source_flow is None or utt_id in seen_ids:
            dropped_count += 1
            all_warnings.append(f"원문에 없는 발화 항목 제외됨 (utterance_id={utt_id or 'unknown'})")
            continue

        seen_ids.add(utt_id)
        item_warnings = []
        is_hard_fail = False

        # 실제 원문과 화자로 고정 (모델이 원문이나 화자를 변조하지 못하도록 제한)
        actual_source = source_flow["preserved_text"]
        actual_speaker = source_flow["speaker"]
        model_speaker = str(item.get("speaker", "")).strip()
        if model_speaker and model_speaker != actual_speaker:
            item_warnings.append(f"화자 불일치 보정({model_speaker} -> {actual_speaker})")

        source_core = _strip_timing_markers(actual_source)
        if _normalize_loose(source_core) and _normalize_loose(source_core) not in transcript_norm:
            item_warnings.append("원문 타임라인 매칭 확인 필요")

        native_expr = re.sub(r"\s*\[[^\]]*(?:hesitation|pause|머뭇거림|쉼|ms)[^\]]*\]\s*", " ", str(item.get("native_expression", ""))).strip()
        native_expr = re.sub(r"\s+", " ", native_expr)
        clean_expr = re.sub(r"\s*\[[^\]]*(?:hesitation|pause|머뭇거림|쉼|ms)[^\]]*\]\s*", " ", str(item.get("clean_native_expression", ""))).strip()
        clean_expr = re.sub(r"\s+", " ", clean_expr) or native_expr

        # 검증 1: 영어 표현 존재 여부
        if not native_expr or not _has_english(native_expr):
            is_hard_fail = True
            item_warnings.append("영어 표현 누락(non_english)")

        # 검증 2: 원문 대비 과도한 길이/문장 수 팽창(환각 부연) 검사
        src_chars = len(re.sub(r"\s+", "", source_core))
        src_words = max(1, len(source_core.split()))
        eng_words = len(native_expr.split())
        max_allowed_words = max(14, int(src_chars * 1.45) + 6, src_words * 4 + 6)
        if eng_words > max_allowed_words:
            is_hard_fail = True
            item_warnings.append(
                f"원문 대비 과도한 확장 감지(영어 {eng_words}단어 > 허용 {max_allowed_words}단어)"
            )

        src_sentences = _count_sentences(source_core)
        eng_sentences = _count_sentences(native_expr)
        if eng_sentences >= src_sentences + 2 and eng_words > 18:
            item_warnings.append(
                f"문장 수 증가 감지(원문 {src_sentences}문장 -> 영어 {eng_sentences}문장)"
            )

        # 검증 3: 원문에 없는 숫자/시간 추가 검사
        src_digits = set(_extract_digits(source_core))
        eng_digits = set(_extract_digits(native_expr))
        has_ko_num_word = bool(KOREAN_NUMBER_PATTERN.search(source_core))
        extra_digits = eng_digits - src_digits
        if extra_digits and not has_ko_num_word:
            is_hard_fail = True
            item_warnings.append(f"원문에 없는 숫자 추가 감지({sorted(extra_digits)})")

        # 검증 4: 질문 원문에 임의 답변을 붙였는지 검사
        if "?" in source_core and "?" in native_expr:
            after_q = native_expr.split("?", 1)[1].strip()
            if len(after_q.split()) >= 4 and not after_q.endswith("?"):
                is_hard_fail = True
                item_warnings.append("질문 뒤에 원문에 없는 답변이 덧붙여졌을 가능성 감지")

        if item_warnings:
            flagged_count += 1
            all_warnings.extend([f"[{utt_id}] {w}" for w in item_warnings])
        if is_hard_fail:
            hard_issues.append(f"{utt_id}: {', '.join(item_warnings)}")

        validated_items.append(
            {
                "utterance_id": utt_id,
                "speaker": actual_speaker,
                "source_preserved": actual_source,
                "habit_context": str(item.get("habit_context", "")).strip(),
                "native_expression": native_expr,
                "clean_native_expression": clean_expr,
                "korean_meaning": str(item.get("korean_meaning", "")).strip(),
                "learning_tip": str(item.get("learning_tip", "")).strip(),
                "validation": {
                    "passed": not is_hard_fail,
                    "warnings": item_warnings,
                },
            }
        )

    # 입력 순서를 유지하도록 정렬
    order_index = {f["utterance_id"]: idx for idx, f in enumerate(utterance_flows)}
    validated_items.sort(key=lambda x: order_index.get(x["utterance_id"], 999))

    raw_summary = parsed.get("overall_summary") if isinstance(parsed, dict) else {}
    if not isinstance(raw_summary, dict):
        raw_summary = {}

    feedback_list = raw_summary.get("learning_feedback")
    if not isinstance(feedback_list, list):
        feedback_list = []
    feedback_list = [str(tip).strip() for tip in feedback_list if str(tip).strip()][:4]

    overall_summary = {
        "habit_summary": str(raw_summary.get("habit_summary", "")).strip(),
        "learning_feedback": feedback_list,
        "key_takeaway": str(raw_summary.get("key_takeaway", "")).strip(),
    }

    checked_count = len(validated_items)
    passed_count = sum(1 for x in validated_items if x["validation"]["passed"])
    validation_report = {
        "passed": len(hard_issues) == 0 and checked_count > 0,
        "checked_count": checked_count,
        "passed_count": passed_count,
        "flagged_count": flagged_count,
        "dropped_count": dropped_count,
        "hard_issues": hard_issues,
        "warnings": all_warnings,
    }

    return {
        "overall_summary": overall_summary,
        "translations": validated_items,
        "validation": validation_report,
    }


def _build_fallback_translation(conversation_data, reason, max_utterances=40):
    """
    API 키가 없거나 --no-ai 실행, 네트워크 오류 시 파이프라인이 멈추지 않도록
    규칙 기반 최소 베타 결과를 반환합니다.
    """
    flows = conversation_data.get("utterance_flows") or []
    summary = conversation_data.get("summary") or {}

    translations = []
    for f in flows[:max_utterances]:
        fillers = f.get("fillers") or []
        hesitations = f.get("hesitations_ms") or []
        disfluencies = f.get("disfluencies") or []

        context_bits = []
        if fillers:
            context_bits.append(f"추임새({', '.join(fillers)})")
        if hesitations:
            context_bits.append(f"머뭇거림({', '.join(str(ms) + 'ms' for ms in hesitations)})")
        if "repetition" in disfluencies:
            context_bits.append("반복 발화")
        if "cutoff" in disfluencies:
            context_bits.append("말 끊김")

        habit_context = (
            " / ".join(context_bits) + " 흐름이 원문에 보존되었습니다."
            if context_bits
            else "비교적 끊김 없는 일반 발화 흐름입니다."
        )

        # 데모 샘플 문장에 대해서는 베타 동작 확인용 예시 표현을 제공
        raw_text = f.get("raw_text", "")
        if "과제가 좀 어려운데요" in raw_text:
            native_expr = "Um... today's assignment is kind of tough."
            clean_expr = "Today's assignment is a bit challenging."
            ko_meaning = "음... 오늘 과제가 좀 어렵네요."
        elif "내일까지 해 보겠습니다" in raw_text:
            native_expr = "Um, I mean... I'll try to get it done by tomorrow."
            clean_expr = "I'll try to finish it by tomorrow."
            ko_meaning = "음, 그니까... 내일까지 해 볼게요."
        else:
            native_expr = "(AI 연결 필요 - OPENAI_API_KEY 설정 후 원어민 표현 자동 생성)"
            clean_expr = native_expr
            ko_meaning = _strip_timing_markers(f.get("preserved_text", ""))

        translations.append(
            {
                "utterance_id": f["utterance_id"],
                "speaker": f["speaker"],
                "source_preserved": f["preserved_text"],
                "habit_context": habit_context,
                "native_expression": native_expr,
                "clean_native_expression": clean_expr,
                "korean_meaning": ko_meaning,
                "learning_tip": "머뭇거림 구간에서는 'Um...', 'Well...', 'I mean...' 같은 자연스러운 영어 필러로 흐름을 이어갈 수 있습니다.",
                "validation": {
                    "passed": True,
                    "warnings": ["오프라인 fallback 결과"],
                },
            }
        )

    habit_summary = (
        f"발화 {summary.get('speech_count', 0)}회, 추임새 구간 {summary.get('filler_count', 0)}회"
        f"(문장 내 추임새 {summary.get('inline_filler_hit_count', 0)}회), "
        f"머뭇거림(≥500ms) {summary.get('hesitation_count', 0)}회가 보존되었습니다."
    )

    return {
        "mode": "fallback",
        "model": None,
        "fallback_reason": reason,
        "overall_summary": {
            "habit_summary": habit_summary,
            "learning_feedback": [
                "긴 침묵 앞뒤의 추임새('어...', '음...')는 영어에서 'Um...', 'Well...'로 자연스럽게 치환해 연습해 보세요.",
                "반복되거나 끊긴 문장은 핵심 동사부터 짧게 말하는 clean 표현과 비교하며 복습하면 효과적입니다.",
            ],
            "key_takeaway": "AI API 연결 시 보존된 말버릇 맥락을 반영한 맞춤 원어민 표현이 자동 생성됩니다.",
        },
        "translations": translations,
        "validation": {
            "passed": True,
            "checked_count": len(translations),
            "passed_count": len(translations),
            "flagged_count": 0,
            "dropped_count": 0,
            "retry_used": False,
            "hard_issues": [],
            "warnings": [reason],
        },
    }


def translate_habits(
    conversation_data,
    api_key=None,
    model=None,
    enable_ai=True,
    max_utterances=40,
    batch_size=12,
):
    """
    data_mapper가 만든 conversation_data를 받아
    추임새·침묵 보존 원문 흐름 -> 원어민 영어 표현 + 학습 피드백 + 환각 검증 결과를 반환합니다.
    발화가 많을 때는 batch_size 단위로 분할 호출해 아래쪽 발화가 누락되지 않도록 처리합니다.
    """
    utterance_flows = (conversation_data.get("utterance_flows") or [])[:max_utterances]
    preserved_transcript = conversation_data.get("preserved_transcript", "")

    if not utterance_flows:
        return _build_fallback_translation(
            conversation_data,
            reason="변환할 발화 흐름(utterance_flows)이 비어 있어 fallback을 반환했습니다.",
            max_utterances=max_utterances,
        )

    if not enable_ai:
        return _build_fallback_translation(
            conversation_data,
            reason="사용자 옵션(--no-ai)으로 AI 호출을 건너뛰고 fallback을 반환했습니다.",
            max_utterances=max_utterances,
        )

    resolved_key, resolved_model = load_api_config(api_key=api_key, model=model)
    if not resolved_key:
        print("[안내] OPENAI_API_KEY가 없어 오프라인 fallback 결과를 생성합니다.")
        return _build_fallback_translation(
            conversation_data,
            reason="OPENAI_API_KEY가 설정되지 않아 오프라인 fallback 결과를 생성했습니다.",
            max_utterances=max_utterances,
        )

    def call_and_parse(msg_list):
        resp = _request_openai(resolved_key, resolved_model, msg_list, use_schema=True)
        if not resp.ok:
            print(f"[안내] json_schema 요청 실패(HTTP {resp.status_code}), json_object로 재시도합니다.")
            resp = _request_openai(resolved_key, resolved_model, msg_list, use_schema=False)
        if not resp.ok:
            raise RuntimeError(f"OpenAI API 오류 (HTTP {resp.status_code}): {resp.text[:200]}")

        body = resp.json()
        content = body.get("choices", [{}])[0].get("message", {}).get("content", "")
        parsed = _parse_json_response(content)
        if not isinstance(parsed, dict):
            raise ValueError("AI 응답을 JSON으로 파싱하지 못했습니다.")
        return parsed

    try:
        batches = [
            utterance_flows[i : i + batch_size]
            for i in range(0, len(utterance_flows), batch_size)
        ]
        print(
            f"[정보] AI 원어민 표현 변환 중... "
            f"(model={resolved_model}, 발화 흐름 {len(utterance_flows)}개, 배치 {len(batches)}회)"
        )

        combined_translations = []
        combined_hard_issues = []
        combined_warnings = []
        total_checked = 0
        total_passed = 0
        total_flagged = 0
        total_dropped = 0
        any_retry_used = False
        final_summary = {"habit_summary": "", "learning_feedback": [], "key_takeaway": ""}

        for batch_idx, batch_flows in enumerate(batches, start=1):
            messages = [
                {"role": "system", "content": _build_system_prompt()},
                {"role": "user", "content": _build_user_payload(conversation_data, batch_flows)},
            ]
            first_parsed = call_and_parse(messages)
            validated = validate_translation_result(first_parsed, batch_flows, preserved_transcript)

            if not validated["validation"]["passed"] and validated["validation"]["hard_issues"]:
                any_retry_used = True
                issue_text = "; ".join(validated["validation"]["hard_issues"])
                print(
                    f"[검증] 배치 {batch_idx} 환각/확장 위반 감지로 1회 보정 재요청합니다: {issue_text}"
                )
                retry_messages = list(messages) + [
                    {
                        "role": "user",
                        "content": (
                            "이전 응답에서 다음 검증 문제가 발견되었습니다: "
                            f"{issue_text}\n"
                            "원문에 없는 내용·숫자·답변을 모두 제거하고, 입력된 모든 utterance_id와 speaker를 "
                            "정확히 지켜서 원문 의미와 길이에 충실한 자연스러운 영어로 다시 JSON을 작성해 주세요."
                        ),
                    }
                ]
                second_parsed = call_and_parse(retry_messages)
                second_validated = validate_translation_result(
                    second_parsed, batch_flows, preserved_transcript
                )
                if second_validated["validation"]["passed_count"] >= validated["validation"]["passed_count"]:
                    validated = second_validated

            combined_translations.extend(validated["translations"])
            val = validated["validation"]
            total_checked += val["checked_count"]
            total_passed += val["passed_count"]
            total_flagged += val["flagged_count"]
            total_dropped += val["dropped_count"]
            combined_hard_issues.extend(val["hard_issues"])
            combined_warnings.extend(val["warnings"])

            # 첫 번째 배치(또는 비어 있지 않은 배치)의 회화 피드백 요약을 채택
            if batch_idx == 1 or not final_summary["learning_feedback"]:
                batch_sum = validated["overall_summary"]
                if batch_sum.get("habit_summary") and not final_summary["habit_summary"]:
                    final_summary["habit_summary"] = batch_sum["habit_summary"]
                for tip in batch_sum.get("learning_feedback") or []:
                    if tip not in final_summary["learning_feedback"] and len(final_summary["learning_feedback"]) < 4:
                        final_summary["learning_feedback"].append(tip)
                if batch_sum.get("key_takeaway") and not final_summary["key_takeaway"]:
                    final_summary["key_takeaway"] = batch_sum["key_takeaway"]

        return {
            "mode": "ai",
            "model": resolved_model,
            "fallback_reason": None,
            "overall_summary": final_summary,
            "translations": combined_translations,
            "validation": {
                "passed": len(combined_hard_issues) == 0 and total_checked > 0,
                "checked_count": total_checked,
                "passed_count": total_passed,
                "flagged_count": total_flagged,
                "dropped_count": total_dropped,
                "retry_used": any_retry_used,
                "hard_issues": combined_hard_issues,
                "warnings": combined_warnings,
            },
        }

    except Exception as e:
        print("[안내] AI 변환 중 오류 발생, 오프라인 fallback으로 전환합니다:", e)
        return _build_fallback_translation(
            conversation_data,
            reason=f"AI 변환 호출 실패({e})로 인해 오프라인 fallback을 반환했습니다.",
            max_utterances=max_utterances,
        )

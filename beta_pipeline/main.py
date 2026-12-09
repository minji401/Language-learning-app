"""
main.py
말버릇(추임새·침묵·비정형 발화) 보존 + 화자 분리(미식별 fallback) +
AI 원어민 영어 표현 변환 및 환각 검증 베타 파이프라인 실행 진입점입니다.

전체 흐름:
  1) 침묵(공백/머뭇거림) 구간 측정       (audio_processor)
  2) Whisper 추임새·비정형 발화 보존 전사 (stt_engine)
  3) 경량 화자 분리 + 미식별 fallback     (diarizer)
  4) 타임라인 통합 + 보존 원문 흐름 생성  (data_mapper)
  5) 원어민 영어 표현 변환 + 환각 검증    (habit_translator)
  6) 터미널 베타 리포트 출력 + JSON 저장
"""

import argparse
from datetime import datetime
import json
import os
import sys

import data_mapper
import diarizer
import habit_translator
import card_selector

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
INPUT_FOLDER = os.path.join(BASE_DIR, "input")
OUTPUT_FOLDER = os.path.join(BASE_DIR, "output")
DEFAULT_AUDIO_NAME = "sample.wav"
OUTPUT_JSON_NAME = "conversation_data.json"


def find_audio_file(user_path=None):
    """
    분석할 음성 파일 경로를 찾습니다.
    1순위: 사용자가 명령줄 인자로 준 경로
    2순위: beta_pipeline/input/sample.wav (또는 input 폴더의 첫 번째 음성 파일)
    없으면 None을 반환합니다.
    """
    if user_path is not None and user_path != "":
        if os.path.exists(user_path):
            return user_path
        alt_path = os.path.join(BASE_DIR, user_path)
        if os.path.exists(alt_path):
            return alt_path
        print("[오류] 지정한 파일을 찾을 수 없습니다:", user_path)
        return None

    if not os.path.exists(INPUT_FOLDER):
        os.makedirs(INPUT_FOLDER, exist_ok=True)
        print("[안내] input 폴더를 새로 만들었습니다:", INPUT_FOLDER)
        return None

    default_path = os.path.join(INPUT_FOLDER, DEFAULT_AUDIO_NAME)
    if os.path.exists(default_path):
        return default_path

    allowed = (".wav", ".mp3", ".m4a", ".flac")
    for name in sorted(os.listdir(INPUT_FOLDER)):
        if os.path.splitext(name)[1].lower() in allowed:
            return os.path.join(INPUT_FOLDER, name)

    return None


def make_sample_demo_data():
    """
    음성 파일 없이도 전체 베타 파이프라인(보존 -> 화자 fallback -> AI 변환/검증)을
    즉시 확인할 수 있는 샘플 데이터를 생성합니다.
    """
    print("[안내] 샘플 데모 데이터로 베타 파이프라인을 실행합니다.")

    silence_list = [
        {"start_ms": 800, "end_ms": 1500, "duration_ms": 700, "label": "hesitation"},
        {"start_ms": 3200, "end_ms": 3600, "duration_ms": 400, "label": "short_pause"},
        {"start_ms": 5000, "end_ms": 5800, "duration_ms": 800, "label": "hesitation"},
    ]

    stt_segments = [
        {"start_ms": 0, "end_ms": 800, "text": "어...", "is_filler": True},
        {"start_ms": 1500, "end_ms": 3200, "text": "오늘 과제가 좀 어려운데요", "is_filler": False},
        {"start_ms": 3600, "end_ms": 5000, "text": "음... 그니까", "is_filler": True},
        {"start_ms": 5800, "end_ms": 7500, "text": "내일까지 해 보겠습니다", "is_filler": False},
    ]

    return silence_list, stt_segments


def save_json(data, output_path):
    """
    최종 베타 파이프라인 결과를 JSON 파일로 저장합니다.
    """
    folder = os.path.dirname(output_path)
    if folder:
        os.makedirs(folder, exist_ok=True)

    try:
        with open(output_path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        print("[성공] JSON 저장 완료:", output_path)
        return True
    except Exception as e:
        print("[오류] JSON 저장에 실패했습니다:", e)
        return False


def print_beta_report(conversation):
    """
    터미널에서 추임새·침묵 보존 결과, 화자 분리 상태, 원어민 표현 변환,
    환각 검증 결과, 학습 피드백을 한 번에 확인할 수 있게 출력합니다.
    """
    summary = conversation.get("summary") or {}
    diarization = conversation.get("diarization") or {}
    translation = conversation.get("translation") or {}
    validation = translation.get("validation") or {}
    overall = translation.get("overall_summary") or {}

    print("")
    print("=" * 68)
    print("  [베타 테스트 요약] 말버릇·침묵 보존 & 원어민 표현 변환 결과")
    print("=" * 68)
    print(f"  입력 소스          : {conversation.get('source_audio', '-')}")
    print(f"  실행 모드          : {conversation.get('mode', '-')} / AI변환: {translation.get('mode', '-')} ({translation.get('model') or 'offline'})")
    print(f"  일반 발화 구간     : {summary.get('speech_count', 0)} 개")
    print(
        f"  추임새 보존        : 단독 {summary.get('filler_count', 0)} 개 / "
        f"문장 내 추임새 {summary.get('inline_filler_hit_count', 0)} 회"
    )
    print(f"  비정형 발화 구간   : {summary.get('disfluency_event_count', 0)} 개 (추임새·반복·말 끊김)")
    print(
        f"  침묵/머뭇거림      : 머뭇거림(≥500ms) {summary.get('hesitation_count', 0)} 회 / "
        f"짧은 쉼 {summary.get('short_pause_count', 0)} 회 / "
        f"총 {summary.get('total_silence_ms', 0)} ms"
    )
    print(
        f"  화자 분리          : {diarization.get('status', 'unknown')} "
        f"(화자={', '.join(diarization.get('speakers', [])) or 'SPEAKER_UNKNOWN'}, "
        f"fallback={diarization.get('fallback_used', True)})"
    )
    print(f"    └ 사유           : {diarization.get('reason', '-')}")

    print("-" * 68)
    print("  [1] 추임새·침묵 보존 원문 흐름")
    print("-" * 68)
    preserved = conversation.get("preserved_transcript", "").strip()
    for line in (preserved or "(없음)").splitlines():
        print("  " + line)

    print("-" * 68)
    print("  [2] 말버릇·침묵 맥락 기반 원어민 영어 표현 변환")
    print("-" * 68)
    items = translation.get("translations") or []
    if not items:
        print("  (변환된 발화가 없습니다)")
    for idx, item in enumerate(items, start=1):
        val = item.get("validation") or {}
        badge = "PASS" if val.get("passed", False) else "WARN"
        print(f"  {idx}. [{item.get('utterance_id')}] ({item.get('speaker')}) [{badge}]")
        print(f"     원문 보존 : {item.get('source_preserved', '')}")
        if item.get("habit_context"):
            print(f"     말버릇맥락: {item.get('habit_context')}")
        print(f"     원어민표현: {item.get('native_expression', '')}")
        if item.get("clean_native_expression") and item.get("clean_native_expression") != item.get("native_expression"):
            print(f"     깔끔한표현: {item.get('clean_native_expression')}")
        if item.get("korean_meaning"):
            print(f"     한국어의미: {item.get('korean_meaning')}")
        if item.get("learning_tip"):
            print(f"     학습 팁   : {item.get('learning_tip')}")
        if val.get("warnings"):
            print(f"     검증 참고 : {'; '.join(val['warnings'])}")

    print("-" * 68)
    print("  [3] 학습 피드백 & 요약")
    print("-" * 68)
    if overall.get("habit_summary"):
        print("  말버릇 요약 :", overall["habit_summary"])
    for tip_idx, tip in enumerate(overall.get("learning_feedback") or [], start=1):
        print(f"  피드백 {tip_idx}    : {tip}")
    if overall.get("key_takeaway"):
        print("  핵심 한 줄  :", overall["key_takeaway"])

    print("-" * 68)
    print(
        f"  [4] 환각 방지 검증 : {'PASS' if validation.get('passed') else 'CHECK'} "
        f"(통과 {validation.get('passed_count', 0)}/{validation.get('checked_count', 0)}, "
        f"경고 {validation.get('flagged_count', 0)}, 제외 {validation.get('dropped_count', 0)}, "
        f"보정재시도={validation.get('retry_used', False)})"
    )
    if validation.get("warnings"):
        for w in validation["warnings"][:5]:
            print("    - 참고:", w)
    print("=" * 68)


def run(
    audio_path=None,
    use_demo_if_missing=True,
    force_demo=False,
    whisper_model="base",
    max_seconds=None,
    enable_ai=True,
    ai_model=None,
    output_path=None,
    output_dir=None,
    save_output=True,
    hesitation_threshold_ms=500,
    self_speaker=None,
    confirm_speaker=False,
):
    """
    베타 테스트용 전체 파이프라인 실행 함수입니다.
    confirm_speaker=True 이면 화자가 여럿이고 self_speaker가 없을 때 카드를 만들지 않고
    본인 화자 확인을 기다립니다(card_status.status == "needs_speaker").
    """
    print("")
    print(">>> 말버릇(추임새·침묵) 보존 & 원어민 영어 표현 변환 베타 파이프라인")
    print("")

    path = None if force_demo else find_audio_file(audio_path)
    used_demo = False
    duration_ms = 0
    work_dir = output_dir or OUTPUT_FOLDER

    if path is None:
        if force_demo or use_demo_if_missing:
            silence_list, stt_segments = make_sample_demo_data()
            used_demo = True
            duration_ms = 7500
        else:
            print("[종료] 분석할 음성 파일이 없습니다.")
            return None
    else:
        print("[정보] 분석 대상 파일:", path)
        if max_seconds is not None:
            print(f"[정보] 빠른 베타 검증 모드: 앞 {max_seconds}초 구간만 분석합니다.")

        try:
            import audio_processor
            import stt_engine
        except Exception as e:
            print("[오류] 음성 분석 라이브러리를 불러오지 못했습니다:", e)
            print("[안내] 터미널에서 실행해 주세요: pip install -r requirements.txt")
            if use_demo_if_missing:
                silence_list, stt_segments = make_sample_demo_data()
                used_demo = True
                duration_ms = 7500
            else:
                return None
        else:
            print("")
            print("--- [1/5] 침묵(공백/머뭇거림) 구간 측정 ---")
            silence_list = audio_processor.measure_silence(
                path,
                output_dir=work_dir,
                max_seconds=max_seconds,
                hesitation_threshold_ms=hesitation_threshold_ms,
            )
            duration_ms = audio_processor.get_audio_duration_ms(
                path, output_dir=work_dir, max_seconds=max_seconds
            )

            print("")
            print("--- [2/5] 음성 전사 (OpenAI STT 우선 / 로컬 Whisper fallback, 추임새·비정형 발화 보존) ---")
            stt_segments = stt_engine.transcribe_audio(
                path,
                model_name=whisper_model,
                output_dir=work_dir,
                max_seconds=max_seconds,
                use_openai=enable_ai,
            )

            if len(stt_segments) == 0 and len(silence_list) == 0:
                print("[안내] 분석 결과가 비어 있습니다. 파일 내용이나 형식을 확인해 주세요.")
                if use_demo_if_missing:
                    silence_list, stt_segments = make_sample_demo_data()
                    used_demo = True

    print("")
    print("--- [3/5] 화자 분리 (OpenAI diarization 우선 / 미식별 fallback 포함) ---")
    diarization_result = diarizer.diarize_audio(
        file_path=None if used_demo else path,
        stt_segments=stt_segments,
        output_dir=work_dir,
        max_seconds=max_seconds,
        use_openai=enable_ai,
    )
    stt_with_speakers = diarizer.attach_speakers(stt_segments, diarization_result)
    print(
        f"[정보] 화자 분리 상태: {diarization_result['status']} "
        f"(fallback={diarization_result['fallback_used']})"
    )

    print("")
    print("--- [4/5] 침묵·전사·화자 데이터 통합 및 보존 원문 생성 ---")
    conversation = data_mapper.build_conversation_data(
        silence_list,
        stt_with_speakers,
        diarization_result=diarization_result,
    )

    print("")
    print("--- [5/5] 원어민 영어 표현 변환 & 환각 검증 ---")
    translation_result = habit_translator.translate_habits(
        conversation,
        model=ai_model,
        enable_ai=enable_ai,
    )
    conversation["translation"] = translation_result

    print("")
    print("--- [5+/5] 추천 카드 고르기 (말버릇 기능 구분, 최대 3장) ---")
    card_result = card_selector.select_cards(
        conversation,
        enable_ai=enable_ai,
        self_speaker=self_speaker,
        confirm_speaker=confirm_speaker,
    )
    conversation["cards"] = card_result["cards"]
    conversation["card_status"] = card_result["card_status"]
    print(
        f"[정보] 카드 {len(conversation['cards'])}장 "
        f"(status={conversation['card_status']['status']}, "
        f"excluded={len(conversation['card_status']['excluded'])})"
    )

    conversation["source_audio"] = "(샘플 데모 데이터)" if used_demo else path
    conversation["mode"] = "demo" if used_demo else "real"
    conversation["meta"] = {
        "pipeline_version": "beta-0.1",
        "whisper_model": None if used_demo else whisper_model,
        "max_seconds": max_seconds,
        "duration_ms": duration_ms,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
    }

    if save_output:
        final_output_path = output_path or os.path.join(OUTPUT_FOLDER, OUTPUT_JSON_NAME)
        save_json(conversation, final_output_path)

    print_beta_report(conversation)
    return conversation


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="말버릇(추임새·침묵) 보존 및 원어민 영어 표현 변환 베타 파이프라인"
    )
    parser.add_argument("audio_path", nargs="?", default=None, help="분석할 음성 파일 경로 (생략 시 input/ 자동 탐색)")
    parser.add_argument("--demo", action="store_true", help="음성 없이 샘플 데모 데이터로 실행")
    parser.add_argument("--model", default="base", help="Whisper 모델 이름 (tiny, base, small 등, 기본: base)")
    parser.add_argument("--max-seconds", type=float, default=None, help="긴 음성의 앞 N초만 빠르게 베타 테스트")
    parser.add_argument("--no-ai", action="store_true", help="AI API 호출 없이 오프라인 fallback으로만 실행")
    parser.add_argument("--ai-model", default=None, help="OpenAI 번역 모델 지정 (기본: .env 또는 gpt-4o-mini)")
    parser.add_argument("--output", default=None, help="결과 JSON 저장 경로")
    return parser.parse_args(argv)


if __name__ == "__main__":
    # Windows 콘솔 한글 깨짐 방지
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception:
            pass

    args = parse_args()
    run(
        audio_path=args.audio_path,
        use_demo_if_missing=True,
        force_demo=args.demo,
        whisper_model=args.model,
        max_seconds=args.max_seconds,
        enable_ai=not args.no_ai,
        ai_model=args.ai_model,
        output_path=args.output,
    )

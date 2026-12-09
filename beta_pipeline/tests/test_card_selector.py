"""card_selector 검증 사례. API 키 없이 고정 모델 응답으로 실행합니다.

실행: python -m unittest discover -s beta_pipeline/tests  (저장소 루트에서)
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import card_selector  # noqa: E402


def flow(uid, text, start, end, speaker="SPEAKER_UNKNOWN", hes=None, fillers=None):
    return {
        "utterance_id": uid,
        "speaker": speaker,
        "start_ms": start,
        "end_ms": end,
        "preserved_text": text,
        "raw_text": text,
        "fillers": fillers or [],
        "hesitations_ms": hes or [],
        "disfluencies": [],
    }


def speech(start, end, speaker="SPEAKER_UNKNOWN"):
    return {"type": "speech", "start_ms": start, "end_ms": end, "speaker": speaker, "text": "x"}


def silence(start, end, label="hesitation"):
    return {"type": "silence", "start_ms": start, "end_ms": end, "label": label, "speaker": None}


def card(func, ids, conf="high", native="So, um... I'll try to get it done by tomorrow.",
         clean="I'll try to finish it by tomorrow.", reason="다음 말을 고르며 시간을 버는 순간이에요"):
    return {
        "function": func,
        "confidence": conf,
        "evidence_utterance_ids": ids,
        "habit_text": "그니까",
        "reason_ko": reason,
        "native_expression": native,
        "habit_phrase_en": "So, um",
        "clean_expression": clean,
    }


def fixed(response):
    return lambda system_prompt, user_payload: response


class CardSelectorTest(unittest.TestCase):
    def run_cards(self, conversation, response, **kwargs):
        return card_selector.select_cards(conversation, llm=fixed(response), **kwargs)

    # 앞 문맥 없는 한 줄 (예시 2번)
    def one_line(self):
        return {
            "utterance_flows": [
                flow("utt_01", "음... 그니까 [머뭇거림 800ms] 내일까지 해 보겠습니다", 0, 3900, hes=[800]),
            ],
            "events": [speech(0, 1200), silence(1200, 2000), speech(2000, 3900)],
        }

    def test_one_line_medium_gives_zero_cards(self):
        result = self.run_cards(self.one_line(), {
            "judgments": [{"utterance_id": "utt_01", "habit_text": "그니까", "function": "time_buying",
                           "confidence": "medium", "why": "직전 대화 없음"}],
            "cards": [],
        })
        self.assertEqual(result["cards"], [])
        self.assertEqual(result["card_status"]["status"], "ok")
        self.assertEqual(result["card_status"]["excluded"][0]["reason"], "time_buying, 확신도 medium")

    def test_one_line_high_is_blocked_by_code(self):
        result = self.run_cards(self.one_line(), {"judgments": [], "cards": [card("time_buying", ["utt_01"])]})
        self.assertEqual(result["cards"], [])
        self.assertEqual(result["card_status"]["status"], "ok")
        self.assertEqual(result["card_status"]["excluded"][0]["reason"], "직전 발화 없음")

    def test_previous_utterance_but_no_pause_is_blocked(self):
        conversation = {
            "utterance_flows": [
                flow("utt_01", "언제까지 돼요?", 0, 1200),
                flow("utt_02", "음 그니까 내일까지요", 1250, 2800),
            ],
            "events": [speech(0, 1200), speech(1250, 2800)],
        }
        result = self.run_cards(conversation, {"judgments": [], "cards": [card("time_buying", ["utt_01", "utt_02"])]})
        self.assertEqual(result["cards"], [])
        self.assertEqual(result["card_status"]["excluded"][0]["reason"], "연결된 쉼 없음")

    def test_pause_between_previous_and_target_passes(self):
        conversation = {
            "utterance_flows": [
                flow("utt_01", "언제까지 돼요? [머뭇거림 700ms]", 0, 1900, hes=[700]),
                flow("utt_02", "음... 그니까 내일까지요", 1900, 3400),
            ],
            "events": [speech(0, 1200), silence(1200, 1900), speech(1900, 3400)],
        }
        result = self.run_cards(conversation, {"judgments": [], "cards": [card("time_buying", ["utt_01", "utt_02"])]})
        self.assertEqual(len(result["cards"]), 1)
        self.assertEqual(result["cards"][0]["start_ms"], 0)
        self.assertEqual(result["cards"][0]["end_ms"], 3400)

    def test_mid_sentence_pause_is_not_filtered_by_position(self):
        conversation = {
            "utterance_flows": [
                flow("utt_01", "언제까지 돼요?", 0, 1200),
                flow("utt_02", "내일은 좀 [머뭇거림 700ms] 음 목요일까지요", 1300, 4200, hes=[700]),
            ],
            "events": [speech(0, 1200), speech(1300, 2200), silence(2200, 2900), speech(2900, 4200)],
        }
        response = {"judgments": [], "cards": [card(
            "time_buying", ["utt_02"],
            native="Tomorrow's kind of... um, how about Thursday?", clean="Thursday works better.")]}
        result = self.run_cards(conversation, response)
        self.assertEqual(len(result["cards"]), 1)
        self.assertEqual(result["cards"][0]["start_ms"], 1300)

    def test_reformulating_example_three(self):
        conversation = {
            "utterance_flows": [
                flow("utt_01", "이거 좀 복잡한 것 같아요.", 0, 1800),
                flow("utt_02", "그니까 단계가 너무 많다는 거죠", 1900, 3600),
            ],
            "events": [speech(0, 1800), speech(1900, 3600)],
        }
        response = {"judgments": [], "cards": [card(
            "reformulating", ["utt_01", "utt_02"],
            native="This seems kind of complicated. What I mean is, there are just too many steps.",
            clean="There are too many steps.", reason="앞말을 다시 풀어 설명하는 순간이에요")]}
        result = self.run_cards(conversation, response)
        self.assertEqual(len(result["cards"]), 1)
        c = result["cards"][0]
        self.assertEqual(c["function"], "reformulating")
        self.assertEqual((c["start_ms"], c["end_ms"]), (0, 3600))
        self.assertEqual(c["source_preserved"], "이거 좀 복잡한 것 같아요. 그니까 단계가 너무 많다는 거죠")

    def two_speakers(self):
        return {
            "utterance_flows": [
                flow("utt_01", "언제까지 돼요?", 0, 900, speaker="SPEAKER_A"),
                flow("utt_02", "음... [머뭇거림 700ms] 그니까 내일까지는 될 것 같아요", 1000, 4500,
                     speaker="SPEAKER_B", hes=[700]),
                flow("utt_03", "그럼 좀 미뤄 주실 수 있어요? [머뭇거림 600ms]", 4600, 7000,
                     speaker="SPEAKER_A", hes=[600]),
            ],
            "events": [speech(0, 900, "SPEAKER_A"), speech(1000, 1500, "SPEAKER_B"), silence(1500, 2200),
                       speech(2200, 4500, "SPEAKER_B"), speech(4600, 6400, "SPEAKER_A"), silence(6400, 7000)],
            "diarization": {"status": "success"},
        }

    def test_self_speaker_is_longest_speech_and_other_speaker_is_excluded(self):
        response = {"judgments": [], "cards": [
            card("time_buying", ["utt_01", "utt_02"]),
            card("softening", ["utt_03"], native="Could you maybe push it back a bit?",
                 clean="Can you postpone it?", reason="부탁을 부드럽게 꺼내는 순간이에요"),
        ]}
        result = self.run_cards(self.two_speakers(), response)
        status = result["card_status"]
        self.assertEqual(status["self_speaker"], "SPEAKER_B")
        self.assertEqual(status["self_speaker_rule"], "longest_speech")
        self.assertEqual([c["function"] for c in result["cards"]], ["time_buying"])
        self.assertEqual(status["excluded"][0]["reason"], "본인 화자 발화가 아님")

    def test_requested_self_speaker_wins(self):
        result = self.run_cards(self.two_speakers(), {"judgments": [], "cards": []}, self_speaker="SPEAKER_A")
        self.assertEqual(result["card_status"]["self_speaker"], "SPEAKER_A")

    def test_limits_one_per_function_and_three_cards(self):
        flows = [flow(f"utt_{i:02d}", f"문장 {i} [머뭇거림 600ms]", i * 1000, i * 1000 + 900, hes=[600])
                 for i in range(1, 7)]
        events = []
        for f in flows:
            events += [speech(f["start_ms"], f["end_ms"] - 300), silence(f["end_ms"] - 300, f["end_ms"])]
        conversation = {"utterance_flows": flows, "events": events}
        response = {"judgments": [], "cards": [
            card("time_buying", ["utt_02"]),
            card("time_buying", ["utt_03"]),
            card("reformulating", ["utt_04"]),
            card("softening", ["utt_05"]),
            card("softening", ["utt_06"]),
        ]}
        result = self.run_cards(conversation, response)
        self.assertEqual([c["function"] for c in result["cards"]], ["time_buying", "reformulating", "softening"])
        reasons = [e["reason"] for e in result["card_status"]["excluded"]]
        self.assertEqual(reasons.count("같은 기능의 카드가 이미 있음"), 2)

    def test_bracket_tag_and_invented_number_are_excluded(self):
        conversation = {
            "utterance_flows": [flow("utt_01", "앞 문장", 0, 900),
                                flow("utt_02", "음 [머뭇거림 600ms] 내일까지요", 1000, 2600, hes=[600])],
            "events": [speech(0, 900), speech(1000, 1300), silence(1300, 1900), speech(1900, 2600)],
        }
        bad_tag = card("time_buying", ["utt_02"], native="Um [600ms] by tomorrow.")
        result = self.run_cards(conversation, {"judgments": [], "cards": [bad_tag]})
        self.assertEqual(result["cards"], [])
        bad_number = card("time_buying", ["utt_02"], native="Um, by 5 pm tomorrow.")
        result = self.run_cards(conversation, {"judgments": [], "cards": [bad_number]})
        self.assertEqual(result["cards"], [])

    def test_model_failure_is_error_not_zero_cards(self):
        def broken(system_prompt, user_payload):
            raise RuntimeError("timeout")
        result = card_selector.select_cards(self.one_line(), llm=broken)
        self.assertEqual(result["cards"], [])
        self.assertEqual(result["card_status"]["status"], "error")

    # 상대가 길게 질문하고 본인이 짧게 답하는 녹음 (시나리오 A의 '상대가 더 오래 말하는' 버전)
    def other_speaks_longer(self):
        return {
            "utterance_flows": [
                flow("utt_01", "이번 주 일정이 좀 빡빡한데 보고서 초안은 언제까지 받을 수 있을까요? 금요일 회의 전에 한 번 보고 싶어서요",
                     0, 7000, speaker="SPEAKER_A"),
                flow("utt_02", "음... [머뭇거림 700ms] 그니까 목요일까지요", 7200, 9800,
                     speaker="SPEAKER_B", hes=[700]),
            ],
            "events": [speech(0, 7000, "SPEAKER_A"), speech(7200, 7600, "SPEAKER_B"), silence(7600, 8300),
                       speech(8300, 9800, "SPEAKER_B")],
            "diarization": {"status": "success"},
        }

    def test_multiple_speakers_wait_for_confirmation_without_model_call(self):
        def must_not_call(system_prompt, user_payload):
            raise AssertionError("화자 확인 전에는 모델을 부르지 않아야 함")

        result = card_selector.select_cards(self.other_speaks_longer(), llm=must_not_call, confirm_speaker=True)
        status = result["card_status"]
        self.assertEqual(result["cards"], [])
        self.assertEqual(status["status"], "needs_speaker")
        self.assertIsNone(status["self_speaker"])
        # 가장 오래 말한 화자는 기본 제안일 뿐이다. 여기서는 상대(SPEAKER_A)라서 틀린 제안이다.
        self.assertEqual(status["suggested_speaker"], "SPEAKER_A")
        self.assertEqual([o["speaker"] for o in status["speakers"]], ["SPEAKER_A", "SPEAKER_B"])
        sample_a = status["speakers"][0]
        self.assertEqual(sample_a["sample_start_ms"], 0)
        self.assertEqual(sample_a["sample_end_ms"], card_selector.SAMPLE_MAX_MS)

    def test_reselect_with_confirmed_speaker_from_card_input(self):
        conversation = self.other_speaks_longer()
        payload = card_selector.card_input(conversation)
        reloaded = {"utterance_flows": payload["utterance_flows"], "events": payload["events"],
                    "diarization": payload["diarization"]}
        self.assertEqual(card_selector.known_speakers(reloaded), {"SPEAKER_A", "SPEAKER_B"})
        result = self.run_cards(reloaded, {"judgments": [], "cards": [card("time_buying", ["utt_02"])]},
                                self_speaker="SPEAKER_B", confirm_speaker=True)
        status = result["card_status"]
        self.assertEqual(status["status"], "ok")
        self.assertEqual(status["self_speaker"], "SPEAKER_B")
        self.assertEqual(status["self_speaker_rule"], "requested")
        self.assertEqual(len(result["cards"]), 1)
        self.assertEqual(result["cards"][0]["speaker_id"], "SPEAKER_B")
        self.assertEqual(result["cards"][0]["start_ms"], 7200)

    def test_single_speaker_does_not_wait_for_confirmation(self):
        result = self.run_cards(self.one_line(), {"judgments": [], "cards": []}, confirm_speaker=True)
        self.assertEqual(result["card_status"]["status"], "ok")
        self.assertEqual(result["card_status"]["speakers"], [])

    def test_no_api_key_is_skipped(self):
        saved = os.environ.pop("OPENAI_API_KEY", None)
        try:
            original = card_selector.habit_translator.load_api_config
            card_selector.habit_translator.load_api_config = lambda *a, **k: ("", "x")
            result = card_selector.select_cards(self.one_line())
        finally:
            card_selector.habit_translator.load_api_config = original
            if saved is not None:
                os.environ["OPENAI_API_KEY"] = saved
        self.assertEqual(result["card_status"]["status"], "skipped")


if __name__ == "__main__":
    unittest.main()

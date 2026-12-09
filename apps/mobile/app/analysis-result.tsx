import { router, Stack, useLocalSearchParams, type Href } from "expo-router";
import { useEffect, useMemo, useState } from "react";
import { ActivityIndicator, Pressable, ScrollView, StyleSheet } from "react-native";

import { RecommendationCard } from "@/components/RecommendationCard";
import { SpeakerPicker } from "@/components/SpeakerPicker";
import { Text, View } from "@/components/Themed";
import {
  getAnalysisResult,
  loadAnalysisHistoryItem,
  loadAnalysisResult,
  updateAnalysisResult,
} from "@/lib/analysisStore";
import { parseSpeechAnalysisResponse, selectCardsForSpeaker } from "@/lib/services/speechApi";
import type { CardStatus, SpeechAnalysisResponse, SpeechEvent } from "@/lib/types/speechAnalysis";

/** 진행자가 '화자 구분이 맞지 않음'으로 기록한 상태. 카드 없이 전체 분석을 보여줍니다. */
function speakerFailedStatus(previous: CardStatus): CardStatus {
  return {
    ...previous,
    status: "speaker_failed",
    reason: "화자 확인 실패",
    self_speaker: null,
    self_speaker_rule: "marked_by_facilitator",
    excluded: [],
  };
}

/** 본인 화자를 다시 고르도록 되돌립니다. 기본 제안은 가장 오래 말한 화자입니다. */
function needsSpeakerStatus(previous: CardStatus): CardStatus {
  return {
    ...previous,
    status: "needs_speaker",
    reason: "본인 화자를 다시 고르는 중",
    self_speaker: null,
    self_speaker_rule: "awaiting_confirmation",
    suggested_speaker: previous.speakers[0]?.speaker ?? null,
    excluded: [],
  };
}

function parsePayload(raw: string | string[] | undefined): SpeechAnalysisResponse | null {
  const serialized = Array.isArray(raw) ? raw[0] : raw;
  if (!serialized) return null;

  try {
    return parseSpeechAnalysisResponse(JSON.parse(serialized));
  } catch {
    return null;
  }
}

function displaySpeaker(speakerId: string) {
  const normalized = speakerId.trim().toUpperCase();
  if (normalized === "SPEAKER_UNKNOWN" || normalized === "UNKNOWN") {
    return "화자 1";
  }
  const letterMatch = normalized.match(/^SPEAKER[_\s-]*([A-Z])$/);
  if (letterMatch?.[1]) {
    return `화자 ${letterMatch[1]}`;
  }
  return speakerId;
}

function speakerAccent(speakerId: string) {
  const normalized = speakerId.trim().toUpperCase();
  if (normalized.endsWith("_B") || normalized === "B") {
    return { bg: "#EBF2FF", text: "#1F56B3", bar: "#2F6FD6" };
  }
  if (normalized.endsWith("_C") || normalized === "C") {
    return { bg: "#F3EBFF", text: "#6B3FA0", bar: "#7E52B5" };
  }
  if (normalized.endsWith("_D") || normalized === "D") {
    return { bg: "#FFF1E6", text: "#B25517", bar: "#D96B27" };
  }
  return { bg: "#E6F5F0", text: "#0E7C66", bar: "#0E7C66" };
}

function UtteranceCard({ event }: { event: SpeechEvent }) {
  const suggestion = event.target_language_suggestion ?? null;
  const hasSuggestion = Boolean(suggestion?.expression);
  const accent = speakerAccent(event.speaker_id);

  return (
    <View style={styles.speechCard}>
      <View style={styles.speechHeader}>
        <View style={[styles.speakerPill, { backgroundColor: accent.bg }]}>
          <Text style={[styles.speakerPillText, { color: accent.text }]}>
            {displaySpeaker(event.speaker_id)}
          </Text>
        </View>
      </View>

      <Text style={styles.speechText}>{event.raw_text || "(내용 없음)"}</Text>

      {hasSuggestion ? (
        <View style={styles.expressionBox}>
          <Text style={styles.expressionLabel}>원어민 표현</Text>
          <Text style={styles.expressionText}>{suggestion?.expression}</Text>

          {suggestion?.clean_expression &&
          suggestion.clean_expression !== suggestion.expression ? (
            <View style={styles.subBlock}>
              <Text style={styles.guidanceTitle}>더 깔끔한 표현</Text>
              <Text style={styles.guidanceText}>{suggestion.clean_expression}</Text>
            </View>
          ) : null}

          {suggestion?.korean_meaning ? (
            <View style={styles.subBlock}>
              <Text style={styles.guidanceTitle}>뜻</Text>
              <Text style={styles.guidanceText}>{suggestion.korean_meaning}</Text>
            </View>
          ) : null}

          {suggestion?.coaching_tip ? (
            <View style={styles.subBlock}>
              <Text style={styles.guidanceTitle}>회화 팁</Text>
              <Text style={styles.guidanceText}>{suggestion.coaching_tip}</Text>
            </View>
          ) : null}
        </View>
      ) : null}
    </View>
  );
}

function CardsSection({
  result,
  historyId,
  audioUri,
  onResultChange,
}: {
  result: SpeechAnalysisResponse;
  historyId?: string;
  audioUri?: string;
  onResultChange: (update: (current: SpeechAnalysisResponse) => SpeechAnalysisResponse) => Promise<void>;
}) {
  const cards = result.cards ?? [];
  const status = result.card_status;
  if (!status) return null;

  const markSpeakerFailed = () =>
    onResultChange((current) => ({
      ...current,
      cards: [],
      card_status: speakerFailedStatus(current.card_status ?? status),
    }));
  const chooseSpeakerAgain = () =>
    onResultChange((current) => ({
      ...current,
      cards: [],
      card_status: needsSpeakerStatus(current.card_status ?? status),
    }));

  if (status.status === "needs_speaker") {
    return (
      <SpeakerPicker
        key={status.suggested_speaker ?? "none"}
        status={status}
        audioUri={audioUri}
        onPick={async (speaker) => {
          if (!result.card_input) {
            throw new Error("이 기록에는 카드 입력이 없어 다시 고를 수 없어요. 다시 분석해 주세요.");
          }
          const selection = await selectCardsForSpeaker(result.card_input, speaker);
          await onResultChange((current) => ({
            ...current,
            cards: selection.cards,
            card_status: selection.card_status,
          }));
        }}
        onMarkFailed={markSpeakerFailed}
      />
    );
  }

  if (status.status === "speaker_failed") {
    return (
      <View style={styles.card}>
        <Text style={styles.sectionTitle}>화자를 확인하지 못해 카드를 만들지 않았어요</Text>
        <Text style={styles.bodyText}>
          이 녹음은 '화자 확인 실패'로 기록돼요. 아래 전체 분석은 볼 수 있어요.
        </Text>
        {status.speakers.length > 1 ? (
          <Pressable accessibilityRole="button" onPress={chooseSpeakerAgain} style={styles.secondaryButton}>
            <Text style={styles.secondaryButtonText}>본인 화자 다시 고르기</Text>
          </Pressable>
        ) : null}
      </View>
    );
  }

  // 카드가 나온 뒤에도 진행자가 화자 선택을 고치거나 실패로 기록할 수 있게 합니다.
  const speakerFooter =
    status.status === "ok" ? (
      status.speakers.length > 1 ? (
        <Pressable accessibilityRole="button" onPress={chooseSpeakerAgain}>
          <Text style={styles.metaText}>본인 화자를 잘못 골랐나요? 다시 고르기</Text>
        </Pressable>
      ) : (
        <Pressable accessibilityRole="button" onPress={markSpeakerFailed}>
          <Text style={styles.metaText}>
            두 사람이 말한 녹음인데 화자가 하나로 나왔나요? 화자 확인 실패로 기록
          </Text>
        </Pressable>
      )
    ) : null;

  if (status.status !== "ok") {
    // 카드 생성 실패/생략: '카드 0장'과 다른 문구로 보여줍니다.
    return (
      <View style={styles.card}>
        <Text style={styles.sectionTitle}>추천 카드를 만들지 못했어요</Text>
        <Text style={styles.bodyText}>
          분석은 끝났지만 추천 카드 단계가 {status.status === "error" ? "실패했어요" : "실행되지 않았어요"}.
          아래 전체 분석은 볼 수 있어요.
        </Text>
        {status.reason ? <Text style={styles.metaText}>사유: {status.reason}</Text> : null}
      </View>
    );
  }

  if (cards.length === 0) {
    // 카드 0장은 정상 결과입니다. 오류 색을 쓰지 않습니다.
    return (
      <View style={styles.card}>
        <Text style={styles.sectionTitle}>이번 녹음에서는 카드가 없어요</Text>
        <Text style={styles.bodyText}>
          이번 녹음에서는 카드로 만들 만큼 뚜렷한 순간을 찾지 못했어요.
        </Text>
        <Pressable
          accessibilityRole="button"
          onPress={() => router.push("/capture" as Href)}
          style={styles.secondaryButton}
        >
          <Text style={styles.secondaryButtonText}>다른 녹음으로 해보기</Text>
        </Pressable>
        {speakerFooter}
      </View>
    );
  }

  return (
    <View style={styles.cardsGroup}>
      <Text style={styles.sectionTitle}>내 말버릇, 영어로는 이렇게</Text>
      {cards.map((card) => (
        <RecommendationCard
          key={card.card_id}
          card={card}
          audioUri={audioUri}
          onPractice={() => {
            if (!historyId) return;
            router.push(
              `/practice?historyId=${encodeURIComponent(historyId)}&cardId=${encodeURIComponent(card.card_id)}` as Href,
            );
          }}
        />
      ))}
      {speakerFooter}
    </View>
  );
}

export default function AnalysisResultScreen() {
  const { payload, token } = useLocalSearchParams<{ payload?: string; token?: string }>();
  const tokenValue = Array.isArray(token) ? token[0] : token;
  const syncResult = useMemo(() => {
    if (tokenValue) {
      const fromStore = getAnalysisResult(tokenValue);
      if (fromStore) return fromStore;
    }

    return parsePayload(payload);
  }, [payload, tokenValue]);

  const [storedResult, setStoredResult] = useState<SpeechAnalysisResponse | null>(null);
  const [loadingStored, setLoadingStored] = useState(false);

  useEffect(() => {
    if (syncResult || !tokenValue) {
      setStoredResult(null);
      setLoadingStored(false);
      return;
    }

    let active = true;
    setLoadingStored(true);
    loadAnalysisResult(tokenValue)
      .then((loaded) => {
        if (active) setStoredResult(loaded);
      })
      .finally(() => {
        if (active) setLoadingStored(false);
      });

    return () => {
      active = false;
    };
  }, [syncResult, tokenValue]);

  const [updatedResult, setUpdatedResult] = useState<SpeechAnalysisResponse | null>(null);
  const result = updatedResult ?? syncResult ?? storedResult;

  useEffect(() => {
    setUpdatedResult(null);
  }, [tokenValue]);

  async function changeResult(update: (current: SpeechAnalysisResponse) => SpeechAnalysisResponse) {
    if (!result) return;
    const saved = tokenValue ? await updateAnalysisResult(tokenValue, update) : null;
    setUpdatedResult(saved ?? update(result));
  }
  const [audioUri, setAudioUri] = useState<string | undefined>(undefined);
  const [showFullAnalysis, setShowFullAnalysis] = useState(false);

  useEffect(() => {
    if (!tokenValue) return;
    let active = true;
    loadAnalysisHistoryItem(tokenValue).then((item) => {
      if (active) setAudioUri(item?.audioUri);
    });
    return () => {
      active = false;
    };
  }, [tokenValue]);

  // 카드 단계가 있는 새 결과만 전체 분석을 접습니다. 예전 기록은 지금 화면 그대로입니다.
  const hasCardStage = Boolean(result?.card_status);
  // 화자 확인 실패면 카드 없이 전체 분석을 바로 보여줍니다.
  const fullAnalysisVisible =
    !hasCardStage || showFullAnalysis || result?.card_status?.status === "speaker_failed";
  const speechEvents = useMemo(
    () => (result ? result.events.filter((event) => event.event_type !== "pause") : []),
    [result],
  );

  return (
    <ScrollView contentContainerStyle={styles.content}>
      <Stack.Screen options={{ title: "분석 결과" }} />
      {loadingStored ? (
        <View style={styles.card}>
          <ActivityIndicator color="#0E7C66" />
          <Text style={styles.bodyText}>저장된 분석 기록을 불러오는 중입니다...</Text>
        </View>
      ) : result == null ? (
        <View style={styles.card}>
          <Text style={styles.sectionTitle}>분석 결과를 불러올 수 없습니다.</Text>
          <Text style={styles.bodyText}>저장된 기록을 다시 선택해 주세요.</Text>
        </View>
      ) : (
        <>
          <CardsSection
            result={result}
            historyId={tokenValue}
            audioUri={audioUri}
            onResultChange={changeResult}
          />

          {hasCardStage && result.card_status?.status !== "speaker_failed" ? (
            <Pressable
              accessibilityRole="button"
              onPress={() => setShowFullAnalysis((value) => !value)}
              style={styles.secondaryButton}
            >
              <Text style={styles.secondaryButtonText}>
                {showFullAnalysis ? "전체 분석 접기" : "전체 분석 보기"}
              </Text>
            </Pressable>
          ) : null}

          {fullAnalysisVisible ? (
          <>
          <View style={styles.card}>
            <Text style={styles.sectionTitle}>회화 팁</Text>
            {result.translation_status.fallback_reason ? (
              <Text style={styles.error}>{result.translation_status.fallback_reason}</Text>
            ) : null}

            {result.learning_feedback.top_fillers.length > 0 ? (
              <View style={styles.tipGroup}>
                <Text style={styles.label}>자주 쓴 말버릇 → 영어 표현</Text>
                {result.learning_feedback.top_fillers.map((item) => (
                  <Text key={item.source_habit} style={styles.tipText}>
                    • “{item.source_habit}” ({item.count}회) → {item.english_equivalent}
                  </Text>
                ))}
              </View>
            ) : null}

            <View style={styles.tipGroup}>
              {result.learning_feedback.english_conversation_tips.map((tip) => (
                <Text key={tip} style={styles.tipText}>
                  • {tip}
                </Text>
              ))}
            </View>
          </View>

          {result.speaker_stats.length > 0 ? (
            <View style={styles.card}>
              <Text style={styles.sectionTitle}>
                화자 구분 ({result.speaker_stats.length}명)
              </Text>
              {result.speaker_stats.map((speaker) => {
                const accent = speakerAccent(speaker.speaker_id);
                return (
                  <View key={speaker.speaker_id} style={styles.speakerStat}>
                    <View style={styles.speakerStatHeader}>
                      <Text style={[styles.speakerName, { color: accent.text }]}>
                        {displaySpeaker(speaker.speaker_id)}
                      </Text>
                      <Text style={styles.speakerRatio}>
                        {(speaker.occupancy_ratio * 100).toFixed(0)}%
                      </Text>
                    </View>
                    <View style={styles.statTrack}>
                      <View
                        style={[
                          styles.statFill,
                          {
                            backgroundColor: accent.bar,
                            width: `${Math.min(speaker.occupancy_ratio * 100, 100)}%`,
                          },
                        ]}
                      />
                    </View>
                  </View>
                );
              })}
            </View>
          ) : null}

          <View style={styles.card}>
            <Text style={styles.sectionTitle}>대화별 원어민 표현</Text>
            <View style={styles.timeline}>
              {speechEvents.length === 0 ? (
                <Text style={styles.bodyText}>인식된 발화가 없습니다.</Text>
              ) : (
                speechEvents.map((event, index) => (
                  <UtteranceCard
                    key={`${event.speaker_id}-${event.start_ms}-${index}`}
                    event={event}
                  />
                ))
              )}
            </View>
          </View>
          </>
          ) : null}
        </>
      )}
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  cardsGroup: {
    gap: 12,
    backgroundColor: "transparent",
  },
  metaText: {
    fontSize: 13,
    opacity: 0.6,
  },
  secondaryButton: {
    borderRadius: 12,
    paddingVertical: 12,
    alignItems: "center",
    borderWidth: 1,
    borderColor: "#C9D5D0",
  },
  secondaryButtonText: {
    fontWeight: "700",
    fontSize: 15,
  },
  content: {
    padding: 20,
    gap: 14,
  },
  card: {
    borderRadius: 16,
    padding: 16,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: "#C9D5D0",
    gap: 10,
  },
  sectionTitle: {
    fontSize: 19,
    fontWeight: "700",
  },
  label: {
    fontSize: 14,
    fontWeight: "700",
    marginBottom: 4,
  },
  bodyText: {
    opacity: 0.8,
    lineHeight: 21,
  },
  error: {
    color: "#9B3A3A",
    lineHeight: 20,
  },
  tipGroup: {
    gap: 6,
    backgroundColor: "transparent",
  },
  tipText: {
    fontSize: 15,
    lineHeight: 22,
    opacity: 0.85,
  },
  speakerStat: {
    gap: 6,
    paddingVertical: 4,
    backgroundColor: "transparent",
  },
  speakerStatHeader: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
    backgroundColor: "transparent",
  },
  speakerName: {
    fontWeight: "700",
    fontSize: 15,
  },
  speakerRatio: {
    opacity: 0.7,
    fontSize: 13,
    fontWeight: "600",
  },
  statTrack: {
    height: 10,
    borderRadius: 999,
    backgroundColor: "#DCE7E2",
    overflow: "hidden",
  },
  statFill: {
    height: "100%",
    borderRadius: 999,
  },
  timeline: {
    gap: 12,
    backgroundColor: "transparent",
  },
  speechCard: {
    borderRadius: 14,
    padding: 14,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: "#C9D5D0",
    gap: 10,
  },
  speechHeader: {
    flexDirection: "row",
    alignItems: "center",
    backgroundColor: "transparent",
  },
  speakerPill: {
    paddingHorizontal: 10,
    paddingVertical: 4,
    borderRadius: 999,
  },
  speakerPillText: {
    fontWeight: "700",
    fontSize: 13,
  },
  speechText: {
    fontSize: 16,
    lineHeight: 23,
  },
  expressionBox: {
    borderRadius: 12,
    padding: 13,
    backgroundColor: "#F2F8F5",
    gap: 6,
  },
  expressionLabel: {
    fontSize: 12,
    fontWeight: "700",
    color: "#0E7C66",
  },
  expressionText: {
    fontSize: 16,
    lineHeight: 23,
    fontWeight: "700",
    color: "#0B5E42",
  },
  subBlock: {
    marginTop: 4,
    gap: 2,
    backgroundColor: "transparent",
  },
  guidanceTitle: {
    fontWeight: "600",
    fontSize: 12,
    opacity: 0.65,
  },
  guidanceText: {
    fontSize: 14,
    opacity: 0.85,
    lineHeight: 20,
  },
});

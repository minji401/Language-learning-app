import { useAudioPlayer, useAudioPlayerStatus } from "expo-audio";
import { useEffect, useState } from "react";
import { Pressable, StyleSheet } from "react-native";

import { Text, View } from "@/components/Themed";
import type { HabitFunction, RecommendationCard as Card } from "@/lib/types/speechAnalysis";

export const FUNCTION_LABEL: Record<HabitFunction, string> = {
  time_buying: "시간 벌기",
  reformulating: "다시 설명하기",
  softening: "완곡하게 말하기",
};

export function formatClock(ms: number) {
  const totalSeconds = Math.max(0, Math.floor(ms / 1000));
  const minutes = Math.floor(totalSeconds / 60);
  const seconds = totalSeconds % 60;
  return `${String(minutes).padStart(2, "0")}:${String(seconds).padStart(2, "0")}`;
}

export function EvidencePlayer({
  uri,
  startMs,
  endMs,
  label = "▶ 내 말 듣기",
}: {
  uri: string;
  startMs: number;
  endMs: number;
  label?: string;
}) {
  const player = useAudioPlayer({ uri });
  const status = useAudioPlayerStatus(player);
  const [segmentActive, setSegmentActive] = useState(false);

  useEffect(() => {
    if (!segmentActive) return;
    if (status.currentTime * 1000 >= endMs || (!status.playing && status.didJustFinish)) {
      player.pause();
      setSegmentActive(false);
    }
  }, [status.currentTime, status.playing, status.didJustFinish, segmentActive, endMs, player]);

  async function toggle() {
    if (segmentActive) {
      player.pause();
      setSegmentActive(false);
      return;
    }
    await player.seekTo(startMs / 1000);
    player.play();
    setSegmentActive(true);
  }

  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={segmentActive ? "근거 구간 멈추기" : "근거 구간 듣기"}
      onPress={toggle}
      style={styles.playButton}
    >
      <Text style={styles.playButtonText}>{segmentActive ? "■ 멈추기" : label}</Text>
    </Pressable>
  );
}

export function RecommendationCard({
  card,
  audioUri,
  onPractice,
}: {
  card: Card;
  audioUri?: string;
  onPractice: () => void;
}) {
  const [showClean, setShowClean] = useState(false);

  return (
    <View style={styles.card}>
      {/* 1. 근거 구간 */}
      <View style={styles.evidenceRow}>
        <View style={styles.evidenceTextBlock}>
          <Text style={styles.evidenceLabel}>
            {formatClock(card.start_ms)} · “{card.habit_text || "…"}”
          </Text>
          <Text style={styles.sourceText}>{card.source_preserved}</Text>
        </View>
        {audioUri ? (
          <EvidencePlayer uri={audioUri} startMs={card.start_ms} endMs={card.end_ms} />
        ) : null}
      </View>

      {/* 2. 이유 한 줄 */}
      <View style={styles.reasonBox}>
        <Text style={styles.functionTag}>{FUNCTION_LABEL[card.function]}</Text>
        <Text style={styles.reasonText}>{card.reason_ko}</Text>
      </View>

      {/* 3. 추천 표현 */}
      <View style={styles.expressionBlock}>
        <Text style={styles.expressionLabel}>이럴 때 영어로는</Text>
        <Text style={styles.expressionText}>{card.native_expression}</Text>
        {card.clean_expression && card.clean_expression !== card.native_expression ? (
          <Pressable onPress={() => setShowClean((value) => !value)}>
            <Text style={styles.cleanToggle}>
              {showClean ? "깔끔한 버전 접기" : "깔끔한 버전 보기"}
            </Text>
          </Pressable>
        ) : null}
        {showClean ? <Text style={styles.cleanText}>{card.clean_expression}</Text> : null}
      </View>

      {/* 4. 지금 말해보기 */}
      <Pressable accessibilityRole="button" onPress={onPractice} style={styles.practiceButton}>
        <Text style={styles.practiceButtonText}>지금 말해보기</Text>
      </Pressable>
    </View>
  );
}

const styles = StyleSheet.create({
  card: {
    borderRadius: 16,
    padding: 16,
    borderWidth: 1,
    borderColor: "#0E7C66",
    gap: 14,
  },
  evidenceRow: {
    flexDirection: "row",
    alignItems: "flex-start",
    gap: 10,
    backgroundColor: "transparent",
  },
  evidenceTextBlock: {
    flex: 1,
    gap: 4,
    backgroundColor: "transparent",
  },
  evidenceLabel: {
    fontSize: 13,
    fontWeight: "700",
    opacity: 0.7,
  },
  sourceText: {
    fontSize: 16,
    lineHeight: 23,
  },
  playButton: {
    paddingHorizontal: 12,
    paddingVertical: 8,
    borderRadius: 999,
    borderWidth: 1,
    borderColor: "#0E7C66",
  },
  playButtonText: {
    color: "#0E7C66",
    fontWeight: "700",
    fontSize: 13,
  },
  reasonBox: {
    gap: 4,
    backgroundColor: "transparent",
  },
  functionTag: {
    alignSelf: "flex-start",
    fontSize: 12,
    fontWeight: "700",
    color: "#0E7C66",
    backgroundColor: "#E6F5F0",
    paddingHorizontal: 8,
    paddingVertical: 3,
    borderRadius: 999,
    overflow: "hidden",
  },
  reasonText: {
    fontSize: 15,
    lineHeight: 22,
  },
  expressionBlock: {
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
    fontSize: 18,
    lineHeight: 26,
    fontWeight: "700",
    color: "#0B5E42",
  },
  cleanToggle: {
    fontSize: 13,
    fontWeight: "600",
    color: "#0E7C66",
    marginTop: 4,
  },
  cleanText: {
    fontSize: 15,
    lineHeight: 22,
    color: "#333",
  },
  practiceButton: {
    backgroundColor: "#0E7C66",
    borderRadius: 12,
    paddingVertical: 14,
    alignItems: "center",
  },
  practiceButtonText: {
    color: "#FFFFFF",
    fontWeight: "700",
    fontSize: 16,
  },
});

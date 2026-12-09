import { router, useFocusEffect, type Href } from "expo-router";
import { useCallback, useState } from "react";
import { Alert, Pressable, ScrollView, StyleSheet } from "react-native";

import { AudioCapture } from "@/components/AudioCapture";
import { Text, View } from "@/components/Themed";
import {
  deleteAnalysisHistory,
  listAnalysisHistory,
  type AnalysisHistoryItem,
} from "@/lib/analysisStore";

function formatTimestamp(iso: string) {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  const month = date.getMonth() + 1;
  const day = date.getDate();
  const hh = String(date.getHours()).padStart(2, "0");
  const mm = String(date.getMinutes()).padStart(2, "0");
  return `${month}/${day} ${hh}:${mm}`;
}

function countSuggestions(item: AnalysisHistoryItem) {
  return item.result.events.filter((event) => Boolean(event.target_language_suggestion?.expression))
    .length;
}

function previewSpeech(item: AnalysisHistoryItem) {
  const lines = item.result.events
    .filter((event) => event.event_type !== "pause" && event.raw_text.trim().length > 0)
    .map((event) => event.raw_text.trim());
  return lines.join(" ") || item.result.preserved_transcript;
}

export default function HomeScreen() {
  const [history, setHistory] = useState<AnalysisHistoryItem[]>([]);

  const reload = useCallback(() => {
    listAnalysisHistory()
      .then(setHistory)
      .catch(() => undefined);
  }, []);

  useFocusEffect(reload);

  function confirmDelete(item: AnalysisHistoryItem) {
    Alert.alert("분석 기록 삭제", `"${item.title}" 기록을 삭제할까요?`, [
      { text: "취소", style: "cancel" },
      {
        text: "삭제",
        style: "destructive",
        onPress: () => {
          deleteAnalysisHistory(item.id)
            .then(setHistory)
            .catch(() => undefined);
        },
      },
    ]);
  }

  return (
    <ScrollView contentContainerStyle={styles.content}>
      <Text style={styles.kicker}>Contextual Echo</Text>
      <Text style={styles.lead}>
        대화를 녹음하거나 음성 파일을 올리면 화자별로 정리해 자연스러운 원어민 영어 표현과 회화
        팁을 만들어 줍니다.
      </Text>

      <View style={styles.captureSection}>
        <AudioCapture mode="analysis" onComplete={reload} />
      </View>

      <View style={styles.sectionHeader}>
        <Text style={styles.section}>최근 분석 기록</Text>
        <Text style={styles.sectionCount}>{history.length}건</Text>
      </View>

      {history.length === 0 ? (
        <View style={styles.emptyCard}>
          <Text style={styles.emptyTitle}>아직 분석 기록이 없습니다</Text>
          <Text style={styles.emptyBody}>
            위에서 바로 녹음하거나 음성 파일을 올리면 분석 결과가 여기에 자동으로 저장됩니다.
          </Text>
        </View>
      ) : (
        history.map((item) => {
          const suggestionCount = countSuggestions(item);
          return (
            <Pressable
              key={item.id}
              style={styles.card}
              onPress={() =>
                router.push((`/analysis-result?token=${encodeURIComponent(item.id)}` as Href))
              }>
              <View style={styles.cardTop}>
                <View style={styles.cardTitleWrap}>
                  <Text style={styles.cardTitle} numberOfLines={1}>
                    {item.title}
                  </Text>
                  <Text style={styles.cardMeta}>
                    {item.source === "record" ? "녹음" : "파일"} · {formatTimestamp(item.createdAt)}
                  </Text>
                </View>
                <Pressable
                  hitSlop={10}
                  onPress={(event) => {
                    event.stopPropagation();
                    confirmDelete(item);
                  }}>
                  <Text style={styles.deleteText}>삭제</Text>
                </Pressable>
              </View>

              <Text style={styles.previewText} numberOfLines={2}>
                {previewSpeech(item)}
              </Text>

              <View style={styles.badgeRow}>
                <View style={styles.pill}>
                  <Text style={styles.pillText}>
                    화자 {Math.max(1, item.result.speaker_stats.length)}명
                  </Text>
                </View>
                <View style={[styles.pill, styles.pillAccent]}>
                  <Text style={styles.pillAccentText}>원어민 표현 {suggestionCount}개</Text>
                </View>
              </View>
            </Pressable>
          );
        })
      )}
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  content: {
    padding: 20,
    gap: 14,
  },
  kicker: {
    fontSize: 28,
    fontWeight: "700",
  },
  lead: {
    fontSize: 15,
    lineHeight: 22,
    opacity: 0.75,
  },
  captureSection: {
    marginTop: 4,
    backgroundColor: "transparent",
  },
  sectionHeader: {
    marginTop: 14,
    flexDirection: "row",
    alignItems: "baseline",
    justifyContent: "space-between",
    backgroundColor: "transparent",
  },
  section: {
    fontSize: 18,
    fontWeight: "700",
  },
  sectionCount: {
    fontSize: 13,
    opacity: 0.6,
  },
  emptyCard: {
    borderRadius: 16,
    padding: 18,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: "#C9D5D0",
    gap: 6,
  },
  emptyTitle: {
    fontSize: 15,
    fontWeight: "600",
  },
  emptyBody: {
    fontSize: 14,
    lineHeight: 20,
    opacity: 0.7,
  },
  card: {
    borderRadius: 16,
    padding: 16,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: "#C9D5D0",
    gap: 10,
  },
  cardTop: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "flex-start",
    gap: 12,
    backgroundColor: "transparent",
  },
  cardTitleWrap: {
    flex: 1,
    gap: 3,
    backgroundColor: "transparent",
  },
  cardTitle: {
    fontSize: 16,
    fontWeight: "700",
  },
  cardMeta: {
    fontSize: 12,
    opacity: 0.65,
  },
  deleteText: {
    fontSize: 12,
    color: "#9B3A3A",
    fontWeight: "600",
  },
  previewText: {
    fontSize: 14,
    lineHeight: 20,
    opacity: 0.85,
  },
  badgeRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: 8,
    backgroundColor: "transparent",
  },
  pill: {
    paddingHorizontal: 10,
    paddingVertical: 5,
    borderRadius: 999,
    backgroundColor: "#EEF3F1",
  },
  pillText: {
    fontSize: 12,
    fontWeight: "600",
    color: "#38524A",
  },
  pillAccent: {
    backgroundColor: "#E6F7EE",
  },
  pillAccentText: {
    fontSize: 12,
    fontWeight: "600",
    color: "#0B7A43",
  },
});

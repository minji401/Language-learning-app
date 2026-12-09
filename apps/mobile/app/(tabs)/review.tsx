import { router, useFocusEffect, type Href } from "expo-router";
import { useCallback, useState } from "react";
import { ActivityIndicator, Pressable, ScrollView, StyleSheet } from "react-native";

import { Text, View } from "@/components/Themed";
import { listPracticeExpressions, type PracticeExpression } from "@/lib/analysisStore";

export default function NotebookScreen() {
  const [expressions, setExpressions] = useState<PracticeExpression[]>([]);
  const [loading, setLoading] = useState(true);
  const [currentIndex, setCurrentIndex] = useState(0);
  const [revealed, setRevealed] = useState(false);

  const reload = useCallback(() => {
    setLoading(true);
    listPracticeExpressions()
      .then((items) => {
        setExpressions(items);
        setCurrentIndex(0);
        setRevealed(false);
      })
      .finally(() => setLoading(false));
  }, []);

  useFocusEffect(reload);

  const activeCard = expressions[currentIndex] ?? null;

  function moveCard(delta: number) {
    if (expressions.length === 0) return;
    setCurrentIndex((prev) => (prev + delta + expressions.length) % expressions.length);
    setRevealed(false);
  }

  return (
    <ScrollView contentContainerStyle={styles.content}>
      <Text style={styles.title}>연습장</Text>
      <Text style={styles.lead}>
        홈에서 분석한 말버릇·원어민 영어 표현이 자동으로 모여 복습할 수 있습니다.
      </Text>

      {loading ? <ActivityIndicator color="#0E7C66" /> : null}

      {!loading && expressions.length === 0 ? (
        <View style={styles.emptyCard}>
          <Text style={styles.emptyTitle}>아직 연습할 표현이 없습니다</Text>
          <Text style={styles.emptyBody}>
            Home 탭에서 음성을 녹음하거나 파일을 분석하면 원어민 표현 카드가 자동으로 쌓입니다.
          </Text>
        </View>
      ) : null}

      {activeCard ? (
        <View style={styles.practice}>
          <Text style={styles.section}>
            플래시카드 연습 · {currentIndex + 1} / {expressions.length}
          </Text>
          <Pressable style={styles.card} onPress={() => setRevealed((value) => !value)}>
            <Text style={styles.prompt}>
              {revealed ? activeCard.koreanMeaning : activeCard.expression}
            </Text>
            {revealed && activeCard.cleanExpression && activeCard.cleanExpression !== activeCard.expression ? (
              <Text style={styles.cleanSub}>Clean: {activeCard.cleanExpression}</Text>
            ) : null}
            <Text style={styles.hint}>
              {revealed ? "영어 표현을 보려면 다시 누르세요" : "한국어 뜻과 원문을 보려면 누르세요"}
            </Text>
          </Pressable>
          <View style={styles.navRow}>
            <Pressable style={styles.navButtonSecondary} onPress={() => moveCard(-1)}>
              <Text style={styles.navSecondaryLabel}>이전 카드</Text>
            </Pressable>
            <Pressable style={styles.navButtonPrimary} onPress={() => moveCard(1)}>
              <Text style={styles.navPrimaryLabel}>다음 카드</Text>
            </Pressable>
          </View>
        </View>
      ) : null}

      {expressions.length > 0 ? <Text style={styles.section}>저장된 표현 목록</Text> : null}
      {expressions.map((item) => (
        <Pressable
          key={item.id}
          style={styles.item}
          onPress={() =>
            router.push((`/analysis-result?token=${encodeURIComponent(item.historyId)}` as Href))
          }>
          <Text style={styles.expression}>{item.expression}</Text>
          <Text style={styles.meaning}>{item.koreanMeaning}</Text>
          {item.coachingTip ? <Text style={styles.tip}>팁: {item.coachingTip}</Text> : null}
        </Pressable>
      ))}
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  content: {
    padding: 20,
    gap: 12,
  },
  title: {
    fontSize: 28,
    fontWeight: "700",
  },
  lead: {
    lineHeight: 22,
    opacity: 0.75,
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
  practice: {
    gap: 12,
    backgroundColor: "transparent",
  },
  section: {
    marginTop: 8,
    fontSize: 18,
    fontWeight: "700",
  },
  card: {
    minHeight: 180,
    borderRadius: 18,
    padding: 24,
    alignItems: "center",
    justifyContent: "center",
    gap: 10,
    backgroundColor: "#F3F7F5",
  },
  prompt: {
    fontSize: 20,
    lineHeight: 28,
    fontWeight: "700",
    textAlign: "center",
  },
  cleanSub: {
    fontSize: 14,
    color: "#0B7A43",
    textAlign: "center",
    fontWeight: "600",
  },
  hint: {
    textAlign: "center",
    fontSize: 13,
    opacity: 0.65,
  },
  navRow: {
    flexDirection: "row",
    gap: 10,
    backgroundColor: "transparent",
  },
  navButtonSecondary: {
    flex: 1,
    borderRadius: 12,
    paddingVertical: 14,
    alignItems: "center",
    borderWidth: 1,
    borderColor: "#0E7C66",
  },
  navSecondaryLabel: {
    color: "#0E7C66",
    fontWeight: "600",
  },
  navButtonPrimary: {
    flex: 1,
    borderRadius: 12,
    paddingVertical: 14,
    alignItems: "center",
    backgroundColor: "#0E7C66",
  },
  navPrimaryLabel: {
    color: "#fff",
    fontWeight: "600",
  },
  item: {
    borderRadius: 14,
    padding: 16,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: "#C9D5D0",
    gap: 6,
  },
  expression: {
    fontSize: 16,
    fontWeight: "700",
    color: "#0B7A43",
  },
  meaning: {
    fontSize: 14,
    lineHeight: 20,
    opacity: 0.8,
  },
  tip: {
    fontSize: 12,
    lineHeight: 18,
    opacity: 0.65,
  },
});

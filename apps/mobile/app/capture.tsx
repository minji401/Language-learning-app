import { Stack } from "expo-router";
import { StyleSheet } from "react-native";

import { AudioCapture } from "@/components/AudioCapture";
import { Text, View } from "@/components/Themed";

export default function CaptureScreen() {
  return (
    <View style={styles.screen}>
      <Stack.Screen options={{ title: "Capture" }} />
      <Text style={styles.title}>FastAPI Speech Analysis</Text>
      <Text style={styles.lead}>
        Record or upload audio, analyze fillers and hesitation, then jump straight to the
        timeline result screen.
      </Text>
      <AudioCapture mode="analysis" />
    </View>
  );
}

const styles = StyleSheet.create({
  screen: {
    flex: 1,
    padding: 24,
    justifyContent: "center",
    gap: 12,
  },
  title: {
    fontSize: 24,
    fontWeight: "700",
  },
  lead: {
    fontSize: 15,
    lineHeight: 22,
    opacity: 0.75,
  },
});

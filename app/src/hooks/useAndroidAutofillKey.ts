import { useFocusEffect } from "expo-router";
import { useCallback, useState } from "react";
import { Platform } from "react-native";

/**
 * Work around react-native-screens#3130 on Android where ReactEditText inputs
 * on pushed native-stack routes aren't registered in Android's autofill view
 * structure until after the navigation transition completes.
 */
export function useAndroidAutofillKey(): number {
  const [autofillKey, setAutofillKey] = useState(0);

  useFocusEffect(
    useCallback(() => {
      if (Platform.OS !== "android") {
        return undefined;
      }
      let timeoutId: ReturnType<typeof setTimeout> | undefined;
      const rafId = requestAnimationFrame(() => {
        timeoutId = setTimeout(() => {
          setAutofillKey((prev) => prev + 1);
        }, 0);
      });
      return () => {
        cancelAnimationFrame(rafId);
        if (timeoutId !== undefined) {
          clearTimeout(timeoutId);
        }
      };
    }, [])
  );

  return Platform.OS === "android" ? autofillKey : 0;
}

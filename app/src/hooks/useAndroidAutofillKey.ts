import { useFocusEffect, useNavigation } from "expo-router";
import { useCallback, useState } from "react";
import { Platform } from "react-native";

type TransitionEndNavigation = {
  addListener?: (
    type: "transitionEnd",
    callback: (event: { data?: { closing?: boolean } }) => void
  ) => () => void;
};

/**
 * Work around react-native-screens#3130 on Android where ReactEditText inputs
 * on pushed native-stack routes aren't registered in Android's autofill view
 * structure until after the navigation transition completes.
 */
export function useAndroidAutofillKey(): number {
  const [autofillKey, setAutofillKey] = useState(0);
  const navigation = useNavigation<TransitionEndNavigation>();

  useFocusEffect(
    useCallback(() => {
      if (Platform.OS !== "android") {
        return undefined;
      }
      let bumped = false;
      let fallbackTimer: ReturnType<typeof setTimeout> | undefined;

      const bumpOnce = () => {
        if (bumped) {
          return;
        }
        bumped = true;
        if (fallbackTimer !== undefined) {
          clearTimeout(fallbackTimer);
          fallbackTimer = undefined;
        }
        setAutofillKey((prev) => prev + 1);
      };

      const unsubscribe = navigation.addListener?.("transitionEnd", (event) => {
        if (!event.data?.closing) {
          bumpOnce();
        }
      });

      // Fallback for routes without an animated native-stack transition (e.g. tabs or disabled animations).
      fallbackTimer = setTimeout(bumpOnce, 250);

      return () => {
        unsubscribe?.();
        if (fallbackTimer !== undefined) {
          clearTimeout(fallbackTimer);
        }
      };
    }, [navigation])
  );

  return Platform.OS === "android" ? autofillKey : 0;
}

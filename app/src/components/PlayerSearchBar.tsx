import { Ionicons } from "@expo/vector-icons";
import { useQuery } from "@tanstack/react-query";
import { usePathname, useRouter } from "expo-router";
import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  Keyboard,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from "react-native";

import { apiClient } from "../api/client";
import { useAuth } from "../auth/AuthContext";
import { cardShadow, colors, radii, spacing } from "../theme/tokens";
import {
  type NormalizedSearchOption,
  mapPlayerSearchOptions,
} from "../utils/playerSearch";

export function PlayerSearchBar({
  compact = false,
  onSelect,
}: {
  compact?: boolean;
  onSelect?: () => void;
}) {
  const router = useRouter();
  const pathname = usePathname();
  const { user } = useAuth();

  const [query, setQuery] = useState("");
  const [debounced, setDebounced] = useState("");
  const [focused, setFocused] = useState(false);
  const blurTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const clearBlurTimer = useCallback(() => {
    if (blurTimerRef.current !== null) {
      clearTimeout(blurTimerRef.current);
      blurTimerRef.current = null;
    }
  }, []);

  useEffect(() => {
    return () => {
      clearBlurTimer();
    };
  }, [clearBlurTimer]);

  useEffect(() => {
    if (query.trim().length === 0) {
      clearBlurTimer();
      setFocused(false);
    }
  }, [pathname, query, clearBlurTimer]);

  useEffect(() => {
    const timer = setTimeout(() => {
      setDebounced(query.trim());
    }, 200);
    return () => clearTimeout(timer);
  }, [query]);

  const { data: options = [], isLoading } = useQuery<NormalizedSearchOption[]>({
    queryKey: ["player-search", user?.id ?? "anon", debounced],
    enabled: debounced.length >= 2,
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/v1/players/search/", {
        params: { query: { q: debounced, limit: 10 } },
      });
      if (error || !data) return [];
      return mapPlayerSearchOptions(data.options);
    },
  });

  const showDropdown = focused && debounced.length >= 2;

  const handleChangeText = (text: string) => {
    clearBlurTimer();
    setQuery(text);
    if (text.trim().length > 0) {
      setFocused(true);
    }
  };

  const handleFocus = () => {
    clearBlurTimer();
    setFocused(true);
  };

  const handleBlur = () => {
    clearBlurTimer();
    blurTimerRef.current = setTimeout(() => {
      setFocused(false);
      blurTimerRef.current = null;
    }, 180);
  };

  const handleSubmitEditing = () => {
    clearBlurTimer();
    const trimmed = query.trim();
    if (trimmed.length >= 2) {
      setDebounced(trimmed);
      setFocused(true);
    }
  };

  const handleSelect = (opt: NormalizedSearchOption) => {
    clearBlurTimer();
    Keyboard.dismiss();
    setQuery("");
    setDebounced("");
    setFocused(false);
    onSelect?.();
    router.push(opt.href as never);
  };

  return (
    <View style={[styles.wrap, compact && styles.wrapCompact]}>
      <View
        style={[
          styles.inputRow,
          compact && styles.inputRowCompact,
          focused && styles.inputRowFocused,
        ]}
      >
        <Ionicons name="search" size={16} color={colors.textMuted} />
        <TextInput
          value={query}
          onChangeText={handleChangeText}
          onFocus={handleFocus}
          onBlur={handleBlur}
          onSubmitEditing={handleSubmitEditing}
          placeholder="Search players..."
          placeholderTextColor={colors.textMuted}
          autoCapitalize="words"
          autoCorrect={false}
          autoComplete="off"
          importantForAutofill="no"
          returnKeyType="search"
          style={[styles.input, compact && styles.inputCompact]}
        />
        {query.length > 0 ? (
          <Pressable
            onPress={() => {
              clearBlurTimer();
              setQuery("");
              setDebounced("");
            }}
            hitSlop={8}
          >
            <Ionicons name="close-circle" size={17} color={colors.textMuted} />
          </Pressable>
        ) : null}
      </View>

      {showDropdown ? (
        <View style={styles.dropdown}>
          <ScrollView
            keyboardShouldPersistTaps="handled"
            nestedScrollEnabled
            style={styles.dropdownScroll}
          >
            {isLoading ? (
              <View style={styles.emptyRow}>
                <Text style={styles.emptyText}>Searching...</Text>
              </View>
            ) : options.length === 0 ? (
              <View style={styles.emptyRow}>
                <Text style={styles.emptyText}>No players found</Text>
              </View>
            ) : (
              options.map((opt) => (
                <Pressable
                  key={opt.key}
                  onPress={() => handleSelect(opt)}
                  style={({ pressed }) => [
                    styles.optionRow,
                    pressed && styles.optionPressed,
                  ]}
                >
                  <Text style={styles.optionName}>{opt.label}</Text>
                  {opt.subtext ? (
                    <Text style={styles.optionMeta}>{opt.subtext}</Text>
                  ) : null}
                </Pressable>
              ))
            )}
          </ScrollView>
        </View>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  wrap: {
    position: "relative",
    zIndex: 50,
    minWidth: 240,
  },
  wrapCompact: {
    minWidth: 0,
    width: "100%",
  },
  inputRow: {
    flexDirection: "row",
    alignItems: "center",
    backgroundColor: colors.surface,
    borderWidth: 1,
    borderColor: colors.borderStrong,
    borderRadius: radii.md,
    paddingHorizontal: spacing.md,
    height: 40,
    gap: spacing.sm,
  },
  inputRowCompact: {
    height: 38,
    borderRadius: radii.pill,
    paddingHorizontal: spacing.md,
  },
  inputRowFocused: {
    borderColor: colors.navy,
    ...Platform.select({
      web: {
        boxShadow: "0 0 0 2px rgba(29, 53, 87, 0.2)",
      },
      default: {},
    }),
  },
  input: {
    flex: 1,
    minWidth: 0,
    fontSize: 15,
    fontWeight: "500",
    color: colors.text,
    paddingVertical: 0,
    ...Platform.select({
      web: {
        outlineStyle: "none",
      } as never,
      default: {},
    }),
  },
  inputCompact: {
    fontSize: 15,
    fontWeight: "500",
  },
  dropdown: {
    position: "absolute",
    top: 44,
    left: 0,
    right: 0,
    backgroundColor: colors.surface,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.border,
    overflow: "hidden",
    zIndex: 100,
    elevation: 12,
    ...cardShadow,
  },
  dropdownScroll: {
    maxHeight: 320,
  },
  optionRow: {
    paddingHorizontal: spacing.md,
    paddingVertical: 10,
    borderBottomWidth: 1,
    borderBottomColor: colors.surfaceMuted,
  },
  optionPressed: {
    backgroundColor: colors.clubBlueSoft,
  },
  optionName: {
    fontSize: 15,
    fontWeight: "600",
    color: colors.text,
  },
  optionMeta: {
    fontSize: 13,
    fontWeight: "500",
    color: colors.textMuted,
    marginTop: 2,
  },
  emptyRow: {
    padding: spacing.md,
  },
  emptyText: {
    fontSize: 14,
    fontWeight: "500",
    color: colors.textMuted,
  },
});

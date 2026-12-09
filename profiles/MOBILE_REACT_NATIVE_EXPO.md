# Mobile app profile (React Native + Expo)

Adopt explicitly in [PROJECT_PROFILE.md](../PROJECT_PROFILE.md) before treating these rules as binding.

## Stack and contracts
- **TypeScript + Expo:** Keep navigation in `expo-router` (or the approved router in `PROJECT_PROFILE.md`) and install Expo/React Native packages via `npx expo install` so native versions match the pinned Expo SDK. Do not silently add native modules that break Expo Go compatibility without explicit authorization.
- **Local-first storage & state:** Keep authoritative persistence in the approved local store (for example, `expo-sqlite` with versioned `PRAGMA user_version` migrations and parameterized queries). Never hold database transactions open across network I/O or user confirmations; keep state stores (Zustand/Context) strictly for transient UI state.
- **Offline & untrusted inputs:** Treat external APIs, scanned barcodes, deep links, and imported backups as untrusted inputs; validate schemas and preserve user input on network/offline failures.
- **Mobile UI & accessibility:** Set proper `accessibilityRole`, `accessibilityLabel`, and `accessibilityState` on interactive controls, maintain >=48x48dp touch targets, respect safe-area insets and system font scaling, and never close a modal or report success before authoritative storage commits.
- **Verification & release:** Propose `Proposed: Not applicable: <reason>` for web browser smoke unless targeting web. Host Jest/RNTL tests never replace real Android/iOS device verification (camera, permissions, keyboard avoidance, layout). Keep `eas build`, store submissions, and OTA updates ungated (`—`) and approval-only from committed revisions.

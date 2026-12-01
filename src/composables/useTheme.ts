import { onMounted, onUnmounted, ref } from 'vue';

export type ColorSchemePreference = 'light dark' | 'light' | 'dark';

const STORAGE_KEY = 'alas-color-scheme';

function readStoredScheme(): ColorSchemePreference {
  try {
    const val = localStorage.getItem(STORAGE_KEY);
    if (val === 'light' || val === 'dark' || val === 'light dark') return val;
  } catch {
    // Ignore storage block
  }
  return 'light dark';
}

function applyMetaScheme(scheme: ColorSchemePreference): void {
  const meta = document.querySelector('meta[name="color-scheme"]');
  if (meta) {
    meta.setAttribute('content', scheme);
  }
}

export function useTheme() {
  const scheme = ref<ColorSchemePreference>(readStoredScheme());

  const setScheme = (next: ColorSchemePreference) => {
    scheme.value = next;
    applyMetaScheme(next);
    try {
      if (next === 'light dark') {
        localStorage.removeItem(STORAGE_KEY);
      } else {
        localStorage.setItem(STORAGE_KEY, next);
      }
    } catch {
      // Ignore storage error
    }
  };

  const toggleQuick = () => {
    const systemDark = window.matchMedia('(prefers-color-scheme: dark)').matches;
    const currentEffectiveDark =
      scheme.value === 'dark' || (scheme.value === 'light dark' && systemDark);
    const target: ColorSchemePreference = currentEffectiveDark ? 'light' : 'dark';
    const matchesSystem = (target === 'dark') === systemDark;
    setScheme(matchesSystem ? 'light dark' : target);
  };

  const onStorage = (e: StorageEvent) => {
    if (e.key === STORAGE_KEY) {
      const next = readStoredScheme();
      scheme.value = next;
      applyMetaScheme(next);
    }
  };

  onMounted(() => {
    applyMetaScheme(scheme.value);
    window.addEventListener('storage', onStorage);
  });

  onUnmounted(() => {
    window.removeEventListener('storage', onStorage);
  });

  return {
    scheme,
    setScheme,
    toggleQuick,
  };
}

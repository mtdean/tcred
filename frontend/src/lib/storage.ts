// localStorage that can't throw (private windows, blocked site data) — for
// per-device conveniences only (remembered view, last-visit time). Anything
// that must follow the user across devices lives on the server.

export function loadLocal(key: string): string | null {
  try {
    return window.localStorage.getItem(key);
  } catch {
    return null;
  }
}

export function saveLocal(key: string, value: string): void {
  try {
    window.localStorage.setItem(key, value);
  } catch {
    // unavailable — the preference just doesn't persist
  }
}

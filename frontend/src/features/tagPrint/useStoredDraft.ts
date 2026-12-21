/** A form draft kept in this browser: the P6 tests and the pilot inspection take hours. Never holds a passphrase. */
import { useEffect, useRef, useState, type Dispatch, type SetStateAction } from "react";

export function useStoredDraft<T>(key: string, initial: () => T): [T, Dispatch<SetStateAction<T>>, () => void] {
  const [value, setValue] = useState<T>(() => {
    try {
      const kept = localStorage.getItem(key);
      return kept ? (JSON.parse(kept) as T) : initial();
    } catch {
      return initial();
    }
  });
  // Opening a form, or clearing it, must not store an empty draft.
  const skip = useRef(true);
  useEffect(() => {
    if (skip.current) { skip.current = false; return; }
    try { localStorage.setItem(key, JSON.stringify(value)); } catch { /* the draft then lasts as long as the page */ }
  }, [key, value]);
  const clear = () => {
    try { localStorage.removeItem(key); } catch { /* nothing was kept */ }
    skip.current = true;
    setValue(initial());
  };
  return [value, setValue, clear];
}

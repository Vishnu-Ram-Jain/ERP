import { useEffect, useState } from "react";

/**
 * ``value`` once it has stopped changing for ``ms`` milliseconds. Used to send one request
 * after typing pauses (customer mobile check, type-ahead suggestions). Paired with a
 * TanStack Query key holding the debounced value, only the latest request's answer is
 * ever shown: an older, slower answer belongs to another key and is ignored.
 */
export function useDebouncedValue<T>(value: T, ms = 300): T {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setDebounced(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return debounced;
}

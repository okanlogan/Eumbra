import { useRef } from "react";

// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Fn = (...args: any[]) => any;

/**
 * Returns `stable(key, fn)`. Each key keeps one function identity for the component's
 * lifetime and always forwards to the `fn` passed on the latest render. Inline JSX
 * handlers wrapped this way no longer defeat `React.memo` on heavy child panels.
 */
export function useStableCallbacks(): <F extends Fn>(key: string, fn: F) => F {
  const ref = useRef<(<F extends Fn>(key: string, fn: F) => F) | null>(null);
  if (!ref.current) {
    const latest = new Map<string, Fn>();
    const proxies = new Map<string, Fn>();
    ref.current = <F extends Fn>(key: string, fn: F): F => {
      latest.set(key, fn);
      let proxy = proxies.get(key);
      if (!proxy) {
        proxy = (...args: unknown[]) => latest.get(key)!(...args);
        proxies.set(key, proxy);
      }
      return proxy as F;
    };
  }
  return ref.current;
}

"use client";

import { useAuth } from "@clerk/nextjs";
import { useEffect, useRef } from "react";
import { setAuthReadyPromise, setAuthTokenProvider } from "@/lib/api-client";

export function AuthApiBridge() {
  const { getToken, isLoaded, isSignedIn } = useAuth();
  const resolveReadyRef = useRef<(() => void) | null>(null);

  useEffect(() => {
    let resolver: (() => void) | null = null;
    const readyPromise = new Promise<void>((resolve) => {
      resolver = resolve;
    });
    resolveReadyRef.current = resolver;
    setAuthReadyPromise(readyPromise);

    return () => {
      resolver?.();
      resolveReadyRef.current = null;
      setAuthReadyPromise(null);
      setAuthTokenProvider(null);
    };
  }, []);

  useEffect(() => {
    if (!isLoaded) {
      return;
    }
    setAuthTokenProvider(isSignedIn ? () => getToken() : null);
    resolveReadyRef.current?.();
    resolveReadyRef.current = null;
    setAuthReadyPromise(null);
  }, [getToken, isLoaded, isSignedIn]);

  return null;
}

import { useEffect } from "react";
import { api, call, renew } from "@/api/client";
import { queryClient } from "@/api/queries";

const ORG_KEY = "llm-gateway-organization";
const INVITATION_KEY = "llm-gateway-invitation";

/** The organization a person last chose, so the start page opens it again. */
export const lastOrganization = {
  get: (): string | null => localStorage.getItem(ORG_KEY),
  set: (id: string): void => localStorage.setItem(ORG_KEY, id),
};

/** An invitation link waits here while the person signs in or creates an account, for this tab only. */
export const waitingInvitation = {
  get: (): string | null => sessionStorage.getItem(INVITATION_KEY),
  set: (token: string): void => sessionStorage.setItem(INVITATION_KEY, token),
  clear: (): void => sessionStorage.removeItem(INVITATION_KEY),
};

/** Reads the one-time token from the address, then takes it out of the address bar and the history. */
export function takeHashToken(): string | null {
  const token = new URLSearchParams(window.location.hash.slice(1)).get("token");
  if (token) history.replaceState(history.state, "", window.location.pathname + window.location.search);
  return token;
}

/** Only an address inside this website, so a link can never send someone elsewhere after sign-in. */
export function safeReturn(to: string | undefined): string {
  // Browsers drop tabs and line breaks from addresses, so "/\t/site" would become "//site".
  const control = (c: string) => c.charCodeAt(0) < 0x20 || c.charCodeAt(0) === 0x7f;
  const plain = to !== undefined && ![...to].some(control);
  return plain && to.startsWith("/") && !to.startsWith("//") && !to.startsWith("/\\") ? to : "/";
}

/** Renews the 10-minute access cookie a little before it ends, while a signed-in page is open. */
const RENEW_EVERY = 8 * 60_000; // a session lasts 10 minutes
const ACTIVE_FOR = 10 * 60_000;
const ACTIVITY = ["pointerdown", "keydown", "scroll", "focus"] as const;

export type Clock = {
  now: () => number;
  repeat: (run: () => void, ms: number) => () => void;
  onActivity: (run: () => void) => () => void;
};

const browserClock: Clock = {
  now: () => Date.now(),
  repeat: (run, ms) => {
    const timer = window.setInterval(run, ms);
    return () => window.clearInterval(timer);
  },
  onActivity: (run) => {
    for (const name of ACTIVITY) window.addEventListener(name, run, { passive: true, capture: true });
    return () => {
      for (const name of ACTIVITY) window.removeEventListener(name, run, { capture: true });
    };
  },
};

/** Renews the session before it ends, but only while the person uses the page. A tab left open is
 * signed out when its session ends, and the 12-hour limit is never stretched by a forgotten tab. */
export function keepSignedIn(
  clock: Clock = browserClock,
  renewNow: () => Promise<unknown> = renew,
): () => void {
  let lastActive = clock.now();
  const stopWatching = clock.onActivity(() => {
    lastActive = clock.now();
  });
  const stopTimer = clock.repeat(() => {
    if (clock.now() - lastActive < ACTIVE_FOR) void renewNow();
  }, RENEW_EVERY);
  return () => {
    stopWatching();
    stopTimer();
  };
}

export async function signOut(): Promise<void> {
  await call(api.POST("/auth/sign-out")).catch(() => undefined);
  queryClient.clear();
  window.location.assign("/sign-in");
}

/** For pages where the person is signed in. */
export function useKeepSignedIn(): void {
  useEffect(() => keepSignedIn(), []);
}

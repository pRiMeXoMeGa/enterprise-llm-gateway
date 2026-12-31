import { describe, expect, it } from "vitest";
import { type Clock, keepSignedIn, safeReturn } from "./session";

function fakeClock() {
  let time = 0;
  let tick = () => {};
  let act = () => {};
  const clock: Clock = {
    now: () => time,
    repeat: (run) => {
      tick = run;
      return () => {
        tick = () => {};
      };
    },
    onActivity: (run) => {
      act = run;
      return () => {};
    },
  };
  const pass = (minutes: number) => {
    time += minutes * 60_000;
    tick();
  };
  return { clock, pass, act: () => act() };
}

describe("staying signed in", () => {
  it("renews while the person uses the page", () => {
    const { clock, pass, act } = fakeClock();
    let renewed = 0;
    keepSignedIn(clock, async () => renewed++);
    pass(8);
    expect(renewed).toBe(1);
    act();
    pass(8);
    expect(renewed).toBe(2);
  });

  it("stops renewing a tab that nobody uses, so its session ends", () => {
    const { clock, pass } = fakeClock();
    let renewed = 0;
    keepSignedIn(clock, async () => renewed++);
    pass(8);
    pass(8);
    pass(8);
    expect(renewed).toBe(1);
  });

  it("stops when the page closes", () => {
    const { clock, pass } = fakeClock();
    let renewed = 0;
    keepSignedIn(clock, async () => renewed++)();
    pass(8);
    expect(renewed).toBe(0);
  });
});

describe("going back after sign-in", () => {
  it.each([
    ["/account", "/account"],
    ["/organizations/x/people?page=2", "/organizations/x/people?page=2"],
    ["https://evil.example/", "/"],
    ["//evil.example/", "/"],
    ["/\\evil.example", "/"],
    ["javascript:alert(1)", "/"],
    ["/\t/evil.example", "/"],
    ["/\n/evil.example", "/"],
    ["/account\u0000", "/"],
    [undefined, "/"],
  ])("%s goes to %s", (asked, goes) => expect(safeReturn(asked)).toBe(goes));
});

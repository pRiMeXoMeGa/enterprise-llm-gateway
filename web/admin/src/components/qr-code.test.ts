import { encode } from "uqr";
import { describe, expect, it } from "vitest";
import { qrDrawing } from "./qr-code";

const ADDRESS = "otpauth://totp/LLM%20Gateway:dana?secret=JBSWY3DPEHPK3PXP&issuer=LLM%20Gateway";

describe("the QR code for an authenticator app", () => {
  it("draws exactly the dark squares of the code, with a quiet border of four squares", () => {
    const { size, path } = qrDrawing(ADDRESS);
    const qr = encode(ADDRESS, { ecc: "M", border: 0 });
    expect(size).toBe(qr.size + 8);
    const drawn = new Set([...path.matchAll(/M(\d+) (\d+)h1v1h-1z/g)].map((m) => `${m[1]},${m[2]}`));
    const dark = new Set(
      qr.data.flatMap((row, y) => row.flatMap((on, x) => (on ? [`${x + 4},${y + 4}`] : []))),
    );
    expect(drawn).toEqual(dark);
    expect(path.replace(/M\d+ \d+h1v1h-1z/g, "")).toBe(""); // nothing else is drawn
  });

  it("gives a different code for a different key", () => {
    expect(qrDrawing(ADDRESS).path).not.toBe(qrDrawing(ADDRESS.replace("JBSW", "KRSX")).path);
  });
});

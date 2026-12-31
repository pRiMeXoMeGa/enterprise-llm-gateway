import { encode } from "uqr";

const QUIET = 4; // the empty border the QR standard asks for, in squares

/** The squares of a QR code as one SVG path, drawn here so no markup from elsewhere enters the page. */
export function qrDrawing(text: string): { size: number; path: string } {
  const qr = encode(text, { ecc: "M", border: 0 });
  let path = "";
  qr.data.forEach((row, y) => {
    row.forEach((dark, x) => {
      if (dark) path += `M${x + QUIET} ${y + QUIET}h1v1h-1z`;
    });
  });
  return { size: qr.size + 2 * QUIET, path };
}

/** A QR code that a phone camera can read: always black on white, also in the dark look. */
export function QrCode({ text, label }: { text: string; label: string }) {
  const { size, path } = qrDrawing(text);
  return (
    <svg
      role="img"
      aria-label={label}
      viewBox={`0 0 ${size} ${size}`}
      className="size-48 rounded-lg bg-white"
      shapeRendering="crispEdges"
    >
      <path d={path} fill="#000" />
    </svg>
  );
}

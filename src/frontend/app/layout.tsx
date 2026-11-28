import type { Metadata } from "next";
import type { ReactNode } from "react";
import "./globals.css";
import EscapeRelay from "./escape-relay";

export const metadata: Metadata = {
  metadataBase: new URL("https://trustli-room.apertool.ch"),
  title: "TrustRoom · Team Latent",
  description:
    "A private finance agent inside your e-banking. Apertus plans. Code computes. Every number has a footnote.",
  openGraph: {
    type: "website",
    siteName: "TrustRoom · Team Latent",
    url: "/",
    images: [
      {
        url: "/og/room.png",
        width: 1200,
        height: 630,
        alt: "TrustRoom – Every number has a footnote.",
      },
    ],
  },
  twitter: { card: "summary_large_image", images: ["/og/room.png"] },
  robots: { index: false, follow: false },
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body>{children}<EscapeRelay /></body>
    </html>
  );
}

import type { Metadata } from "next";
import type { ReactNode } from "react";
import "./globals.css";

export const metadata: Metadata = {
  title: {
    default: "LedgerLens | Financial operations",
    template: "%s | LedgerLens",
  },
  description:
    "Evidence-backed financial operations and investigation workspace.",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en" className="font-sans">
      <body className="min-h-screen">{children}</body>
    </html>
  );
}

import type { Metadata } from "next";
import { IBM_Plex_Mono, IBM_Plex_Sans } from "next/font/google";
import { LocaleProvider } from "@/lib/i18n";
import "./globals.css";

// The printed-chart system runs IBM Plex everywhere (DESIGN.md): Plex Sans
// for UI text, Plex Mono for data — scores, timestamps, ids, slugs.
const plexSans = IBM_Plex_Sans({
  variable: "--plex-sans",
  subsets: ["latin"],
  weight: ["400", "500", "600", "700"],
});

const plexMono = IBM_Plex_Mono({
  variable: "--plex-mono",
  subsets: ["latin"],
  weight: ["400", "500"],
});

export const metadata: Metadata = {
  title: "Patient Profile & Risk Explorer",
  description: "Explainable heart-attack risk assessment — the printed chart.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html
      lang="en"
      className={`${plexSans.variable} ${plexMono.variable} h-full antialiased`}
    >
      <body className="min-h-full flex flex-col">
        {/* The provider syncs <html lang> with the active locale. */}
        <LocaleProvider>{children}</LocaleProvider>
      </body>
    </html>
  );
}

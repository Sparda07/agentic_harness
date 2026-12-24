import type { Metadata } from "next";
import localFont from "next/font/local";
import { Suspense } from "react";
import Nav from "@/components/Nav";
import "./globals.css";

const bangla = localFont({
  src: [
    { path: "./fonts/HindSiliguri-Regular.ttf", weight: "400" },
    { path: "./fonts/HindSiliguri-SemiBold.ttf", weight: "600" },
    { path: "./fonts/HindSiliguri-Bold.ttf", weight: "700" },
  ],
  variable: "--font-bangla",
  display: "swap",
});

export const metadata: Metadata = {
  title: "কন্টেন্ট স্টুডিও",
  description: "Local AI content harness: Studio and Management Console",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="bn" className={`${bangla.variable} h-full antialiased`}>
      <body className="min-h-full">
        <Suspense fallback={<div className="h-14 border-b border-line bg-white" />}>
          <Nav />
        </Suspense>
        <main className="mx-auto w-full max-w-6xl px-4 py-6">{children}</main>
      </body>
    </html>
  );
}

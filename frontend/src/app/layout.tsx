import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Online Code Judge Platform",
  description: "Sandboxed execution, live grading, and AI-assisted code assessment",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className="min-h-screen bg-slate-950 text-slate-100 antialiased">{children}</body>
    </html>
  );
}

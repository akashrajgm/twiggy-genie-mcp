import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Twiggy Genie — AI Food Ordering over MCP",
  description:
    "India AI Open Round 2: Safe, guardrail-enforced food ordering powered by FastAPI, MCP Streamable HTTP, and Gemini/Groq.",
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en">
      <body className="min-h-screen antialiased">{children}</body>
    </html>
  );
}

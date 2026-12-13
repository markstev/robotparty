import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "RobotParty Arena",
  description: "Live overhead camera, diagnostics, and arena coordinate dashboard",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en">
      <body className="min-h-screen antialiased">{children}</body>
    </html>
  );
}

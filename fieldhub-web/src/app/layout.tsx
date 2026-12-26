import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "FieldHub Portal",
  description: "FieldHub companion dashboard for AWS Amplify Gen 3",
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

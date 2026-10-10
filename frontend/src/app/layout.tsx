import type { Metadata } from "next";
import "./globals.css";
import AccessGate from "@/components/AccessGate";
import Navbar from "@/components/Navbar";
import { AuthProvider } from "@/components/AuthProvider";

export const metadata: Metadata = {
  title: "AYUSH EMR Terminology Portal",
  description: "Standardized clinical terminology microservice for AYUSH systems of medicine.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en">
      <body>
        <a href="#main-content" className="skip-link">Skip to content</a>
        <AuthProvider>
          <Navbar />
          <main id="main-content" tabIndex={-1}>
            <AccessGate>{children}</AccessGate>
          </main>
        </AuthProvider>
      </body>
    </html>
  );
}

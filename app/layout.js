import "./globals.css";
import "../styles/pekka.css";

export const metadata = {
  title: "P.E.K.K.A — Offline Voice Assistant",
  description: "100% offline P.E.K.K.A floating desktop voice-to-action controller",
};

export default function RootLayout({ children }) {
  return (
    <html lang="en" className="h-full bg-transparent antialiased">
      <body className="h-full min-h-full bg-transparent">{children}</body>
    </html>
  );
}

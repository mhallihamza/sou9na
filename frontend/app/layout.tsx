import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "CapMarchés — Intelligence marchés publics au Maroc",
  description:
    "Repérez les appels d'offres pertinents, analysez leur adéquation avec votre activité, et recevez un digest quotidien. Match /100, verdicts justifiés, sources traçables.",
  icons: { icon: "/capmarches-mark.png" },
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="fr">
      <head>
        <link rel="preconnect" href="https://fonts.googleapis.com" />
        <link rel="preconnect" href="https://fonts.gstatic.com" crossOrigin="anonymous" />
        <link
          href="https://fonts.googleapis.com/css2?family=Fraunces:opsz,wght@9..144,500;9..144,600;9..144,700&family=Inter:wght@400;500;600;700&family=IBM+Plex+Sans+Arabic:wght@400;500;600;700&display=swap"
          rel="stylesheet"
        />
      </head>
      <body className="antialiased">{children}</body>
    </html>
  );
}

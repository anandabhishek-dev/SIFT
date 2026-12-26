import "@fontsource-variable/inter";
import "@fontsource-variable/manrope";
import "@fontsource/ibm-plex-mono/latin-400.css";
import "./style.css";
export const metadata = {
  title: "Sift — Agent search",
  description: "Search, inspect, and open precise web evidence.",
  icons: { icon: "/brand.svg" },
};
export default function Layout({ children }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}

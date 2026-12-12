import "./globals.css";
import { Nav } from "@/components/Nav";

export const metadata = { title: "Morpheus", description: "Robot digital twins, failure trees and live diagnosis" };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>
        <div className="shell"><Nav /><main>{children}</main></div>
      </body>
    </html>
  );
}

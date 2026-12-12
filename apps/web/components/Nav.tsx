"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";

const main = [
  ["/robots", "Fleet"],
  ["/robots/new", "Add robot"],
  ["/settings", "Settings & keys"],
] as const;
const legacy = [
  ["/dashboard", "Dashboard"],
  ["/devices", "Devices"],
  ["/reports", "Reports"],
  ["/integrations", "Integrations"],
] as const;

export function Shades() {
  return (
    <svg className="shades" viewBox="0 0 44 18" aria-hidden="true">
      <path className="bridge" d="M16.5 8.2 Q22 3.2 27.5 8.2" />
      <circle className="rim" cx="9.5" cy="9.5" r="7.6" /><circle className="rim" cx="34.5" cy="9.5" r="7.6" />
      <circle className="lens" cx="9.5" cy="9.5" r="6.4" /><circle className="lens" cx="34.5" cy="9.5" r="6.4" />
      <ellipse className="glint" cx="7.2" cy="6.8" rx="2.4" ry="1.3" /><ellipse className="glint" cx="32.2" cy="6.8" rx="2.4" ry="1.3" />
    </svg>
  );
}

export function Nav() {
  const path = usePathname();
  const on = (href: string) => (href === "/robots" ? path === "/robots" || /^\/robots\/(?!new)/.test(path) : path.startsWith(href));
  return (
    <nav className="side">
      <div className="brand"><Shades />Morpheus</div>
      {main.map(([href, label]) => <Link key={href} href={href} className={on(href) ? "on" : ""}>{label}</Link>)}
      <div className="sect">Legacy skeleton</div>
      {legacy.map(([href, label]) => <Link key={href} href={href} className={on(href) ? "on" : ""}>{label}</Link>)}
    </nav>
  );
}

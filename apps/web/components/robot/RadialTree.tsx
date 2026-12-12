"use client";
/**
 * Circular failure tree: robot at the centre, failure families as hubs, leaf modes on the rim,
 * compound modes as their own family. Nodes are coloured by the latest validated status.
 * `visible` (optional) limits which leaves are drawn, so onboarding can grow the tree live.
 */
import type { Compound, Mode } from "@/lib/robots";
import { STATUS_COLOR } from "@/lib/robots";

const FAMILIES: { key: string; label: string; color: string }[] = [
  { key: "actuator", label: "Actuators", color: "#38bdf8" },
  { key: "structural", label: "Structural", color: "#f0883e" },
  { key: "electronics", label: "Elec & bus", color: "#60a5fa" },
  { key: "fastener", label: "Fasteners", color: "#eab308" },
  { key: "compound", label: "Compound", color: "#a855f7" },
];

export function RadialTree({ modes, compounds, status = {}, visible, selected, onSelect, center = "Robot", size = 660 }: {
  modes: Mode[]; compounds: Compound[]; status?: Record<string, string>; visible?: Set<string>;
  selected?: string | null; onSelect?: (id: string) => void; center?: string; size?: number;
}) {
  const W = 700, H = size, cx = W / 2, cy = H / 2;
  const rCat = H * 0.19, rLeaf = H * 0.37;
  const show = (id: string) => !visible || visible.has(id);
  const branches = FAMILIES.map((f) => ({
    ...f,
    items: f.key === "compound"
      ? compounds.map((c) => ({ id: c.id, title: c.title }))
      : modes.filter((m) => (m.family || "electronics") === f.key).map((m) => ({ id: m.id, title: m.title })),
  })).filter((b) => b.items.length);
  const total = branches.reduce((n, b) => n + b.items.length, 0) || 1;
  const gap = 0.08, usable = Math.PI * 2 - gap * branches.length;
  let cursor = -Math.PI / 2;
  const edges: React.ReactNode[] = [], nodes: React.ReactNode[] = [];

  for (const br of branches) {
    const span = usable * (br.items.length / total), mid = cursor + span / 2;
    const bx = cx + Math.cos(mid) * rCat, by = cy + Math.sin(mid) * rCat;
    const anyVisible = br.items.some((it) => show(it.id));
    if (anyVisible) {
      edges.push(<line key={`e-${br.key}`} x1={cx} y1={cy} x2={bx} y2={by} stroke={br.color} strokeOpacity={0.45} strokeWidth={2} />);
      nodes.push(
        <g key={`b-${br.key}`} className="rnode in">
          <circle cx={bx} cy={by} r={22} fill="#161b22" stroke={br.color} strokeWidth={2} />
          <text x={bx} y={by + 3.5} textAnchor="middle" fill="#e6edf3" fontSize={9.5} fontWeight={700}>{br.label}</text>
        </g>,
      );
    }
    br.items.forEach((it, i) => {
      if (!show(it.id)) return;
      const a = cursor + (span * (i + 0.5)) / br.items.length;
      const lx = cx + Math.cos(a) * rLeaf, ly = cy + Math.sin(a) * rLeaf;
      const mx = cx + Math.cos((mid + a) / 2) * ((rCat + rLeaf) / 2), my = cy + Math.sin((mid + a) / 2) * ((rCat + rLeaf) / 2);
      const st = status[it.id];
      const fill = st ? STATUS_COLOR[st] ?? "#64748b" : br.key === "compound" ? "#3b4252" : "#64748b";
      const left = Math.cos(a) < -0.05, deg = (a * 180) / Math.PI, rot = left ? deg + 180 : deg;
      const tx = cx + Math.cos(a) * (rLeaf + 14), ty = cy + Math.sin(a) * (rLeaf + 14);
      edges.push(<path key={`p-${it.id}`} d={`M ${bx} ${by} Q ${mx} ${my} ${lx} ${ly}`} fill="none" stroke={st ? fill : br.color} strokeOpacity={0.5} strokeWidth={1.4} />);
      nodes.push(
        <g key={it.id} className={`rnode in${selected === it.id ? " sel" : ""}`} onClick={() => onSelect?.(it.id)}>
          <title>{`${it.id} · ${it.title}${st ? ` · ${st}` : ""}`}</title>
          <circle cx={lx} cy={ly} r={st === "confirmed" ? 8.5 : 7} fill={fill} stroke="#0e1116" strokeWidth={1.5} />
          <text x={tx} y={ty} transform={`rotate(${rot} ${tx} ${ty})`} dominantBaseline="central" textAnchor={left ? "end" : "start"}
            fill={st === "confirmed" ? "#fff" : "#cbd5e1"} fontSize={10} fontWeight={st === "confirmed" || st === "suspected" ? 700 : 500}>{it.id}</text>
        </g>,
      );
    });
    cursor += span + gap;
  }
  const leafCount = modes.filter((m) => show(m.id)).length;
  return (
    <svg className="radial" viewBox={`0 0 ${W} ${H}`}>
      <circle cx={cx} cy={cy} r={rCat} fill="none" stroke="#222834" strokeDasharray="4 4" />
      <circle cx={cx} cy={cy} r={rLeaf} fill="none" stroke="#222834" strokeDasharray="3 5" />
      {edges}{nodes}
      <circle cx={cx} cy={cy} r={38} fill="#161b22" stroke="var(--accent)" strokeWidth={2.5} />
      <text x={cx} y={cy - 3} textAnchor="middle" fill="#fff" fontSize={11.5} fontWeight={700}>{center.length > 14 ? center.slice(0, 13) + "…" : center}</text>
      <text x={cx} y={cy + 12} textAnchor="middle" fill="#8b949e" fontSize={9}>{leafCount} modes</text>
    </svg>
  );
}

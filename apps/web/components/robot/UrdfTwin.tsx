"use client";
/**
 * Real 3D twin from the robot's URDF (found during onboarding in its docs/CAD folder).
 * Meshes stream through the API (`/robots/{id}/file/folder/...`). Links named in `highlight`
 * glow, and blink when `flash` is set (failure map selection).
 */
import { useEffect, useRef, useState } from "react";
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { ColladaLoader } from "three/examples/jsm/loaders/ColladaLoader.js";
import { STLLoader } from "three/examples/jsm/loaders/STLLoader.js";
import URDFLoader from "urdf-loader";
import { API_URL } from "@/lib/api";
import { getWorkspaceId } from "@/lib/workspace";

type Mats = Map<string, THREE.MeshStandardMaterial[]>;

export function UrdfTwin({ robotId, urdfPath, highlight = [], color = "#ef4444", flash = false, height = 460 }: {
  robotId: string; urdfPath: string; highlight?: string[]; color?: string; flash?: boolean; height?: number;
}) {
  const host = useRef<HTMLDivElement>(null);
  const mats = useRef<Mats>(new Map());
  const state = useRef({ highlight: new Set<string>(), color: new THREE.Color(color), flash });
  const [status, setStatus] = useState("Loading URDF…");

  useEffect(() => {
    const el = host.current!;
    const ws = getWorkspaceId();
    const renderer = new THREE.WebGLRenderer({ antialias: true });
    renderer.setPixelRatio(Math.min(2, window.devicePixelRatio));
    renderer.setClearColor("#14171f");
    el.appendChild(renderer.domElement);
    const scene = new THREE.Scene();
    scene.add(new THREE.HemisphereLight("#ffffff", "#334155", 1.4));
    const sun = new THREE.DirectionalLight("#ffffff", 1.6);
    sun.position.set(1, 2, 1.5);
    scene.add(sun);
    const grid = new THREE.GridHelper(2, 40, "#2a313c", "#1c222c");
    scene.add(grid);
    const camera = new THREE.PerspectiveCamera(40, 1, 0.005, 50);
    camera.position.set(0.55, 0.45, 0.55);
    const controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;

    const resize = () => {
      const w = el.clientWidth, h = el.clientHeight;
      renderer.setSize(w, h, false);
      renderer.domElement.style.width = "100%";
      renderer.domElement.style.height = "100%";
      camera.aspect = w / Math.max(1, h);
      camera.updateProjectionMatrix();
    };
    const ro = new ResizeObserver(resize);
    ro.observe(el);
    resize();

    const dir = urdfPath.includes("/") ? urdfPath.slice(0, urdfPath.lastIndexOf("/") + 1) : "";
    const enc = (p: string) => p.split("/").map(encodeURIComponent).join("/");
    const base = `${API_URL}/robots/${robotId}/file/folder/`;
    const manager = new THREE.LoadingManager();
    const loader = new URDFLoader(manager);
    loader.packages = () => base.replace(/\/$/, "");
    loader.loadMeshCb = (url, mgr, mat, done) => {
      // relative mesh paths resolve against the URDF's folder; add the workspace so the API authorizes it.
      // (urdf-loader's default loader picks a parser by URL suffix, which the ?ws= query breaks, so load here.)
      const u = new URL(url, window.location.origin);
      if (!u.pathname.startsWith(base)) u.pathname = base + enc(dir + u.pathname.replace(/^\//, ""));
      const ext = u.pathname.split(".").pop()?.toLowerCase();
      u.searchParams.set("ws", ws);
      if (ext === "stl") {
        new STLLoader(mgr).load(u.toString(), (geom) => done(new THREE.Mesh(geom, mat)), undefined, (err) => done(null as unknown as THREE.Object3D, err as Error));
      } else if (ext === "dae") {
        new ColladaLoader(mgr).load(u.toString(), (dae) => (dae ? done(dae.scene) : done(null as unknown as THREE.Object3D, new Error("empty DAE"))), undefined, (err) => done(null as unknown as THREE.Object3D, err as Error));
      } else {
        done(null as unknown as THREE.Object3D, new Error(`unsupported mesh format: ${ext}`));
      }
    };

    let disposed = false;
    let robot: THREE.Object3D | null = null;
    fetch(`${base}${enc(urdfPath)}?ws=${ws}`)
      .then((r) => { if (!r.ok) throw new Error(`URDF ${r.status}`); return r.text(); })
      .then((text) => {
        if (disposed) return;
        loader.workingPath = base + enc(dir);
        robot = loader.parse(text);
        robot.rotation.x = -Math.PI / 2;   // URDF is Z-up
        scene.add(robot);
        manager.onLoad = () => {
          if (disposed || !robot) return;
          // per-link cloned materials so highlights don't bleed between links
          const m: Mats = new Map();
          robot.traverse((o) => {
            const mesh = o as THREE.Mesh;
            if (!mesh.isMesh) return;
            let link: THREE.Object3D | null = mesh;
            while (link && !(link as unknown as { isURDFLink?: boolean }).isURDFLink) link = link.parent;
            const name = (link?.name || "").toLowerCase();
            const mat = new THREE.MeshStandardMaterial({ color: "#3fc1d6", roughness: 0.55, metalness: 0.05 });
            mesh.material = mat;
            if (!m.has(name)) m.set(name, []);
            m.get(name)!.push(mat);
          });
          mats.current = m;
          const box = new THREE.Box3().setFromObject(robot);
          const c = box.getCenter(new THREE.Vector3()), s = box.getSize(new THREE.Vector3()).length();
          grid.position.y = box.min.y;
          controls.target.copy(c);
          camera.position.copy(c).add(new THREE.Vector3(0.9, 0.7, 0.9).multiplyScalar(s));
          setStatus(`${m.size} links`);
        };
      })
      .catch((e) => setStatus(`Could not load URDF: ${e.message}`));

    let raf = 0;
    const tick = (t: number) => {
      raf = requestAnimationFrame(tick);
      controls.update();
      const s = state.current;
      for (const [name, list] of mats.current) {
        const on = [...s.highlight].some((h) => name === h || name.includes(h) || (h.length > 3 && h.includes(name)));
        for (const mat of list) {
          if (on) {
            mat.color.copy(s.color);
            mat.emissive.copy(s.color);
            mat.emissiveIntensity = s.flash ? 0.05 + 1.1 * Math.pow(0.5 + 0.5 * Math.sin(t * 0.011), 2) : 0.45;
            mat.opacity = 1; mat.transparent = false;
          } else {
            mat.color.set(s.highlight.size ? "#2a2f3a" : "#3fc1d6");
            mat.emissiveIntensity = 0;
            mat.transparent = s.highlight.size > 0; mat.opacity = s.highlight.size ? 0.35 : 1;
          }
        }
      }
      renderer.render(scene, camera);
    };
    raf = requestAnimationFrame(tick);

    return () => {
      disposed = true;
      cancelAnimationFrame(raf);
      ro.disconnect();
      controls.dispose();
      renderer.dispose();
      el.innerHTML = "";
    };
  }, [robotId, urdfPath]);

  useEffect(() => {
    state.current.highlight = new Set(highlight.filter(Boolean).map((h) => h.toLowerCase()));
    state.current.color = new THREE.Color(color);
    state.current.flash = flash;
  }, [highlight, color, flash]);

  return (
    <div className="twin" style={{ height }}>
      <div ref={host} style={{ position: "absolute", inset: 0 }} />
      <span className="hint">3D twin · {urdfPath.split("/").pop()} · {status}</span>
    </div>
  );
}

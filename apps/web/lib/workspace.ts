"use client";
/**
 * Hacky multi-tenancy: each browser gets a random workspace ID (no accounts).
 * Anyone with the ID has full access, so share links carefully.
 * Opening a link with ?ws=<id> adopts that workspace on this browser.
 */
const KEY = "af.workspace";

function newId(): string {
  const bytes = crypto.getRandomValues(new Uint8Array(18));
  return "ws_" + btoa(String.fromCharCode(...bytes)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

export function getWorkspaceId(): string {
  const fromUrl = new URLSearchParams(window.location.search).get("ws");
  if (fromUrl && /^[A-Za-z0-9_-]{16,64}$/.test(fromUrl)) {
    localStorage.setItem(KEY, fromUrl);
    const url = new URL(window.location.href);
    url.searchParams.delete("ws");
    window.history.replaceState(null, "", url);
    return fromUrl;
  }
  let id = localStorage.getItem(KEY);
  if (!id) { id = newId(); localStorage.setItem(KEY, id); }
  return id;
}

export function shareLink(): string {
  return `${window.location.origin}/robots?ws=${getWorkspaceId()}`;
}

export function resetWorkspace(): void {
  localStorage.setItem(KEY, newId());
}

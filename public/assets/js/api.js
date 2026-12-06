/* Evera API client: auth token, requests, location detection. */
const Evera = (() => {
  const KEY = "evera_token";
  const store = {
    get(k) { try { return localStorage.getItem(k); } catch { return null; } },
    set(k, v) { try { localStorage.setItem(k, v); } catch { /* private mode */ } },
    del(k) { try { localStorage.removeItem(k); } catch { /* ignore */ } },
  };

  async function call(path, { method = "GET", body, auth = true } = {}) {
    const headers = { "Content-Type": "application/json" };
    const token = store.get(KEY);
    if (auth && token) headers.Authorization = "Bearer " + token;
    let res;
    try {
      res = await fetch(path, { method, headers, body: body ? JSON.stringify(body) : undefined });
    } catch {
      throw new Error("Can't reach Evera right now. Check your connection and try again.");
    }
    let data = {};
    try { data = await res.json(); } catch { /* empty body */ }
    if (res.status === 401 && auth) { store.del(KEY); }
    if (!res.ok) {
      const detail = Array.isArray(data.detail) ? "Please check what you entered." : data.detail;
      const err = new Error(detail || "Something went wrong. Please try again.");
      err.status = res.status;
      throw err;
    }
    return data;
  }

  const auth = {
    token: () => store.get(KEY),
    save: (t) => store.set(KEY, t),
    clear: () => store.del(KEY),
    signup: (email, name, password) => call("/api/auth/signup", { method: "POST", body: { email, name, password }, auth: false }),
    login: (email, password) => call("/api/auth/login", { method: "POST", body: { email, password }, auth: false }),
    guest: () => call("/api/auth/guest", { method: "POST", auth: false }),
    me: () => call("/api/auth/me"),
  };

  /* Location: browser GPS first; if it is blocked, slow or unavailable, fall back to an
     approximate IP lookup. Coordinates are only sent to our resolver, never stored. */
  function gps(timeoutMs) {
    return new Promise((resolve, reject) => {
      if (!("geolocation" in navigator)) return reject(new Error("no-gps"));
      const t = setTimeout(() => reject(new Error("gps-timeout")), timeoutMs + 500);
      navigator.geolocation.getCurrentPosition(
        (p) => { clearTimeout(t); resolve({ lat: p.coords.latitude, lon: p.coords.longitude, source: "gps" }); },
        (e) => { clearTimeout(t); reject(e); },
        { enableHighAccuracy: false, timeout: timeoutMs, maximumAge: 10 * 60 * 1000 });
    });
  }
  async function ipLocate() {
    for (const url of ["https://ipapi.co/json/", "https://ipwho.is/"]) {
      try {
        const r = await fetch(url);
        const j = await r.json();
        const lat = j.latitude ?? j.lat, lon = j.longitude ?? j.lon;
        if (typeof lat === "number" && typeof lon === "number") return { lat, lon, source: "network" };
      } catch { /* try next */ }
    }
    throw new Error("ip-failed");
  }
  async function detectArea() {
    let pos;
    try { pos = await gps(7000); } catch { pos = await ipLocate(); }
    const r = await call("/api/location/resolve", { method: "POST", body: { lat: pos.lat, lon: pos.lon }, auth: false });
    return { ...r, source: pos.source, area: r.area || r.nearest_area, approximate: !r.in_service_area };
  }

  return { call, auth, detectArea, store };
})();

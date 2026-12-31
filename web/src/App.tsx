import { useEffect, useState } from "react";

const SERVICES = ["identity", "messaging"] as const;
type Status = "checking" | "up" | "down";

// Placeholder home screen: shows whether each backend answers through Envoy.
export function App() {
  const [status, setStatus] = useState<Record<string, Status>>(
    Object.fromEntries(SERVICES.map((s) => [s, "checking"])),
  );

  useEffect(() => {
    for (const name of SERVICES) {
      fetch(`/api/${name}/healthz`)
        .then((res) => (res.ok ? "up" : "down"))
        .catch(() => "down" as const)
        .then((s) => setStatus((prev) => ({ ...prev, [name]: s })));
    }
  }, []);

  return (
    <main style={{ fontFamily: "system-ui, sans-serif", padding: "2rem" }}>
      <h1>Family Hub</h1>
      <ul>
        {SERVICES.map((name) => (
          <li key={name}>
            {name}: {status[name]}
          </li>
        ))}
      </ul>
    </main>
  );
}

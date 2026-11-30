async function checkHealth() {
  const status = document.querySelector("#status");
  try {
    const response = await fetch("/health", { cache: "no-store" });
    if (!response.ok) throw new Error("Health request failed");
    const health = await response.json();
    if (health.status !== "ok") throw new Error("Unexpected health response");
    status.textContent = "Service online";
  } catch {
    status.textContent = "Could not connect. Refresh to try again.";
  }
}

checkHealth();

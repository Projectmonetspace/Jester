"use strict";
const $ = (id) => document.getElementById(id);
const LINES = { on: "Connected to Jester on this computer.", off: "Paired. Waiting for Jester to start.", paused: "Paused. Jester can't see or use pages." };
let now = "";

async function ask(m) {
  const r = await chrome.runtime.sendMessage(m);
  $("error").textContent = r.error || "";
  if (r.error) return;
  now = document.body.dataset.state = r.state;
  $("state").textContent = { on: "Connected", off: "Not running", paused: "Paused", unpaired: "Not paired" }[now] || "";
  $("pair").hidden = now !== "unpaired";
  $("on").hidden = now === "unpaired";
  $("line").textContent = LINES[now] || "";
  $("pause").textContent = now === "paused" ? "Let Jester use pages again" : "Pause";
  $("port").value = r.port;
}

$("pair").addEventListener("submit", (e) => { e.preventDefault(); ask({ do: "pair", code: $("code").value, port: $("port").value }); });
$("pause").addEventListener("click", () => ask({ do: "pause", on: now !== "paused" }));
$("forget").addEventListener("click", () => ask({ do: "forget" }));
ask({ do: "status" });

import argparse
import json
import sys
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse

from diag_app import (
    MeshDiagApp,
    available_serial_ports,
    format_serial_ports,
    resolve_serial_port,
)


HTML = r"""<!doctype html>
<html lang="pl">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Meshtastic Diagnostics</title>
  <style>
    :root {
      color-scheme: dark;
      --bg: #101214;
      --panel: #181b1f;
      --panel-2: #20242a;
      --text: #eef2f3;
      --muted: #9aa5ad;
      --line: #343b44;
      --accent: #5cc8a7;
      --accent-2: #86a8ff;
      --warn: #f2c36b;
      --bad: #ff7a7a;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      background: var(--bg);
      color: var(--text);
      font: 14px/1.4 "Segoe UI", system-ui, sans-serif;
      display: grid;
      grid-template-rows: auto minmax(0, 1fr);
      height: 100vh;
      overflow: hidden;
    }
    header {
      z-index: 3;
      display: grid;
      grid-template-columns: 1fr auto;
      gap: 16px;
      align-items: center;
      padding: 14px 18px;
      background: #111417;
      border-bottom: 1px solid var(--line);
    }
    h1 {
      margin: 0;
      font-size: 18px;
      font-weight: 650;
    }
    .status {
      display: flex;
      flex-wrap: wrap;
      gap: 10px;
      color: var(--muted);
      font-size: 13px;
      justify-content: flex-end;
    }
    .dot {
      width: 9px;
      height: 9px;
      border-radius: 50%;
      display: inline-block;
      background: var(--bad);
      margin-right: 6px;
    }
    .dot.ok { background: var(--accent); }
    main {
      display: grid;
      grid-template-columns: minmax(330px, 420px) minmax(520px, 1fr);
      gap: 16px;
      padding: 16px;
      max-width: 1480px;
      margin: 0 auto;
    }
    section {
      background: var(--panel);
      border: 1px solid var(--line);
      border-radius: 8px;
      overflow: hidden;
    }
    .stack {
      display: grid;
      gap: 16px;
      align-content: start;
    }
    .section-head {
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 12px;
      padding: 12px 14px;
      border-bottom: 1px solid var(--line);
      background: var(--panel-2);
    }
    h2 {
      margin: 0;
      font-size: 14px;
      font-weight: 650;
    }
    .content { padding: 14px; }
    .controls {
      display: grid;
      grid-template-columns: 1fr;
      gap: 10px;
    }
    input, select {
      width: 100%;
      padding: 10px 11px;
      color: var(--text);
      background: #0f1215;
      border: 1px solid var(--line);
      border-radius: 6px;
      outline: none;
      font: inherit;
    }
    input:focus, select:focus { border-color: var(--accent); }
    .send-row {
      display: grid;
      grid-template-columns: minmax(0, 1fr) 96px;
      gap: 8px;
      padding: 10px;
      border-top: 1px solid var(--line);
      background: var(--panel-2);
    }
    .send-row input {
      min-width: 0;
    }
    .buttons {
      display: grid;
      grid-template-columns: repeat(3, minmax(0, 1fr));
      gap: 8px;
    }
    button {
      min-height: 38px;
      border: 1px solid var(--line);
      border-radius: 6px;
      background: #222831;
      color: var(--text);
      font: inherit;
      cursor: pointer;
    }
    button:active:not(:disabled) {
      border-color: #347c6c;
      background: #1d5a4c;
    }
    button:hover:not(:disabled) { filter: brightness(1.1); }
    button:disabled {
      cursor: wait;
      color: #737d86;
      background: #181c21;
      border-color: #293039;
      filter: none;
    }
    .cooldown {
      min-height: 20px;
      color: var(--warn);
      font-size: 13px;
      font-variant-numeric: tabular-nums;
    }
    .metrics {
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 10px;
    }
    .metric {
      padding: 12px;
      background: #12161a;
      border: 1px solid var(--line);
      border-radius: 8px;
    }
    .metric span {
      display: block;
      color: var(--muted);
      font-size: 12px;
    }
    .metric strong {
      display: block;
      margin-top: 4px;
      font-size: 24px;
      line-height: 1.1;
    }
    table {
      width: 100%;
      border-collapse: collapse;
    }
    th, td {
      padding: 8px 9px;
      border-bottom: 1px solid #293039;
      text-align: left;
      white-space: nowrap;
      font-variant-numeric: tabular-nums;
    }
    th {
      color: var(--muted);
      font-size: 12px;
      font-weight: 600;
      background: #15191e;
    }
    td.type { color: var(--accent-2); }
    td.good { color: var(--accent); }
    .scroll {
      overflow: auto;
      max-height: 360px;
    }
    .response {
      display: grid;
      gap: 10px;
      padding: 14px;
    }
    .packet-line {
      display: flex;
      flex-wrap: wrap;
      gap: 10px;
      color: var(--muted);
      font-family: Consolas, "Cascadia Mono", monospace;
    }
    .packet-line b { color: var(--text); }
    .detail-grid {
      display: grid;
      grid-template-columns: repeat(5, minmax(100px, 1fr));
      gap: 8px;
    }
    .detail {
      padding: 9px;
      border-radius: 6px;
      background: #12161a;
      border: 1px solid #293039;
      overflow-wrap: anywhere;
      min-width: 0;
    }
    .detail span {
      display: block;
      color: var(--muted);
      font-size: 11px;
    }
    .detail a {
      color: var(--accent);
      text-decoration: none;
      margin-left: 6px;
    }
    .neighbors {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
      gap: 8px;
    }
    .neighbor {
      padding: 8px;
      background: #12161a;
      border: 1px solid #293039;
      border-radius: 6px;
      font-family: Consolas, "Cascadia Mono", monospace;
    }
    .trace {
      display: grid;
      gap: 8px;
    }
    .trace-title {
      color: var(--muted);
      font-size: 12px;
      font-weight: 600;
    }
    .trace-path {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 8px;
    }
    .trace-node,
    .trace-snr {
      border: 1px solid #293039;
      border-radius: 6px;
      background: #12161a;
      font-family: Consolas, "Cascadia Mono", monospace;
      font-variant-numeric: tabular-nums;
    }
    .trace-node {
      padding: 8px 10px;
      color: var(--text);
      font-weight: 650;
    }
    .trace-snr {
      padding: 5px 8px;
      color: var(--accent);
      font-size: 12px;
    }
    .trace-arrow {
      color: var(--muted);
    }
    .empty {
      color: var(--muted);
      padding: 18px 14px;
    }
    .message {
      color: var(--muted);
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }
    .text-message {
      display: grid;
      gap: 4px;
      padding: 10px 12px;
      border-bottom: 1px solid #293039;
    }
    .text-message:last-child {
      border-bottom: 0;
    }
    .text-meta {
      display: flex;
      flex-wrap: wrap;
      gap: 10px;
      color: var(--muted);
      font: 12px Consolas, "Cascadia Mono", monospace;
    }
    .text-body {
      color: var(--text);
      overflow-wrap: anywhere;
      white-space: pre-wrap;
    }
    .network {
      padding: 0;
    }
    .network-section {
      grid-column: 1 / -1;
    }
    .topology-tools {
      display: flex;
      align-items: center;
      gap: 8px;
      margin-left: auto;
    }
    .topology-tools span {
      color: var(--muted);
      font-size: 12px;
      white-space: nowrap;
    }
    .topology-tools select {
      width: auto;
      min-width: 118px;
      padding: 7px 9px;
      font-size: 13px;
    }
    .network-wrap {
      display: grid;
      grid-template-columns: minmax(0, 1fr) minmax(240px, 320px);
      height: 100%;
      min-height: 0;
    }
    .network-canvas {
      width: 100%;
      height: 100%;
      min-height: 0;
      overflow: auto;
      background: #0f1215;
      border-right: 1px solid var(--line);
    }
    .network-canvas svg {
      display: block;
      width: var(--network-width, 1400px);
      height: var(--network-height, 1280px);
      max-width: none;
    }
    .net-link {
      fill: none;
      stroke-linecap: round;
      opacity: 0.78;
    }
    .net-link.muted {
      opacity: 0.22;
    }
    .net-node circle {
      stroke: #0f1215;
      stroke-width: 3;
      cursor: pointer;
    }
    .net-node text {
      fill: var(--text);
      font: 12px Consolas, "Cascadia Mono", monospace;
      text-anchor: middle;
      pointer-events: none;
    }
    .net-node .node-label-bg {
      fill: #111417;
      stroke: #293039;
      stroke-width: 1;
      opacity: 0.9;
    }
    .net-node.selected circle {
      stroke: var(--warn);
      stroke-width: 5;
    }
    .network-side {
      display: grid;
      grid-template-rows: auto minmax(0, 1fr) minmax(0, 1fr);
      gap: 10px;
      padding: 12px;
      height: var(--network-height, 1280px);
      min-height: 0;
      overflow: hidden;
      background: #12161a;
    }
    .network-side h3 {
      margin: 0;
      font-size: 13px;
    }
    .network-title {
      display: grid;
      grid-template-columns: minmax(0, 1fr) auto;
      gap: 8px;
      align-items: center;
    }
    .network-title h3 {
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }
    .copy-node {
      min-height: 30px;
      padding: 0 9px;
      font-size: 12px;
      white-space: nowrap;
    }
    .network-detail {
      display: grid;
      align-content: start;
      gap: 8px;
      min-width: 0;
      min-height: 0;
      overflow: auto;
      padding-right: 2px;
    }
    .network-row {
      display: grid;
      gap: 2px;
      padding: 8px;
      border: 1px solid #293039;
      border-radius: 6px;
      background: #0f1215;
      overflow-wrap: anywhere;
    }
    .network-row span {
      color: var(--muted);
      font-size: 11px;
    }
    .network-links {
      min-height: 0;
      overflow: auto;
      border-top: 1px solid #293039;
      padding-top: 8px;
      padding-right: 2px;
    }
    .link-group {
      display: grid;
      gap: 8px;
      margin-bottom: 12px;
    }
    .link-group h4 {
      margin: 0;
      color: var(--muted);
      font-size: 11px;
      font-weight: 650;
      letter-spacing: 0.04em;
      text-transform: uppercase;
    }
    .app-shell {
      display: grid;
      grid-template-columns: 184px minmax(0, 1fr);
      gap: 0;
      height: 100%;
      min-height: 0;
      max-width: none;
      padding: 0;
      margin: 0;
      overflow: hidden;
    }
    .side-panel {
      min-height: 0;
      overflow: hidden;
      background: #12161a;
      border-right: 1px solid var(--line);
    }
    .side-panel {
      position: relative;
    }
    .nav {
      display: grid;
      gap: 6px;
      padding: 18px 10px 14px;
    }
    .nav-label {
      padding: 12px 6px 4px;
      color: var(--muted);
      font-size: 11px;
      letter-spacing: 0.04em;
      text-transform: uppercase;
    }
    .nav-button {
      display: flex;
      align-items: center;
      min-height: 36px;
      padding: 0 10px;
      border-radius: 6px;
      border: 1px solid transparent;
      background: transparent;
      color: var(--muted);
      text-align: left;
    }
    .nav-button.active {
      color: var(--text);
      background: #17352f;
      border-color: #245d51;
    }
    .sidebar-foot {
      position: absolute;
      left: 0;
      bottom: 0;
      width: 184px;
      padding: 14px 15px;
      color: var(--muted);
      border-top: 1px solid var(--line);
      background: #12161a;
      font-size: 12px;
    }
    .sidebar-foot span {
      display: flex;
      align-items: center;
      min-height: 22px;
    }
    .view-shell {
      min-width: 0;
      min-height: 0;
      display: grid;
      grid-template-rows: auto minmax(0, 1fr);
      overflow: hidden;
      background: #0f1215;
    }
    .view-toolbar {
      display: flex;
      align-items: center;
      gap: 12px;
      min-height: 56px;
      padding: 10px 14px;
      border-bottom: 1px solid var(--line);
      background: #14191e;
    }
    .view-toolbar h2 {
      font-size: 16px;
      margin-right: auto;
    }
    .view-panel {
      display: none;
      min-height: 0;
      overflow: hidden;
      padding: 12px;
    }
    .view-panel.active {
      display: block;
    }
    .dashboard-grid {
      display: grid;
      grid-template-rows: auto minmax(0, 1fr);
      gap: 12px;
      height: 100%;
      min-height: 0;
    }
    .dashboard-top,
    .dashboard-bottom {
      min-height: 0;
      display: grid;
      gap: 12px;
    }
    .dashboard-top {
      grid-template-columns: minmax(0, 1fr) minmax(260px, 320px);
      align-items: stretch;
    }
    .dashboard-bottom {
      grid-template-columns: minmax(0, 1fr) repeat(2, minmax(260px, 320px));
    }
    .wide {
      grid-column: 1 / -1;
    }
    .panel-fill {
      height: 100%;
      min-height: 0;
      display: grid;
      grid-template-rows: auto minmax(0, 1fr);
    }
    .panel-fill .scroll,
    .view-panel .scroll {
      max-height: none;
      min-height: 0;
      overflow: auto;
    }
    .panel-fill .response {
      min-height: 0;
      overflow: auto;
    }
    .text-panel {
      grid-template-rows: auto minmax(0, 1fr) auto;
    }
    .full-view {
      height: 100%;
      min-height: 0;
    }
    .full-view.network-section {
      border: 0;
      background: transparent;
    }
    .full-view .network,
    .full-view .network-wrap,
    .full-view .network-canvas {
      height: 100%;
      min-height: 0;
    }
    .full-view .network-wrap {
      grid-template-columns: minmax(0, 1fr) minmax(250px, 320px);
    }
    .full-view .network-side {
      height: 100%;
      min-height: 0;
    }
    .view-panel section {
      min-height: 0;
    }
    .request-view {
      height: 100%;
      min-height: 0;
      display: grid;
      grid-template-columns: minmax(320px, 420px) minmax(0, 1fr);
      grid-template-rows: auto minmax(0, 1fr);
      gap: 12px;
    }
    .request-top {
      min-height: 0;
      display: grid;
      grid-template-columns: minmax(320px, 420px) minmax(0, 1fr);
      gap: 12px;
      grid-column: 1 / -1;
    }
    .response-view,
    .request-view .panel-fill {
      height: 100%;
      min-height: 0;
      display: grid;
      grid-template-rows: auto minmax(0, 1fr);
    }
    .response-view .response {
      min-height: 0;
      overflow: auto;
    }
    @media (max-width: 980px) {
      main.app-shell { grid-template-columns: 1fr; height: auto; overflow: visible; }
      body { overflow: auto; }
      header { grid-template-columns: 1fr; }
      .status { justify-content: flex-start; }
      .detail-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
      .section-head { flex-wrap: wrap; align-items: flex-start; }
      .topology-tools { width: 100%; margin-left: 0; justify-content: flex-start; }
      .network-wrap { grid-template-columns: 1fr; height: auto; }
      .network-canvas { border-right: 0; border-bottom: 1px solid var(--line); }
      .network-side { height: auto; max-height: var(--network-height, 1280px); }
      .side-panel,
      .view-shell { overflow: visible; }
      .sidebar-foot { position: static; width: auto; }
      .dashboard-grid,
      .request-view { grid-template-columns: 1fr; height: auto; }
      .dashboard-top,
      .dashboard-bottom { grid-template-columns: 1fr; }
      .request-top { grid-template-columns: 1fr; }
      .view-panel { display: block; overflow: visible; }
    }
  </style>
</head>
<body>
  <header>
    <h1>Meshtastic Network Monitor</h1>
    <div class="status">
      <span id="port">Port: -</span>
      <span id="uptime">Uptime: -</span>
      <span id="pending">Pending: none</span>
    </div>
  </header>

  <main class="app-shell">
    <aside class="side-panel">
      <nav class="nav">
        <div class="nav-label">Monitor</div>
        <button class="nav-button active" type="button" data-view="topology">Topology</button>
        <button class="nav-button" type="button" data-view="dashboard">Dashboard</button>
        <div class="nav-label">Tools</div>
        <button class="nav-button" type="button" data-view="requests">Requests</button>
      </nav>
      <div class="sidebar-foot">
        <span><i id="liveDot" class="dot"></i><span id="liveText">Online: connecting</span></span>
        <span><i id="serialDot" class="dot"></i><span id="serialText">Connected: waiting</span></span>
      </div>
    </aside>

    <div class="view-shell">
      <div class="view-toolbar">
        <h2 id="viewTitle">Network Topology</h2>
        <div class="topology-tools">
          <span>Range</span>
          <select id="networkRange">
            <option value="hour">Hour</option>
            <option value="day" selected>Day</option>
            <option value="week">Week</option>
            <option value="all">All</option>
          </select>
        </div>
        <span class="message" id="networkMeta"></span>
      </div>

      <section class="view-panel active" data-view-panel="topology">
        <div class="full-view network-section">
          <div id="networkBody" class="network"></div>
        </div>
      </section>

      <section class="view-panel" data-view-panel="dashboard">
        <div class="dashboard-grid">
          <div class="dashboard-top">
            <section class="panel-fill">
              <div class="section-head"><h2>Last Packet</h2></div>
              <div id="lastBody" class="response"></div>
            </section>

            <section>
              <div class="section-head"><h2>Stats</h2></div>
              <div class="content metrics">
                <div class="metric"><span>RX packets</span><strong id="total">0</strong></div>
                <div class="metric"><span>Logged</span><strong id="logged">0</strong></div>
                <div class="metric"><span>Ports</span><strong id="portsCount">0</strong></div>
                <div class="metric"><span>Nodes</span><strong id="nodesCount">0</strong></div>
              </div>
            </section>
          </div>

          <div class="dashboard-bottom">
            <section class="panel-fill">
              <div class="section-head"><h2>Recent Packets</h2></div>
              <div class="scroll">
                <table>
                  <thead>
                    <tr><th>Time</th><th>From</th><th>To</th><th>Type</th><th>SNR</th><th>RSSI</th></tr>
                  </thead>
                  <tbody id="recentBody"></tbody>
                </table>
              </div>
            </section>

            <section class="panel-fill">
              <div class="section-head"><h2>Packets By Port</h2></div>
              <div class="scroll"><table><tbody id="portsBody"></tbody></table></div>
            </section>

            <section class="panel-fill">
              <div class="section-head"><h2>Top Source Nodes</h2></div>
              <div class="scroll"><table><tbody id="nodesBody"></tbody></table></div>
            </section>
          </div>
        </div>
      </section>

      <section class="view-panel" data-view-panel="requests">
        <div class="request-view">
          <div class="request-top">
            <section>
              <div class="section-head">
                <h2>Requests</h2>
                <span class="message" id="lastAction"></span>
              </div>
              <div class="content controls">
                <input id="nodeId" value="" spellcheck="false" placeholder="Node ID, for example cd78121c">
                <div class="buttons">
                  <button data-command="t">Telemetry</button>
                  <button data-command="n">Neighbor</button>
                  <button data-command="r">Traceroute</button>
                </div>
                <div id="cooldown" class="cooldown"></div>
              </div>
            </section>

            <section class="panel-fill">
              <div class="section-head">
                <h2>Last Response</h2>
                <span class="message" id="responseMeta"></span>
              </div>
              <div id="responseBody" class="response"></div>
            </section>
          </div>

          <section class="panel-fill text-panel wide">
            <div class="section-head"><h2>Text Messages</h2></div>
            <div id="textMessagesBody" class="scroll"></div>
            <form id="textSendForm" class="send-row">
              <input id="textMessageInput" spellcheck="true" autocomplete="off" placeholder="Message text">
              <button id="textSendButton" type="submit">Send</button>
            </form>
          </section>
        </div>
      </section>
    </div>
  </main>

  <script>
    const $ = (id) => document.getElementById(id);
    const fmt = (v, suffix = "") => v === null || v === undefined ? "-" : `${v}${suffix}`;
    const timePart = (ts) => ts ? ts.slice(11, 19) : "-";
    const COOLDOWN_MS = 30000;
    const NETWORK_RANGES = {
      hour: {label: "last hour", ms: 60 * 60 * 1000},
      day: {label: "last day", ms: 24 * 60 * 60 * 1000},
      week: {label: "last week", ms: 7 * 24 * 60 * 60 * 1000},
      all: {label: "all time", ms: null},
    };
    let cooldownUntil = 0;
    let cooldownTimer = null;
    let commandInFlight = false;
    let selectedNode = null;
    let networkRange = "day";
    let activeView = "topology";
    const VIEW_TITLES = {
      topology: "Network Topology",
      dashboard: "Dashboard",
      requests: "Requests",
    };

    function switchView(view) {
      activeView = view;
      document.querySelectorAll("[data-view-panel]").forEach(panel => {
        panel.classList.toggle("active", panel.dataset.viewPanel === view);
      });
      document.querySelectorAll(".nav-button[data-view]").forEach(btn => {
        btn.classList.toggle("active", btn.dataset.view === view);
      });
      $("viewTitle").textContent = VIEW_TITLES[view] || "Dashboard";
      document.querySelector(".topology-tools").style.display = view === "topology" ? "flex" : "none";
      $("networkMeta").style.display = view === "topology" ? "" : "none";
    }

    async function sendCommand(kind) {
      if (commandInFlight || Date.now() < cooldownUntil) return;
      const node = $("nodeId").value.trim();
      if (!node) return;
      commandInFlight = true;
      try {
        const res = await fetch("/api/command", {
          method: "POST",
          headers: {"content-type": "application/json"},
          body: JSON.stringify({command: `${kind} ${node}`})
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
          $("lastAction").textContent = `Command failed: HTTP ${res.status}`;
          return;
        }
        if (!data.ok) {
          $("lastAction").textContent = "Command rejected";
          return;
        }
        startCooldown();
      } catch (err) {
        $("lastAction").textContent = "Command failed";
      } finally {
        commandInFlight = false;
        await refresh();
      }
    }

    async function sendTextMessage() {
      const input = $("textMessageInput");
      const button = $("textSendButton");
      const message = input.value.trim();
      if (!message) return;
      button.disabled = true;
      try {
        const res = await fetch("/api/command", {
          method: "POST",
          headers: {"content-type": "application/json"},
          body: JSON.stringify({command: `m ${message}`})
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
          $("lastAction").textContent = `Message failed: HTTP ${res.status}`;
          return;
        }
        if (!data.ok) {
          $("lastAction").textContent = "Message rejected";
          return;
        }
        input.value = "";
        $("lastAction").textContent = "Message accepted";
      } catch (err) {
        $("lastAction").textContent = "Message failed";
      } finally {
        button.disabled = false;
        input.focus();
        await refresh();
      }
    }

    function startCooldown() {
      cooldownUntil = Date.now() + COOLDOWN_MS;
      updateCooldown();
      if (cooldownTimer) clearInterval(cooldownTimer);
      cooldownTimer = setInterval(updateCooldown, 250);
    }

    function updateCooldown() {
      const remaining = Math.ceil((cooldownUntil - Date.now()) / 1000);
      const locked = remaining > 0;
      document.querySelectorAll("button[data-command]").forEach(btn => {
        btn.disabled = locked;
      });
      $("nodeId").disabled = locked;
      $("cooldown").textContent = locked
        ? `Next request in ${remaining}s`
        : "";
      if (!locked && cooldownTimer) {
        clearInterval(cooldownTimer);
        cooldownTimer = null;
      }
    }

    function tableRows(items, valueClass = "") {
      if (!items || !items.length) return `<tr><td class="empty" colspan="2">No data yet</td></tr>`;
      return items.map(([name, count]) => `<tr><td>${name}</td><td class="${valueClass}">${count}</td></tr>`).join("");
    }

    function renderPacket(packet) {
      if (!packet) return `<div class="empty">No packet yet</div>`;
      const device = packet.device;
      const environment = packet.environment;
      const power = packet.power;
      const localStats = packet.local_stats;
      const position = packet.position;
      const nodeinfo = packet.nodeinfo;
      const routing = packet.routing;
      const neighbor = packet.neighborinfo;
      const route = packet.traceroute && packet.traceroute.route || [];
      const backRoute = packet.traceroute && packet.traceroute.back_route || [];
      let html = `
        <div class="packet-line">
          <b>${packet.from}</b><span>to</span><b>${packet.to}</b>
          <span>${packet.type}</span><span>${packet.ts || ""}</span>
        </div>
        <div class="detail-grid">
          <div class="detail"><span>SNR</span>${fmt(packet.rx_snr)}</div>
          <div class="detail"><span>RSSI</span>${fmt(packet.rx_rssi)}</div>
          <div class="detail"><span>Hop limit</span>${fmt(packet.hop_limit)}</div>
          <div class="detail"><span>Hop start</span>${fmt(packet.hop_start)}</div>
          <div class="detail"><span>Relay</span>${fmt(packet.relay_node)}</div>
        </div>`;
      if (device) {
        html += `<div class="detail-grid">
          <div class="detail"><span>Battery</span>${fmt(device.battery, "%")}</div>
          <div class="detail"><span>Voltage</span>${fmt(device.voltage, "V")}</div>
          <div class="detail"><span>Uptime</span>${fmt(device.uptime_seconds, "s")}</div>
          <div class="detail"><span>Ch util</span>${fmt(device.channel_utilization, "%")}</div>
          <div class="detail"><span>Air TX</span>${fmt(device.air_util_tx, "%")}</div>
        </div>`;
      }
      if (environment) {
        html += `<div class="detail-grid">
          <div class="detail"><span>Temp</span>${fmt(environment.temperature, "C")}</div>
          <div class="detail"><span>Humidity</span>${fmt(environment.relative_humidity, "%")}</div>
          <div class="detail"><span>Pressure</span>${fmt(environment.barometric_pressure, "hPa")}</div>
          <div class="detail"><span>Voltage</span>${fmt(environment.voltage, "V")}</div>
          <div class="detail"><span>Current</span>${fmt(environment.current, "mA")}</div>
        </div>`;
      }
      if (power) {
        html += `<div class="detail-grid">` + Object.entries(power).map(
          ([key, value]) => `<div class="detail"><span>${key.replaceAll("_", " ")}</span>${fmt(value)}</div>`
        ).join("") + `</div>`;
      }
      if (localStats) {
        html += `<div class="detail-grid">` + Object.entries(localStats).map(
          ([key, value]) => `<div class="detail"><span>${key.replaceAll("_", " ")}</span>${fmt(value)}</div>`
        ).join("") + `</div>`;
      }
      if (position) {
        const lat = position.latitude;
        const lon = position.longitude;
        const map = lat !== null && lat !== undefined && lon !== null && lon !== undefined
          ? `<a href="https://www.openstreetmap.org/?mlat=${lat}&mlon=${lon}#map=13/${lat}/${lon}" target="_blank" rel="noreferrer">map</a>`
          : "";
        html += `<div class="detail-grid">
          <div class="detail"><span>Latitude</span>${fmt(lat)}</div>
          <div class="detail"><span>Longitude</span>${fmt(lon)} ${map}</div>
          <div class="detail"><span>Altitude</span>${fmt(position.altitude, "m")}</div>
          <div class="detail"><span>Source</span>${fmt(position.location_source)}</div>
          <div class="detail"><span>Precision</span>${fmt(position.precision_bits, " bits")}</div>
          <div class="detail"><span>PDOP</span>${fmt(position.pdop)}</div>
          <div class="detail"><span>Speed</span>${fmt(position.ground_speed)}</div>
          <div class="detail"><span>Track</span>${fmt(position.ground_track)}</div>
          <div class="detail"><span>Sats</span>${fmt(position.sats_in_view)}</div>
        </div>`;
      }
      if (nodeinfo) {
        html += `<div class="detail-grid">
          <div class="detail"><span>ID</span>${fmt(nodeinfo.id)}</div>
          <div class="detail"><span>Short name</span>${fmt(nodeinfo.short_name)}</div>
          <div class="detail"><span>Long name</span>${fmt(nodeinfo.long_name)}</div>
          <div class="detail"><span>Hardware</span>${fmt(nodeinfo.hw_model)}</div>
          <div class="detail"><span>Role</span>${fmt(nodeinfo.role)}</div>
          <div class="detail"><span>Unmessagable</span>${fmt(nodeinfo.is_unmessagable)}</div>
        </div>`;
      }
      if (routing) {
        html += `<div class="detail-grid">
          <div class="detail"><span>Routing error</span>${fmt(routing.error_reason)}</div>
          <div class="detail"><span>Route entries</span>${(routing.route || []).length}</div>
        </div>`;
      }
      if (neighbor) {
        const neighbors = neighbor.neighbors || [];
        html += `<div class="packet-line">
          <span>Neighbor node</span><b>${neighbor.node_id}</b>
          <span>last sent by</span><b>${neighbor.last_sent_by_id}</b>
          <span>${neighbors.length} neighbors</span>
        </div>`;
        html += `<div class="neighbors">` + neighbors.slice(0, 12).map(
          n => `<div class="neighbor">${n.node_id}<br>SNR ${fmt(n.snr)}</div>`
        ).join("") + `</div>`;
      }
      if (packet.traceroute) {
        html += renderTracePath("Route towards", route, packet.traceroute.snr_towards || []);
        html += renderTracePath("Route back", backRoute, packet.traceroute.snr_back || []);
      }
      return html;
    }

    function renderRecent(items) {
      if (!items || !items.length) return `<tr><td class="empty" colspan="6">Waiting for packets</td></tr>`;
      return items.map(p => `<tr>
        <td>${timePart(p.ts)}</td><td>${p.from}</td><td>${p.to}</td>
        <td class="type">${p.type}</td><td class="good">${fmt(p.rx_snr)}</td><td>${fmt(p.rx_rssi)}</td>
      </tr>`).join("");
    }

    function escapeHtml(value) {
      return String(value ?? "")
        .replaceAll("&", "&amp;")
        .replaceAll("<", "&lt;")
        .replaceAll(">", "&gt;")
        .replaceAll('"', "&quot;")
        .replaceAll("'", "&#039;");
    }

    function renderTextMessages(items) {
      if (!items || !items.length) {
        return `<div class="empty">No text messages yet</div>`;
      }
      return items.map(item => {
        const msg = item.text_message || {};
        const direction = item.direction === "tx" ? "TX" : "RX";
        const status = item.send_status ? ` ${item.send_status}` : "";
        const packetId = item.packet_id !== null && item.packet_id !== undefined
          ? `<span>ID ${escapeHtml(item.packet_id)}</span>`
          : "";
        const reply = msg.reply_id !== null && msg.reply_id !== undefined
          ? `<span>Reply to ${escapeHtml(msg.reply_id)}</span>`
          : "";
        return `<div class="text-message">
          <div class="text-meta">
            <span>${timePart(item.ts)}</span>
            <span>${direction}${status}</span>
            ${packetId}
            <span>${item.from} -> ${item.to}</span>
            ${reply}
            <span>SNR ${fmt(item.rx_snr)}</span>
            <span>RSSI ${fmt(item.rx_rssi)}</span>
          </div>
          <div class="text-body">${escapeHtml(msg.text || "")}</div>
        </div>`;
      }).join("");
    }

    function linkSourceColor(source) {
      if (source === "neighborinfo") return "#5cc8a7";
      if (source === "traceroute") return "#86a8ff";
      return "#9aa5ad";
    }

    function linkMarkerId(source) {
      if (source === "neighborinfo") return "arrow-neighborinfo";
      if (source === "traceroute") return "arrow-traceroute";
      return "arrow-default";
    }

    function linkSourceLabel(source) {
      if (source === "neighborinfo") return "NEIGHBORINFO";
      if (source === "traceroute") return "TRACEROUTE";
      return source || "LINK";
    }

    function nodeDataType(node) {
      if (node.position) return "POSITION";
      if (node.device || node.environment || node.power || node.local_stats) return "TELEMETRY";
      if (node.short_name || node.long_name || node.hw_model) return "NODEINFO";
      return "SEEN";
    }

    function nodeColor(node) {
      const type = nodeDataType(node);
      if (type === "POSITION") return "#5cc8a7";
      if (type === "TELEMETRY") return "#f2c36b";
      if (type === "NODEINFO") return "#86a8ff";
      return "#59636f";
    }

    function compactNodeLabel(node) {
      return node.short_name || node.long_name || node.id;
    }

    function nodePosition(node) {
      const pos = node.position || {};
      const lat = Number(pos.latitude);
      const lon = Number(pos.longitude);
      if (!Number.isFinite(lat) || !Number.isFinite(lon)) return null;
      return {lat, lon};
    }

    function timestampMs(ts) {
      if (!ts) return null;
      const parsed = Date.parse(ts);
      return Number.isFinite(parsed) ? parsed : null;
    }

    function filterNetworkByRange(rawNodes, rawLinks) {
      const range = NETWORK_RANGES[networkRange] || NETWORK_RANGES.all;
      if (!range.ms) {
        return {
          nodes: rawNodes.slice(),
          links: rawLinks.slice(),
          rangeLabel: range.label,
          totalNodes: rawNodes.length,
          totalLinks: rawLinks.length,
        };
      }
      const cutoff = Date.now() - range.ms;
      const isRecent = (ts) => {
        const value = timestampMs(ts);
        return value !== null && value >= cutoff;
      };
      const links = rawLinks.filter(link => isRecent(link.last_seen));
      const linkedNodeIds = new Set(links.flatMap(link => [link.from, link.to]));
      const nodes = rawNodes.filter(node => isRecent(node.last_seen) || linkedNodeIds.has(node.id));
      return {
        nodes,
        links,
        rangeLabel: range.label,
        totalNodes: rawNodes.length,
        totalLinks: rawLinks.length,
      };
    }

    function renderNetwork(network) {
      const rawNodes = (network && network.nodes || []).slice();
      const rawLinks = (network && network.links || []).slice();
      const filtered = filterNetworkByRange(rawNodes, rawLinks);
      const nodes = filtered.nodes;
      const links = filtered.links;
      if (!rawNodes.length) {
        $("networkMeta").textContent = "";
        return `<div class="empty">No network data yet</div>`;
      }
      if (!nodes.length) {
        $("networkMeta").textContent = `${filtered.rangeLabel}: no nodes or links`;
        return `<div class="empty">No network data in this range</div>`;
      }

      const degree = new Map();
      links.forEach(link => {
        degree.set(link.from, (degree.get(link.from) || 0) + 1);
        degree.set(link.to, (degree.get(link.to) || 0) + 1);
      });
      nodes.sort((a, b) => String(a.id).localeCompare(String(b.id)));
      const connectedNodes = nodes.filter(node => (degree.get(node.id) || 0) > 0);
      const visibleNodes = connectedNodes.length ? connectedNodes : nodes;
      const visibleIds = new Set(visibleNodes.map(node => node.id));
      if (!selectedNode || !visibleIds.has(selectedNode)) selectedNode = visibleNodes[0].id;

      const viewWidth = 1400;
      const marginX = 72;
      const marginTop = 72;
      const marginBottom = 66;
      const selectedLinks = links.filter(link => link.from === selectedNode || link.to === selectedNode);
      const selected = visibleNodes.find(node => node.id === selectedNode) || visibleNodes[0];
      const targetAspect = 2.0;
      const maxColumns = 18;
      const columns = Math.max(1, Math.min(maxColumns, Math.ceil(Math.sqrt(visibleNodes.length * targetAspect))));
      const rows = Math.max(1, Math.ceil(visibleNodes.length / columns));
      const rowGap = Math.max(86, 1180 / columns);
      const gridMinimum = marginTop + marginBottom + (rows - 1) * rowGap;
      const viewHeight = Math.max(gridMinimum, 620);
      const cellW = (viewWidth - marginX * 2) / Math.max(1, columns - 1);
      const positions = new Map();
      visibleNodes.forEach((node, index) => {
        const col = index % columns;
        const row = Math.floor(index / columns);
        const stagger = row % 2 ? cellW * 0.18 : 0;
        positions.set(node.id, {
          x: Math.min(viewWidth - marginX, marginX + col * cellW + stagger),
          y: marginTop + row * rowGap,
        });
      });

      const visibleLinks = links
        .filter(link => visibleIds.has(link.from) && visibleIds.has(link.to));
      const selectedNeighborIds = new Set(
        selectedLinks
          .filter(link => visibleIds.has(link.from) && visibleIds.has(link.to))
          .flatMap(link => [link.from, link.to])
      );
      const linkSvg = visibleLinks.map((link, index) => {
        const a = positions.get(link.from);
        const b = positions.get(link.to);
        const isRelated = link.from === selectedNode || link.to === selectedNode;
        const width = Math.max(1.4, Math.min(5, 2 + ((link.snr ?? -10) + 10) / 8));
        const curve = ((index % 7) - 3) * 8;
        const mx = (a.x + b.x) / 2 + curve;
        const my = (a.y + b.y) / 2 - curve;
        return `<path class="net-link ${isRelated ? "" : "muted"}" d="M ${a.x.toFixed(1)} ${a.y.toFixed(1)} Q ${mx.toFixed(1)} ${my.toFixed(1)} ${b.x.toFixed(1)} ${b.y.toFixed(1)}" stroke="${linkSourceColor(link.source)}" stroke-width="${width.toFixed(1)}" marker-end="url(#${linkMarkerId(link.source)})">
          <title>${escapeHtml(link.from)} -> ${escapeHtml(link.to)} SNR ${fmt(link.snr)} dB ${escapeHtml(linkSourceLabel(link.source))}</title>
        </path>`;
      }).join("");

      const nodeSvg = visibleNodes.map(node => {
        const pos = positions.get(node.id);
        const isSelected = node.id === selectedNode;
        const isRelated = selectedNeighborIds.has(node.id);
        const radius = Math.max(12, Math.min(24, 12 + (degree.get(node.id) || 0)));
        const label = compactNodeLabel(node);
        return `<g class="net-node ${isSelected ? "selected" : ""}" data-node="${escapeHtml(node.id)}" opacity="${isSelected || isRelated ? "1" : "0.58"}">
          <circle cx="${pos.x.toFixed(1)}" cy="${pos.y.toFixed(1)}" r="${radius}" fill="${nodeColor(node)}"></circle>
          <rect class="node-label-bg" x="${(pos.x - 45).toFixed(1)}" y="${(pos.y + radius + 5).toFixed(1)}" width="90" height="20" rx="4"></rect>
          <text x="${pos.x.toFixed(1)}" y="${(pos.y + radius + 19).toFixed(1)}">${escapeHtml(label).slice(0, 12)}</text>
          <title>${escapeHtml(node.id)} ${nodeDataType(node)}</title>
        </g>`;
      }).join("");

      $("networkMeta").textContent = connectedNodes.length
        ? `${filtered.rangeLabel}: ${visibleNodes.length}/${filtered.totalNodes} connected nodes, ${visibleLinks.length} visible links, ${links.length}/${filtered.totalLinks} total links`
        : `${filtered.rangeLabel}: ${visibleNodes.length}/${filtered.totalNodes} nodes seen, waiting for neighborinfo/traceroute links`;
      return `<div class="network-wrap" style="--network-width: ${viewWidth}px; --network-height: ${viewHeight}px">
        <div class="network-canvas">
          <svg viewBox="0 0 ${viewWidth} ${viewHeight}" preserveAspectRatio="xMidYMin meet" role="img">
            <defs>
              <marker id="arrow-neighborinfo" markerWidth="16" markerHeight="16" refX="14" refY="8" orient="auto" markerUnits="userSpaceOnUse">
                <path d="M 0 0 L 16 8 L 0 16 z" fill="${linkSourceColor("neighborinfo")}"></path>
              </marker>
              <marker id="arrow-traceroute" markerWidth="16" markerHeight="16" refX="14" refY="8" orient="auto" markerUnits="userSpaceOnUse">
                <path d="M 0 0 L 16 8 L 0 16 z" fill="${linkSourceColor("traceroute")}"></path>
              </marker>
              <marker id="arrow-default" markerWidth="16" markerHeight="16" refX="14" refY="8" orient="auto" markerUnits="userSpaceOnUse">
                <path d="M 0 0 L 16 8 L 0 16 z" fill="${linkSourceColor("")}"></path>
              </marker>
            </defs>
            ${linkSvg}
            ${nodeSvg}
          </svg>
        </div>
        <div class="network-side">
          ${renderNetworkDetails(selected, selectedLinks)}
        </div>
      </div>`;
    }

    function renderNetworkDetails(node, links) {
      if (!node) return `<div class="empty">No node selected</div>`;
      const device = node.device || {};
      const env = node.environment || {};
      const power = node.power || {};
      const pos = nodePosition(node);
      const rows = [
        ["Node", node.id],
        ["Name", [node.short_name, node.long_name].filter(Boolean).join(" / ") || "-"],
        ["Data", nodeDataType(node)],
        ["Last seen", node.last_seen || "-"],
        ["Packets", node.packet_count || 0],
        ["Latitude", pos ? pos.lat.toFixed(6) : "-"],
        ["Longitude", pos ? pos.lon.toFixed(6) : "-"],
        ["Battery", device.battery !== undefined ? `${device.battery}%` : "-"],
        ["Voltage", device.voltage !== undefined ? `${device.voltage}V` : (env.voltage !== undefined ? `${env.voltage}V` : "-")],
        ["Temp", env.temperature !== undefined ? `${env.temperature}C` : "-"],
        ["Humidity", env.relative_humidity !== undefined ? `${env.relative_humidity}%` : "-"],
        ["Channel", device.channel_utilization !== undefined ? `${device.channel_utilization}%` : "-"],
        ["Air TX", device.air_util_tx !== undefined ? `${device.air_util_tx}%` : "-"],
      ];
      const renderLinkRows = (items, emptyText) => items
        .sort((a, b) => (b.snr ?? -999) - (a.snr ?? -999))
        .map(link => `<div class="network-row" style="border-left-color: ${linkSourceColor(link.source)}; border-left-width: 4px;">
          <span>${escapeHtml(linkSourceLabel(link.source))}</span>
          <b>${escapeHtml(link.from)} -> ${escapeHtml(link.to)}</b>
          <span>SNR ${fmt(link.snr)} dB, samples ${fmt(link.samples)}</span>
        </div>`)
        .join("") || `<div class="empty">${emptyText}</div>`;
      const incomingLinks = links.filter(link => link.to === node.id);
      const outgoingLinks = links.filter(link => link.from === node.id);
      const linkRows = `<div class="link-group">
          <h4>Incoming</h4>
          ${renderLinkRows(incomingLinks, "No incoming links")}
        </div>
        <div class="link-group">
          <h4>Outgoing</h4>
          ${renderLinkRows(outgoingLinks, "No outgoing links")}
        </div>`;
      return `<div class="network-title">
          <h3>${escapeHtml(compactNodeLabel(node))}</h3>
          <button class="copy-node" data-node="${escapeHtml(node.id)}" type="button">Copy ID</button>
        </div>
        <div class="network-detail">
          ${rows.map(([label, value]) => `<div class="network-row"><span>${escapeHtml(label)}</span><b>${escapeHtml(value)}</b></div>`).join("")}
        </div>
        <div class="network-links">${linkRows}</div>`;
    }

    function renderTracePath(title, nodes, snrs) {
      if ((!nodes || !nodes.length) && (!snrs || !snrs.length)) return "";
      const values = snrs || [];
      const parts = [];
      if (!nodes || !nodes.length) {
        values.forEach((value, index) => {
          const label = values.length === 1 ? "link" : `snr ${index + 1}`;
          parts.push(`<span class="trace-snr">${label} ${fmt(value)} dB</span>`);
        });
        return `<div class="trace">
          <div class="trace-title">${title}</div>
          <div class="trace-path">${parts.join("")}</div>
        </div>`;
      }
      if (values.length > nodes.length) {
        parts.push(`<span class="trace-snr">in ${fmt(values[0])} dB</span>`);
      }
      nodes.forEach((node, index) => {
        if (index > 0) parts.push(`<span class="trace-arrow">-></span>`);
        parts.push(`<span class="trace-node">${node}</span>`);
        const snrIndex = values.length > nodes.length ? index + 1 : index;
        if (values[snrIndex] !== undefined) {
          const label = index === nodes.length - 1 ? "out" : "link";
          parts.push(`<span class="trace-snr">${label} ${fmt(values[snrIndex])} dB</span>`);
        }
      });
      return `<div class="trace">
        <div class="trace-title">${title}</div>
        <div class="trace-path">${parts.join("")}</div>
      </div>`;
    }

    async function refresh() {
      try {
        const res = await fetch("/api/state", {cache: "no-store"});
        const state = await res.json();
        $("liveDot").classList.add("ok");
        $("liveText").textContent = "Online";
        $("serialDot").classList.add("ok");
        $("serialText").textContent = "Connected";
        $("port").textContent = `Port: ${state.port}`;
        $("uptime").textContent = `Uptime: ${state.uptime}s`;
        $("total").textContent = state.total;
        $("logged").textContent = state.logged;
        $("portsCount").textContent = state.by_port.length;
        $("nodesCount").textContent = state.by_node.length;
        $("lastAction").textContent = state.last_action || "";
        if (state.last_error) {
          $("lastAction").textContent = state.last_error;
        }
        $("pending").textContent = state.pending
          ? `Pending: ${state.pending.kind}${state.pending.packet_id ? " #" + state.pending.packet_id : ""} -> ${state.pending.target_hex || ""}`
          : "Pending: none";
        if (state.cooldown_remaining > 0 && Date.now() >= cooldownUntil) {
          cooldownUntil = Date.now() + state.cooldown_remaining * 1000;
          updateCooldown();
          if (!cooldownTimer) cooldownTimer = setInterval(updateCooldown, 250);
        }
        $("portsBody").innerHTML = tableRows(state.by_port, "good");
        $("nodesBody").innerHTML = tableRows(state.by_node, "good");
        $("recentBody").innerHTML = renderRecent(state.recent);
        $("textMessagesBody").innerHTML = renderTextMessages(state.text_messages);
        const networkCanvas = document.querySelector(".network-canvas");
        const networkCanvasScrollTop = networkCanvas ? networkCanvas.scrollTop : 0;
        const networkCanvasScrollLeft = networkCanvas ? networkCanvas.scrollLeft : 0;
        const networkDetail = document.querySelector(".network-detail");
        const networkDetailScrollTop = networkDetail ? networkDetail.scrollTop : 0;
        const networkLinks = document.querySelector(".network-links");
        const networkScrollTop = networkLinks ? networkLinks.scrollTop : 0;
        $("networkBody").innerHTML = renderNetwork(state.network);
        const refreshedNetworkCanvas = document.querySelector(".network-canvas");
        if (refreshedNetworkCanvas) {
          refreshedNetworkCanvas.scrollTop = networkCanvasScrollTop;
          refreshedNetworkCanvas.scrollLeft = networkCanvasScrollLeft;
        }
        const refreshedNetworkDetail = document.querySelector(".network-detail");
        if (refreshedNetworkDetail) refreshedNetworkDetail.scrollTop = networkDetailScrollTop;
        const refreshedNetworkLinks = document.querySelector(".network-links");
        if (refreshedNetworkLinks) refreshedNetworkLinks.scrollTop = networkScrollTop;
        $("responseMeta").textContent = state.last_response
          ? `${state.last_response.match_kind || "response"}: ${state.last_response.request_kind || "request"} in ${fmt(state.last_response.response_time_sec, "s")}`
          : "";
        $("responseBody").innerHTML = state.last_response
          ? renderPacket(state.last_response)
          : `<div class="empty">No request response yet</div>`;
        $("lastBody").innerHTML = renderPacket(state.last);
      } catch (err) {
        $("liveDot").classList.remove("ok");
        $("liveText").textContent = "Offline";
        $("serialDot").classList.remove("ok");
        $("serialText").textContent = "Disconnected";
      }
    }

    document.querySelectorAll("button[data-command]").forEach(btn => {
      btn.addEventListener("click", () => sendCommand(btn.dataset.command));
    });
    $("textSendForm").addEventListener("submit", (ev) => {
      ev.preventDefault();
      sendTextMessage();
    });
    document.querySelectorAll(".nav-button[data-view]").forEach(btn => {
      btn.addEventListener("click", () => switchView(btn.dataset.view));
    });
    $("networkRange").addEventListener("change", (ev) => {
      networkRange = ev.target.value;
      selectedNode = null;
      refresh();
    });
    $("networkBody").addEventListener("click", (ev) => {
      const copyButton = ev.target.closest(".copy-node");
      if (copyButton) {
        const nodeId = copyButton.dataset.node;
        $("nodeId").value = nodeId;
        if (navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(nodeId).catch(() => {});
        }
        copyButton.textContent = "Copied";
        setTimeout(() => { copyButton.textContent = "Copy ID"; }, 900);
        return;
      }
      const node = ev.target.closest(".net-node");
      if (!node) return;
      selectedNode = node.dataset.node;
      refresh();
    });
    $("nodeId").addEventListener("keydown", (ev) => {
      if (ev.key === "Enter") sendCommand("t");
    });
    updateCooldown();
    switchView(activeView);
    refresh();
    setInterval(refresh, 1000);
  </script>
</body>
</html>
"""


def public_snapshot(app: MeshDiagApp) -> dict[str, Any]:
    state = app.snapshot()
    pending = state.get("pending")
    if pending:
        pending["target_hex"] = f"!{pending['target']:08x}"
    return state


class Handler(BaseHTTPRequestHandler):
    app: MeshDiagApp

    def log_message(self, fmt: str, *args: Any) -> None:
        return

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path == "/":
            self._send_text(HTML, "text/html; charset=utf-8")
            return
        if path == "/api/state":
            self._send_json(public_snapshot(self.app))
            return
        self.send_error(HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        if path != "/api/command":
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        length = int(self.headers.get("content-length", "0"))
        raw = self.rfile.read(length).decode("utf-8")
        command = ""
        if self.headers.get("content-type", "").startswith("application/json"):
            command = json.loads(raw or "{}").get("command", "")
        else:
            command = parse_qs(raw).get("command", [""])[0]
        ok = self.app.handle_command(command)
        self._send_json({"ok": ok, "command": command})

    def _send_text(self, data: str, content_type: str) -> None:
        payload = data.encode("utf-8")
        try:
            self.send_response(HTTPStatus.OK)
            self.send_header("content-type", content_type)
            self.send_header("content-length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
        except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
            return

    def _send_json(self, data: Any) -> None:
        self._send_text(json.dumps(data, ensure_ascii=False), "application/json")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Meshtastic web diagnostics dashboard")
    parser.add_argument(
        "--port",
        default=None,
        help="Meshtastic serial port. Auto-detected when omitted.",
    )
    parser.add_argument("--host", default="127.0.0.1", help="Web server host")
    parser.add_argument("--http-port", type=int, default=8765, help="Web server port")
    parser.add_argument("--log", default="logs/diag.jsonl", help="Log file path")
    parser.add_argument(
        "--network-log",
        default=None,
        help="Persistent network topology JSON path",
    )
    parser.add_argument("--log-all", action="store_true")
    parser.add_argument(
        "--request-timeout",
        type=int,
        default=30,
        help="Seconds before request response timeout and next request unlock",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    try:
        port = resolve_serial_port(args.port)
    except RuntimeError as exc:
        print(f"Serial port error: {exc}", file=sys.stderr, flush=True)
        return 2
    print("Creating Meshtastic web app", flush=True)
    app = MeshDiagApp(
        port,
        args.log,
        args.log_all,
        network_log_path=args.network_log,
        request_timeout_sec=args.request_timeout,
    )
    Handler.app = app
    server = ThreadingHTTPServer((args.host, args.http_port), Handler)
    server_started = False

    try:
        print(f"Opening Meshtastic serial port {port}", flush=True)
        app.start()
        print("Serial connected, starting web server", flush=True)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        server_started = True
        print(f"Meshtastic web dashboard: http://{args.host}:{args.http_port}")
        print("Press Ctrl+C to stop.")
        while app.state.running:
            time.sleep(0.25)
        return 0
    except Exception as exc:
        print(f"Failed to open Meshtastic serial port {port}: {exc}", file=sys.stderr, flush=True)
        print(format_serial_ports(available_serial_ports()), file=sys.stderr, flush=True)
        return 2
    except KeyboardInterrupt:
        return 0
    finally:
        if server_started:
            server.shutdown()
        server.server_close()
        app.close()


if __name__ == "__main__":
    raise SystemExit(main())

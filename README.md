# 🚀 Antigravity Mobile

A secure, high-performance mobile command center and live task monitor for **Google Antigravity**. Monitor long-running agent tasks, review and approve sensitive shell commands remotely, inspect subagents in real time, and dispatch prompts directly from your phone.

![License: Proprietary](https://img.shields.io/badge/License-Proprietary-red.svg)
![Author: Vivek Debnath](https://img.shields.io/badge/Author-Vivek%20Debnath-blue.svg)
![Python 3.8+](https://img.shields.io/badge/Python-3.8%2B-brightgreen.svg)
![PWA Ready](https://img.shields.io/badge/PWA-Ready-purple.svg)

---

## ✨ Features

- 📱 **Mobile-Optimized PWA**: Native-feeling mobile interface with auto-expanding input, pinch-to-zoom support, retina icons, and responsive layouts.
- 🛡️ **Remote Permission Approvals**: When an Antigravity agent requests permission to run shell commands or access files, review and approve or deny with a single tap from your phone.
- 🛑 **Live Task Cancellation**: Emergency **Stop Task** button appears in the header whenever an agent or subagent is running, allowing instant abortion.
- ⚡ **Real-Time Task Monitoring**: Live thought preview, active tool calls, and subagent hierarchy tracking with adaptive polling and ETag caching.
- 📊 **Responsive Table Scroller**: Wide Markdown comparison tables and benchmark reports automatically wrap in smooth horizontal touch-scrollers.
- 🔒 **Security First**:
  - 6-digit PIN authentication & setup token pairing (`/login?token=...`).
  - Signed HMAC session cookies (`HttpOnly`, `SameSite=Lax`).
  - Strict path traversal guards preventing unauthorized filesystem access.
  - DOMPurify markdown sanitization preventing XSS attacks.
- 🔔 **Web Push Notifications**: Get notified on your phone when an agent finishes a task or when an action requires approval.
- 📦 **Zero Required Dependencies**: Runs entirely on Python standard library!

---

## 🏗️ Architecture

```
antigravity-mobile/
├── server.py              # Lightweight HTTP server & Connect-RPC proxy
├── templates/
│   ├── index.html         # Main responsive chat interface
│   └── login.html         # Secure PIN & setup token login
├── static/
│   ├── css/app.css        # Responsive table scrolling, animations, layout
│   ├── js/app.js          # Live polling, approval cards, image lightbox
│   ├── js/purify.min.js   # Client-side DOMPurify sanitizer
│   ├── manifest.json      # Progressive Web App manifest
│   ├── sw.js              # Service worker for push & offline caching
│   ├── icon-192.png       # 192x192 PWA app icon
│   └── icon-512.png       # 512x512 PWA app icon
├── .env.example           # Example configuration
├── requirements.txt       # Optional dependencies (pywebpush)
└── README.md
```

---

## 🚀 Quick Start

### 1. Start the Server (Auto-Generates Your Private Credentials)

On first run, `server.py` automatically creates a private `.env` file with a **unique random 6-digit PIN, Auth Token, and HMAC secret** exclusively for your local machine:

```bash
python3 server.py
```

Or copy `.env.example` to `.env` beforehand to set your own custom PIN, token, and port:
```bash
cp .env.example .env
```

> 🔒 **Isolation Guarantee**: Each installation binds strictly to your own local Antigravity instance and `.env` credentials. Your sessions are never shared externally unless you expose your tunnel and share your private PIN/token.

### 2. Expose to Your Phone

You can access the server securely over your local Wi-Fi, Tailscale, or a Cloudflare Quick Tunnel:

```bash
# Using Cloudflare Quick Tunnel:
cloudflared tunnel --url http://localhost:8080
```

Open the generated tunnel link on your phone. You can pair instantly using your token:
`https://your-tunnel.trycloudflare.com/login?token=your-pairing-token`

Or enter your 6-digit PIN on the login screen. Tap **Add to Home Screen** in Safari / Chrome for the full-screen PWA experience.

---

## 📡 API Reference

| Endpoint | Method | Description |
|---|---|---|
| `/api/login` | `POST` | Authenticate with PIN or setup token; sets session cookie |
| `/api/logout` | `POST` | Invalidate current session cookie |
| `/api/sidebar` | `GET` | List active projects, folders, and running sessions |
| `/api/messages?cid=<cid>` | `GET` | Fetch turns, active subagents, and pending approval interactions |
| `/api/interaction` | `POST` | Submit Approve (`confirm: true`) or Deny (`confirm: false`) |
| `/api/cancel` | `POST` | Abort a running cascade task immediately |
| `/api/send_message` | `POST` | Dispatch text prompt or native image upload |
| `/api/models` | `GET` | Fetch live model catalog and quota status |
| `/api/settings` | `GET` / `POST` | Inspect model quotas, plan credits, permissions, MCP, plugins, skills & update agent settings |
| `/api/new_session` | `POST` | Create a new authentic Antigravity conversation |

---

## 👤 Author & Copyright

**Created and Engineered by Vivek Debnath**  
GitHub: [@Asccvivek](https://github.com/Asccvivek)  
Email: asccvivek@gmail.com  

---

## 📄 License & Terms

Copyright © 2026 Vivek Debnath. All rights reserved.  
Distributed under the Proprietary Software License. View [LICENSE](LICENSE) and [COPYRIGHT.md](COPYRIGHT.md) for full terms.

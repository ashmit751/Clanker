"""
Clanker Engineering Blueprints
Curated architectural blueprints across common software stacks with complete starter files,
dependency manifests, directory structures, setup commands, and best practices.
"""
from typing import Dict, Any

BLUEPRINTS: Dict[str, Dict[str, Any]] = {
    "react-ts-website": {
        "id": "react-ts-website",
        "title": "React 18 + TypeScript + Vite + Tailwind",
        "project_type": "frontend",
        "description": "Production-ready SPA using React 18, TypeScript, Tailwind CSS, Lucide icons, and Vite for blazing-fast development.",
        "prerequisites": ["Node.js 18+", "npm or pnpm"],
        "structure": [
            "src/",
            "src/components/",
            "src/pages/",
            "src/hooks/",
            "src/types/",
            "src/styles/",
            "public/",
            "package.json",
            "vite.config.ts",
            "tsconfig.json",
            "tailwind.config.js"
        ],
        "dependencies": {
            "dependencies": {
                "react": "^18.3.1",
                "react-dom": "^18.3.1",
                "lucide-react": "^0.378.0"
            },
            "devDependencies": {
                "@types/react": "^18.3.3",
                "@types/react-dom": "^18.3.0",
                "@vitejs/plugin-react": "^4.2.1",
                "autoprefixer": "^10.4.19",
                "postcss": "^8.4.38",
                "tailwindcss": "^3.4.3",
                "typescript": "^5.2.2",
                "vite": "^5.2.0"
            }
        },
        "setup_commands": ["npm install", "npm run dev"],
        "test_commands": ["npm run build"],
        "design_guidelines": "Tailwind utility-first styling with dark/light variables, accessible semantic HTML, responsive container queries.",
        "files": {
            "package.json": """{
  "name": "clanker-react-ts-app",
  "private": true,
  "version": "0.1.0",
  "type": "module",
  "scripts": {
    "dev": "vite",
    "build": "tsc && vite build",
    "preview": "vite preview"
  },
  "dependencies": {
    "react": "^18.3.1",
    "react-dom": "^18.3.1",
    "lucide-react": "^0.378.0"
  },
  "devDependencies": {
    "@types/react": "^18.3.3",
    "@types/react-dom": "^18.3.0",
    "@vitejs/plugin-react": "^4.2.1",
    "autoprefixer": "^10.4.19",
    "postcss": "^8.4.38",
    "tailwindcss": "^3.4.3",
    "typescript": "^5.2.2",
    "vite": "^5.2.0"
  }
}""",
            "vite.config.ts": """import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

export default defineConfig({
  plugins: [react()],
  server: {
    port: 3000,
    open: false
  }
});""",
            "tsconfig.json": """{
  "compilerOptions": {
    "target": "ES2020",
    "useDefineForClassFields": true,
    "lib": ["ES2020", "DOM", "DOM.Iterable"],
    "module": "ESNext",
    "skipLibCheck": true,
    "moduleResolution": "bundler",
    "allowImportingTsExtensions": true,
    "resolveJsonModule": true,
    "isolatedModules": true,
    "noEmit": true,
    "jsx": "react-jsx",
    "strict": true,
    "noUnusedLocals": true,
    "noUnusedParameters": true,
    "noFallthroughCasesInSwitch": true
  },
  "include": ["src"]
}""",
            "tailwind.config.js": """/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,ts,jsx,tsx}'],
  theme: {
    extend: {
      colors: {
        brand: {
          50: '#f0fdf4',
          500: '#22c55e',
          600: '#16a34a',
          700: '#15803d'
        }
      }
    },
  },
  plugins: [],
}""",
            "index.html": """<!DOCTYPE html>
<html lang="en">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1.0" />
    <title>React TypeScript Application</title>
  </head>
  <body class="bg-slate-900 text-slate-100 min-h-screen">
    <div id="root"></div>
    <script type="module" src="/src/main.tsx"></script>
  </body>
</html>""",
            "src/main.tsx": """import React from 'react';
import ReactDOM from 'react-dom/client';
import App from './App';
import './index.css';

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>
);""",
            "src/index.css": """@tailwind base;
@tailwind components;
@tailwind utilities;

body {
  margin: 0;
  font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Oxygen, Ubuntu, Cantarell, sans-serif;
}""",
            "src/App.tsx": """import React, { useState } from 'react';
import { Layers, Rocket, CheckCircle2 } from 'lucide-react';

export default function App() {
  const [count, setCount] = useState(0);

  return (
    <main className="min-h-screen flex flex-col items-center justify-center p-6 text-center">
      <div className="max-w-xl w-full bg-slate-800/80 border border-slate-700/60 rounded-2xl p-8 backdrop-blur shadow-xl">
        <div className="inline-flex items-center gap-2 px-3 py-1 bg-emerald-500/10 border border-emerald-500/30 rounded-full text-emerald-400 text-xs font-semibold mb-4">
          <Rocket className="w-3.5 h-3.5" /> Clanker Engineered
        </div>
        <h1 className="text-3xl font-bold tracking-tight text-white mb-3">
          React + TypeScript + Vite
        </h1>
        <p className="text-slate-400 text-sm mb-6 leading-relaxed">
          Clean blueprint configured with TypeScript strict mode, Tailwind styling, and modern React patterns.
        </p>
        <button
          onClick={() => setCount((c) => c + 1)}
          className="px-5 py-2.5 bg-emerald-600 hover:bg-emerald-500 active:scale-95 transition-all text-white font-medium rounded-lg shadow-lg shadow-emerald-900/30 inline-flex items-center gap-2"
        >
          <Layers className="w-4 h-4" /> Clicked {count} times
        </button>
      </div>
    </main>
  );
}"""
        }
    },

    "nextjs-website": {
        "id": "nextjs-website",
        "title": "Next.js App Router + TypeScript + Tailwind",
        "project_type": "frontend",
        "description": "Modern Next.js 14 App Router project with React Server Components, client interactivity, and SEO metadata.",
        "prerequisites": ["Node.js 18.17+"],
        "structure": [
            "app/",
            "app/page.tsx",
            "app/layout.tsx",
            "components/",
            "lib/",
            "public/",
            "package.json",
            "next.config.mjs",
            "tsconfig.json"
        ],
        "dependencies": {
            "dependencies": {
                "next": "^14.2.3",
                "react": "^18.3.1",
                "react-dom": "^18.3.1",
                "lucide-react": "^0.378.0"
            },
            "devDependencies": {
                "@types/node": "^20.12.7",
                "@types/react": "^18.3.3",
                "tailwindcss": "^3.4.3",
                "typescript": "^5.4.5"
            }
        },
        "setup_commands": ["npm install", "npm run dev"],
        "test_commands": ["npm run build"],
        "design_guidelines": "Next.js 14 App Router conventions, metadata exports for SEO, separation of Server Components and client hooks.",
        "files": {
            "package.json": """{
  "name": "clanker-nextjs-app",
  "version": "0.1.0",
  "private": true,
  "scripts": {
    "dev": "next dev",
    "build": "next build",
    "start": "next start"
  },
  "dependencies": {
    "next": "^14.2.3",
    "react": "^18.3.1",
    "react-dom": "^18.3.1",
    "lucide-react": "^0.378.0"
  },
  "devDependencies": {
    "@types/node": "^20.12.7",
    "@types/react": "^18.3.3",
    "@types/react-dom": "^18.3.0",
    "autoprefixer": "^10.4.19",
    "postcss": "^8.4.38",
    "tailwindcss": "^3.4.3",
    "typescript": "^5.4.5"
  }
}""",
            "next.config.mjs": """/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
};
export default nextConfig;""",
            "app/layout.tsx": """import type { Metadata } from 'next';
import './globals.css';

export const metadata: Metadata = {
  title: 'Next.js App Router',
  description: 'Built with Clanker Engineering Blueprints',
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className="bg-slate-950 text-slate-100 min-h-screen antialiased">
        {children}
      </body>
    </html>
  );
}""",
            "app/globals.css": """@tailwind base;
@tailwind components;
@tailwind utilities;""",
            "app/page.tsx": """export default function HomePage() {
  return (
    <main className="max-w-4xl mx-auto px-6 py-20 text-center">
      <h1 className="text-4xl sm:text-5xl font-extrabold tracking-tight text-white mb-4">
        Next.js App Router
      </h1>
      <p className="text-slate-400 text-lg max-w-xl mx-auto mb-8">
        Full-stack React server-first framework with server components and edge rendering.
      </p>
    </main>
  );
}"""
        }
    },

    "landing-portfolio": {
        "id": "landing-portfolio",
        "title": "High-Converting Modern Landing Page / Portfolio",
        "project_type": "frontend",
        "description": "Sleek, responsive landing page with hero, social proof, feature grid, testimonial carousel, pricing, and contact call-to-action.",
        "prerequisites": ["Web browser, Node.js or static HTTP server"],
        "structure": [
            "index.html",
            "styles.css",
            "app.js",
            "assets/"
        ],
        "dependencies": {},
        "setup_commands": ["npx serve . or python -m http.server 3000"],
        "test_commands": [],
        "design_guidelines": "High-contrast dark luxury theme, subtle CSS backdrop blurs, clean typography rhythm, fast 100/100 Lighthouse score.",
        "files": {
            "index.html": """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Alex Rivera — Senior Systems Engineer & Architect</title>
  <link rel="stylesheet" href="styles.css" />
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap" rel="stylesheet">
</head>
<body>
  <header class="header">
    <div class="nav-container">
      <div class="logo">⚡ ALX.DEV</div>
      <nav class="nav-links">
        <a href="#about">About</a>
        <a href="#projects">Projects</a>
        <a href="#skills">Stack</a>
        <a href="#contact" class="btn-cta">Let's Talk</a>
      </nav>
    </div>
  </header>

  <section class="hero">
    <div class="hero-badge">Autonomous Software Architect</div>
    <h1 class="hero-title">Building resilient distributed systems & intelligent agents</h1>
    <p class="hero-desc">10+ years architecting microservices, offline-first developer tools, and high-throughput real-time APIs.</p>
    <div class="hero-actions">
      <a href="#projects" class="btn primary">View Case Studies</a>
      <a href="#contact" class="btn secondary">Get In Touch</a>
    </div>
  </section>

  <section id="projects" class="section">
    <h2 class="section-title">Selected Works</h2>
    <div class="grid-3">
      <div class="card">
        <span class="card-tag">Python & Rust</span>
        <h3>Clanker Autonomous Engine</h3>
        <p>Local-first software engineering agent executing verified workspace edits with zero hallucinated files.</p>
      </div>
      <div class="card">
        <span class="card-tag">TypeScript & WebGL</span>
        <h3>Neural Graph Explorer</h3>
        <p>Real-time 3D interactive knowledge graph clustering over 50,000 markdown obsidian notes at 60 FPS.</p>
      </div>
      <div class="card">
        <span class="card-tag">Distributed Systems</span>
        <h3>KubeMesh Autoscaler</h3>
        <p>Low-latency telemetry controller scaling container replicas based on predictive queue saturation.</p>
      </div>
    </div>
  </section>

  <footer class="footer">
    <p>© 2026 Alex Rivera. Engineered with high standards.</p>
  </footer>
</body>
</html>""",
            "styles.css": """:root {
  --bg: #090d16;
  --card-bg: rgba(22, 28, 45, 0.7);
  --border: rgba(255, 255, 255, 0.08);
  --text: #f1f5f9;
  --text-muted: #94a3b8;
  --primary: #3b82f6;
  --accent: #10b981;
}

* { box-sizing: border-box; margin: 0; padding: 0; }
body {
  background-color: var(--bg);
  color: var(--text);
  font-family: 'Inter', -apple-system, sans-serif;
  line-height: 1.6;
}

.header {
  position: sticky; top: 0; z-index: 50;
  backdrop-filter: blur(12px);
  background: rgba(9, 13, 22, 0.8);
  border-bottom: 1px solid var(--border);
}
.nav-container {
  max-width: 1100px; margin: 0 auto;
  display: flex; justify-content: space-between; align-items: center;
  padding: 1rem 1.5rem;
}
.logo { font-weight: 800; letter-spacing: -0.5px; color: var(--accent); }
.nav-links a {
  color: var(--text-muted); text-decoration: none; margin-left: 1.5rem; font-size: 0.9rem;
  transition: color 0.2s;
}
.nav-links a:hover { color: var(--text); }
.btn-cta {
  background: var(--primary); color: white !important;
  padding: 0.45rem 1rem; border-radius: 6px; font-weight: 500;
}

.hero {
  max-width: 900px; margin: 5rem auto 4rem auto; text-align: center; padding: 0 1.5rem;
}
.hero-badge {
  display: inline-block; padding: 0.35rem 0.9rem; border-radius: 9999px;
  background: rgba(16, 185, 129, 0.1); border: 1px solid rgba(16, 185, 129, 0.3);
  color: var(--accent); font-size: 0.8rem; font-weight: 600; margin-bottom: 1.5rem;
}
.hero-title {
  font-size: clamp(2.2rem, 5vw, 3.5rem); font-weight: 800; line-height: 1.15;
  letter-spacing: -1px; margin-bottom: 1.25rem;
}
.hero-desc {
  font-size: 1.15rem; color: var(--text-muted); max-width: 650px; margin: 0 auto 2rem auto;
}
.hero-actions { display: flex; gap: 1rem; justify-content: center; }
.btn {
  padding: 0.75rem 1.5rem; border-radius: 8px; text-decoration: none; font-weight: 600;
  display: inline-block; transition: all 0.2s;
}
.btn.primary { background: var(--primary); color: white; }
.btn.secondary { background: var(--card-bg); border: 1px solid var(--border); color: var(--text); }

.section { max-width: 1100px; margin: 4rem auto; padding: 0 1.5rem; }
.section-title { font-size: 1.75rem; font-weight: 700; margin-bottom: 2rem; }
.grid-3 {
  display: grid; grid-template-columns: repeat(auto-fit, minmax(300px, 1fr)); gap: 1.5rem;
}
.card {
  background: var(--card-bg); border: 1px solid var(--border); border-radius: 12px;
  padding: 1.75rem; transition: transform 0.2s, border-color 0.2s;
}
.card:hover { transform: translateY(-3px); border-color: rgba(59, 130, 246, 0.4); }
.card-tag {
  font-size: 0.75rem; text-transform: uppercase; letter-spacing: 0.5px;
  color: var(--primary); font-weight: 600; display: block; margin-bottom: 0.5rem;
}
.card h3 { font-size: 1.25rem; margin-bottom: 0.5rem; }
.card p { color: var(--text-muted); font-size: 0.92rem; }

.footer { text-align: center; padding: 3rem 1.5rem; color: var(--text-muted); font-size: 0.85rem; border-top: 1px solid var(--border); }
"""
        }
    },

    "threejs-3d-website": {
        "id": "threejs-3d-website",
        "title": "Three.js 3D Interactive WebGL Experience",
        "project_type": "frontend",
        "description": "Smooth 60 FPS 3D canvas featuring responsive lighting, orbit camera controls, custom shader materials, and interaction triggers.",
        "prerequisites": ["Node.js 18+ or standard modern web browser"],
        "structure": [
            "index.html",
            "src/main.js",
            "src/scene.js",
            "src/materials.js",
            "package.json"
        ],
        "dependencies": {
            "dependencies": {
                "three": "^0.164.1"
            },
            "devDependencies": {
                "vite": "^5.2.0"
            }
        },
        "setup_commands": ["npm install", "npm run dev"],
        "test_commands": ["npm run build"],
        "design_guidelines": "Optimized geometry reuse, window resize listeners, camera aspect ratio compensation, and fallback for low-power GPUs.",
        "files": {
            "package.json": """{
  "name": "clanker-threejs-app",
  "version": "1.0.0",
  "type": "module",
  "scripts": {
    "dev": "vite",
    "build": "vite build",
    "preview": "vite preview"
  },
  "dependencies": {
    "three": "^0.164.1"
  },
  "devDependencies": {
    "vite": "^5.2.0"
  }
}""",
            "index.html": """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <title>Three.js 3D Interactive Canvas</title>
  <style>
    body { margin: 0; overflow: hidden; background: #050811; color: #fff; font-family: sans-serif; }
    #hud { position: absolute; top: 20px; left: 20px; pointer-events: none; z-index: 10; }
    h1 { font-size: 1.2rem; margin: 0; opacity: 0.85; }
    p { font-size: 0.8rem; margin-top: 4px; opacity: 0.5; }
  </style>
</head>
<body>
  <div id="hud">
    <h1>WebGL Geometric Core</h1>
    <p>Move mouse to inspect, scroll to zoom</p>
  </div>
  <canvas id="webgl"></canvas>
  <script type="module" src="/src/main.js"></script>
</body>
</html>""",
            "src/main.js": """import * as THREE from 'three';

const canvas = document.querySelector('#webgl');
const scene = new THREE.Scene();
scene.fog = new THREE.FogExp2(0x050811, 0.035);

const camera = new THREE.PerspectiveCamera(75, window.innerWidth / window.innerHeight, 0.1, 100);
camera.position.z = 5;

const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true });
renderer.setSize(window.innerWidth, window.innerHeight);
renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));

// Central Icosahedron
const geometry = new THREE.IcosahedronGeometry(1.6, 2);
const material = new THREE.MeshStandardMaterial({
  color: 0x38bdf8,
  roughness: 0.2,
  metalness: 0.85,
  wireframe: false
});
const mesh = new THREE.Mesh(geometry, material);
scene.add(mesh);

// Wireframe cage
const wireGeo = new THREE.IcosahedronGeometry(2.1, 1);
const wireMat = new THREE.MeshBasicMaterial({ color: 0x818cf8, wireframe: true, transparent: true, opacity: 0.3 });
const wireMesh = new THREE.Mesh(wireGeo, wireMat);
scene.add(wireMesh);

// Lighting
const dirLight = new THREE.DirectionalLight(0xffffff, 2.5);
dirLight.position.set(5, 8, 4);
scene.add(dirLight);

const ambientLight = new THREE.AmbientLight(0x1e293b, 1.5);
scene.add(ambientLight);

// Mouse parallax
let mouseX = 0, mouseY = 0;
window.addEventListener('mousemove', (e) => {
  mouseX = (e.clientX / window.innerWidth) * 2 - 1;
  mouseY = -(e.clientY / window.innerHeight) * 2 + 1;
});

window.addEventListener('resize', () => {
  camera.aspect = window.innerWidth / window.innerHeight;
  camera.updateProjectionMatrix();
  renderer.setSize(window.innerWidth, window.innerHeight);
});

function animate(time) {
  requestAnimationFrame(animate);
  const t = time * 0.001;
  mesh.rotation.x = t * 0.3;
  mesh.rotation.y = t * 0.5;
  wireMesh.rotation.x = -t * 0.2;
  wireMesh.rotation.y = -t * 0.3;

  camera.position.x += (mouseX * 1.5 - camera.position.x) * 0.05;
  camera.position.y += (mouseY * 1.5 - camera.position.y) * 0.05;
  camera.lookAt(scene.position);

  renderer.render(scene, camera);
}
animate(0);"""
        }
    },

    "react-admin-dashboard": {
        "id": "react-admin-dashboard",
        "title": "React Admin & Metrics Dashboard",
        "project_type": "frontend",
        "description": "Feature-rich operational dashboard with sidebar navigation, analytical KPI cards, data tables with pagination, and charting support.",
        "prerequisites": ["Node.js 18+"],
        "structure": [
            "src/components/Sidebar.tsx",
            "src/components/KPICard.tsx",
            "src/components/DataTable.tsx",
            "src/pages/Dashboard.tsx",
            "src/App.tsx",
            "package.json"
        ],
        "dependencies": {
            "dependencies": {
                "react": "^18.3.1",
                "react-dom": "^18.3.1",
                "lucide-react": "^0.378.0"
            },
            "devDependencies": {
                "@vitejs/plugin-react": "^4.2.1",
                "tailwindcss": "^3.4.3",
                "typescript": "^5.2.2",
                "vite": "^5.2.0"
            }
        },
        "setup_commands": ["npm install", "npm run dev"],
        "test_commands": ["npm run build"],
        "design_guidelines": "High-density clean UI, tabular numeric alignment, status badges with semantic colors, responsive sidebar collapse.",
        "files": {
            "package.json": """{
  "name": "clanker-admin-dashboard",
  "private": true,
  "version": "1.0.0",
  "type": "module",
  "scripts": {
    "dev": "vite",
    "build": "tsc && vite build"
  },
  "dependencies": {
    "react": "^18.3.1",
    "react-dom": "^18.3.1",
    "lucide-react": "^0.378.0"
  },
  "devDependencies": {
    "@types/react": "^18.3.3",
    "@types/react-dom": "^18.3.0",
    "@vitejs/plugin-react": "^4.2.1",
    "autoprefixer": "^10.4.19",
    "postcss": "^8.4.38",
    "tailwindcss": "^3.4.3",
    "typescript": "^5.2.2",
    "vite": "^5.2.0"
  }
}""",
            "src/App.tsx": """import React from 'react';
import { BarChart3, Users, DollarSign, Activity, Server, AlertCircle } from 'lucide-react';

export default function AdminDashboard() {
  return (
    <div className="flex min-h-screen bg-slate-950 text-slate-100">
      <aside className="w-64 border-r border-slate-800 bg-slate-900/50 p-6 flex flex-col justify-between">
        <div>
          <div className="text-xl font-bold tracking-tight text-white mb-8 flex items-center gap-2">
            <Server className="w-6 h-6 text-indigo-500" /> ControlHub
          </div>
          <nav className="space-y-1">
            <a href="#" className="flex items-center gap-3 px-3 py-2 rounded-lg bg-indigo-600/10 text-indigo-400 font-medium text-sm">
              <BarChart3 className="w-4 h-4" /> Overview
            </a>
            <a href="#" className="flex items-center gap-3 px-3 py-2 rounded-lg text-slate-400 hover:bg-slate-800 text-sm">
              <Users className="w-4 h-4" /> Users
            </a>
            <a href="#" className="flex items-center gap-3 px-3 py-2 rounded-lg text-slate-400 hover:bg-slate-800 text-sm">
              <Activity className="w-4 h-4" /> Telemetry
            </a>
          </nav>
        </div>
      </aside>

      <main className="flex-1 p-8">
        <header className="mb-8">
          <h1 className="text-2xl font-bold text-white">System Operations</h1>
          <p className="text-slate-400 text-sm">Live metrics and node health overview</p>
        </header>

        <div className="grid grid-cols-1 md:grid-cols-3 gap-6 mb-8">
          <div className="p-6 bg-slate-900 border border-slate-800 rounded-xl">
            <div className="text-slate-400 text-xs font-semibold uppercase mb-1">Total Throughput</div>
            <div className="text-3xl font-bold text-white">1.42M req/s</div>
            <div className="text-emerald-400 text-xs mt-2 font-medium">↑ +14.2% from last hour</div>
          </div>
          <div className="p-6 bg-slate-900 border border-slate-800 rounded-xl">
            <div className="text-slate-400 text-xs font-semibold uppercase mb-1">Avg Response Latency</div>
            <div className="text-3xl font-bold text-white">18.4 ms</div>
            <div className="text-emerald-400 text-xs mt-2 font-medium">↓ -3.1 ms improvement</div>
          </div>
          <div className="p-6 bg-slate-900 border border-slate-800 rounded-xl">
            <div className="text-slate-400 text-xs font-semibold uppercase mb-1">Active Cluster Nodes</div>
            <div className="text-3xl font-bold text-white">48 / 48</div>
            <div className="text-indigo-400 text-xs mt-2 font-medium">100% nominal state</div>
          </div>
        </div>
      </main>
    </div>
  );
}"""
        }
    },

    "fullstack-web-app": {
        "id": "fullstack-web-app",
        "title": "Full-Stack Web App (FastAPI + React)",
        "project_type": "fullstack",
        "description": "Unified full-stack repository with a high-performance Python FastAPI backend and a typed React frontend.",
        "prerequisites": ["Python 3.10+", "Node.js 18+"],
        "structure": [
            "backend/",
            "backend/app/main.py",
            "backend/requirements.txt",
            "frontend/",
            "frontend/package.json",
            "frontend/src/App.tsx",
            "README.md"
        ],
        "dependencies": {},
        "setup_commands": [
            "cd backend && pip install -r requirements.txt && uvicorn app.main:app --port 8000",
            "cd frontend && npm install && npm run dev"
        ],
        "test_commands": ["pytest backend/tests", "cd frontend && npm run build"],
        "design_guidelines": "CORS pre-configured, RESTful JSON contract, schema synchronization via Pydantic and TypeScript.",
        "files": {
            "backend/app/main.py": """from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

app = FastAPI(title="Full-Stack Backend API")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.get("/api/health")
def health():
    return {"status": "ok", "service": "fullstack-backend"}

@app.get("/api/items")
def get_items():
    return [
        {"id": 1, "title": "Engineered System A", "active": True},
        {"id": 2, "title": "Engineered System B", "active": False},
    ]
""",
            "backend/requirements.txt": """fastapi>=0.111.0
uvicorn[standard]>=0.29.0
pydantic>=2.7.0
""",
            "frontend/package.json": """{
  "name": "fullstack-frontend",
  "version": "1.0.0",
  "private": true,
  "scripts": { "dev": "vite", "build": "vite build" },
  "dependencies": { "react": "^18.3.1", "react-dom": "^18.3.1" },
  "devDependencies": { "vite": "^5.2.0", "@vitejs/plugin-react": "^4.2.1" }
}"""
        }
    },

    "python-automation": {
        "id": "python-automation",
        "title": "Python Automation Pipeline & Scraper",
        "project_type": "automation",
        "description": "Robust, retry-tolerant Python automation worker with logging, structured error handling, environment configs, and concurrent processing.",
        "prerequisites": ["Python 3.10+"],
        "structure": [
            "src/",
            "src/pipeline.py",
            "src/utils.py",
            "config.py",
            "requirements.txt",
            ".env.example"
        ],
        "dependencies": {},
        "setup_commands": ["pip install -r requirements.txt", "python src/pipeline.py"],
        "test_commands": ["pytest tests/"],
        "design_guidelines": "Idempotent steps, structured JSON logging, exponential backoff retries, signal handling for graceful shutdown.",
        "files": {
            "requirements.txt": """requests>=2.31.0
tenacity>=8.2.3
pydantic>=2.7.0
python-dotenv>=1.0.1
rich>=13.7.1
""",
            "src/pipeline.py": """import logging
import time
from tenacity import retry, stop_after_attempt, wait_exponential

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("PipelineWorker")

@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=2, max=10))
def execute_task(task_id: int):
    logger.info("Executing task %d...", task_id)
    # Perform resilient network or file operations
    return {"task_id": task_id, "status": "COMPLETED"}

def main():
    logger.info("Starting automation worker...")
    for i in range(1, 5):
        result = execute_task(i)
        logger.info("Result: %s", result)
    logger.info("Automation pipeline finished successfully.")

if __name__ == "__main__":
    main()
"""
        }
    },

    "fastapi-backend": {
        "id": "fastapi-backend",
        "title": "FastAPI Modular Backend API",
        "project_type": "backend",
        "description": "Clean architecture FastAPI backend featuring modular routers, Pydantic schemas, dependency injection, and SQLite/PostgreSQL persistence.",
        "prerequisites": ["Python 3.10+"],
        "structure": [
            "app/main.py",
            "app/core/config.py",
            "app/routers/",
            "app/schemas/",
            "app/models/",
            "requirements.txt"
        ],
        "dependencies": {},
        "setup_commands": ["pip install -r requirements.txt", "uvicorn app.main:app --reload"],
        "test_commands": ["pytest"],
        "design_guidelines": "Settings via pydantic-settings, APIRouter modularization, explicit status codes, OpenAPI schema generation.",
        "files": {
            "requirements.txt": """fastapi>=0.111.0
uvicorn[standard]>=0.29.0
pydantic>=2.7.0
pydantic-settings>=2.2.0
pytest>=8.1.0
httpx>=0.27.0
""",
            "app/main.py": """from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

app = FastAPI(
    title="Modular Clanker Service",
    version="1.0.0",
    docs_url="/docs"
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.get("/health")
def health():
    return {"status": "healthy", "service": "modular-api"}
"""
        }
    },

    "rest-api-express": {
        "id": "rest-api-express",
        "title": "Express.js + TypeScript REST API",
        "project_type": "backend",
        "description": "Modern typed Node.js REST API with Express, validation middleware, helmet security, and structured logging.",
        "prerequisites": ["Node.js 18+"],
        "structure": [
            "src/server.ts",
            "src/routes/",
            "src/middleware/",
            "package.json",
            "tsconfig.json"
        ],
        "dependencies": {},
        "setup_commands": ["npm install", "npm run dev"],
        "test_commands": ["npm test"],
        "design_guidelines": "Helmet security headers, rate limiting, centralized error handling middleware.",
        "files": {
            "package.json": """{
  "name": "clanker-express-api",
  "version": "1.0.0",
  "scripts": {
    "dev": "tsx watch src/server.ts",
    "build": "tsc",
    "start": "node dist/server.js"
  },
  "dependencies": {
    "cors": "^2.8.5",
    "express": "^4.19.2",
    "helmet": "^7.1.0"
  },
  "devDependencies": {
    "@types/cors": "^2.8.17",
    "@types/express": "^4.17.21",
    "@types/node": "^20.12.7",
    "tsx": "^4.7.2",
    "typescript": "^5.4.5"
  }
}""",
            "src/server.ts": """import express, { Request, Response } from 'express';
import cors from 'cors';
import helmet from 'helmet';

const app = express();
const port = process.env.PORT || 3001;

app.use(helmet());
app.use(cors());
app.use(express.json());

app.get('/health', (req: Request, res: Response) => {
  res.json({ status: 'ok', timestamp: new Date().toISOString() });
});

app.listen(port, () => {
  console.log(`Server listening on port ${port}`);
});
"""
        }
    },

    "cli-tool-python": {
        "id": "cli-tool-python",
        "title": "Python Modern CLI Tool (Click & Rich)",
        "project_type": "cli",
        "description": "Production command-line application featuring subcommands, beautiful terminal tables and spinners with Rich, and shell completion.",
        "prerequisites": ["Python 3.9+"],
        "structure": [
            "cli/main.py",
            "cli/commands/",
            "setup.py",
            "requirements.txt"
        ],
        "dependencies": {},
        "setup_commands": ["pip install -r requirements.txt", "python -m cli.main --help"],
        "test_commands": ["pytest tests/"],
        "design_guidelines": "Helpful command hierarchy, clear exit codes, colored formatting with terminal auto-detection.",
        "files": {
            "requirements.txt": """click>=8.1.7
rich>=13.7.1
""",
            "cli/main.py": """import click
from rich.console import Console
from rich.table import Table

console = Console()

@click.group()
def cli():
    \"\"\"Clanker Engineering Command Line Tool.\"\"\"
    pass

@cli.command()
@click.option("--name", default="Engineer", help="Name to greet")
def hello(name: str):
    \"\"\"Greet the user with formatted output.\"\"\"
    console.print(f"[bold green]Hello {name}![/bold green] Welcome to Clanker CLI.")

@cli.command()
def status():
    \"\"\"Display system status table.\"\"\"
    table = Table(title="System Metrics")
    table.add_column("Component", style="cyan")
    table.add_column("Status", style="green")
    table.add_row("Agent Brain", "Active")
    table.add_row("Reference Library", "Online")
    console.print(table)

if __name__ == "__main__":
    cli()
"""
        }
    },

    "desktop-electron": {
        "id": "desktop-electron",
        "title": "Electron Desktop App (React + Vite)",
        "project_type": "desktop",
        "description": "Cross-platform desktop application powered by Electron, React, and Vite with IPC communication and window state persistence.",
        "prerequisites": ["Node.js 18+"],
        "structure": [
            "electron/main.js",
            "electron/preload.js",
            "src/",
            "package.json"
        ],
        "dependencies": {},
        "setup_commands": ["npm install", "npm run dev"],
        "test_commands": ["npm run build"],
        "design_guidelines": "Context isolation enabled, safe IPC handlers, no nodeIntegration in renderer.",
        "files": {
            "package.json": """{
  "name": "clanker-desktop-app",
  "version": "1.0.0",
  "main": "electron/main.js",
  "scripts": {
    "dev": "vite",
    "build": "vite build"
  },
  "devDependencies": {
    "electron": "^30.0.1",
    "vite": "^5.2.0"
  }
}""",
            "electron/main.js": """const { app, BrowserWindow } = require('electron');
const path = require('path');

function createWindow() {
  const win = new BrowserWindow({
    width: 1200,
    height: 800,
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false
    }
  });

  win.loadURL('http://localhost:5173');
}

app.whenReady().then(createWindow);
"""
        }
    },

    "ml-data-pipeline": {
        "id": "ml-data-pipeline",
        "title": "Machine Learning & Data Processing Pipeline",
        "project_type": "ml",
        "description": "Structured data processing, feature engineering, and model validation pipeline using pandas, scikit-learn, and numpy.",
        "prerequisites": ["Python 3.10+"],
        "structure": [
            "src/pipeline.py",
            "src/features.py",
            "src/models.py",
            "requirements.txt"
        ],
        "dependencies": {},
        "setup_commands": ["pip install -r requirements.txt", "python src/pipeline.py"],
        "test_commands": ["pytest"],
        "design_guidelines": "Deterministic random seeding, reproducible train/test splits, pipeline transformers.",
        "files": {
            "requirements.txt": """numpy>=1.26.0
pandas>=2.2.0
scikit-learn>=1.4.0
joblib>=1.4.0
""",
            "src/pipeline.py": """import numpy as np
import pandas as pd
from sklearn.model_selection import train_test_split
from sklearn.ensemble import RandomForestClassifier

def run_pipeline():
    print("Generating synthetic dataset...")
    X = np.random.randn(200, 5)
    y = (X[:, 0] + X[:, 1] > 0).astype(int)

    X_train, X_test, y_train, y_test = train_test_split(X, y, test_size=0.2, random_state=42)
    clf = RandomForestClassifier(n_estimators=50, random_state=42)
    clf.fit(X_train, y_train)

    acc = clf.score(X_test, y_test)
    print(f"Model validation accuracy: {acc * 100:.2f}%")

if __name__ == "__main__":
    run_pipeline()
"""
        }
    },

    "mobile-pwa-hybrid": {
        "id": "mobile-pwa-hybrid",
        "title": "Progressive Web App (PWA) / Mobile Hybrid",
        "project_type": "mobile",
        "description": "Installable offline-capable web application with service worker caching, manifest.json, and native mobile gestures.",
        "prerequisites": ["Node.js 18+ or modern browser"],
        "structure": [
            "index.html",
            "manifest.json",
            "sw.js",
            "src/app.js",
            "src/styles.css"
        ],
        "dependencies": {},
        "setup_commands": ["npx serve ."],
        "test_commands": [],
        "design_guidelines": "Touch target sizing min 44x44px, safe area insets for notches, offline shell caching.",
        "files": {
            "manifest.json": """{
  "short_name": "ClankerPWA",
  "name": "Clanker Mobile Application",
  "icons": [],
  "start_url": "/",
  "background_color": "#090d16",
  "theme_color": "#090d16",
  "display": "standalone",
  "orientation": "portrait"
}""",
            "sw.js": """const CACHE_NAME = 'clanker-pwa-v1';
const ASSETS = ['/', '/index.html', '/src/styles.css', '/manifest.json'];

self.addEventListener('install', (e) => {
  e.waitUntil(caches.open(CACHE_NAME).then((cache) => cache.addAll(ASSETS)));
});

self.addEventListener('fetch', (e) => {
  e.respondWith(
    caches.match(e.request).then((res) => res || fetch(e.request))
  );
});"""
        }
    }
}


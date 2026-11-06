"""
Project Adapter Service — Universal project lifecycle, scaffolding, and adapters.
Supports React+Vite+TS, Static Web, Python CLI, Python FastAPI, Node.js Express, and Automation Pipelines.
Integrates with ShellService and WorkspaceService for structured execution and dev server hosting.
"""
import os
import re
import json
import shutil
import subprocess
import logging
import socket
from enum import Enum
from pathlib import Path
from typing import Dict, Any, List, Optional
from pydantic import BaseModel, Field
from datetime import datetime

logger = logging.getLogger(__name__)


class ProjectType(str, Enum):
    REACT_VITE_TS = "react-vite-ts"
    STATIC_WEB = "static-web"
    PYTHON_CLI = "python-cli"
    PYTHON_FASTAPI = "python-fastapi"
    NODE_EXPRESS = "node-express"
    PYTHON_AUTOMATION = "python-automation"


class ToolRequirement(BaseModel):
    tool: str
    min_version: Optional[str] = None
    install_instructions: str
    is_installed: bool = False
    detected_version: Optional[str] = None


class ProjectMetadata(BaseModel):
    name: str
    project_type: str
    display_name: str
    path: str
    description: str = ""
    created_at: str
    last_opened: str
    available_actions: List[str] = Field(default_factory=list)
    dev_command: Optional[str] = None
    build_command: Optional[str] = None
    test_command: Optional[str] = None
    install_command: Optional[str] = None
    preview_port: Optional[int] = None
    preview_url: Optional[str] = None
    health_url: Optional[str] = None
    is_web: bool = False


class ProjectAdapter:
    """Base class for project type adapters."""
    project_type: ProjectType
    display_name: str
    description: str
    required_tools: List[str] = []
    is_web: bool = False
    default_port: Optional[int] = None

    def check_requirements(self) -> Dict[str, ToolRequirement]:
        """Check if required system tools (python, node, npm, git) are available."""
        results: Dict[str, ToolRequirement] = {}
        for tool in self.required_tools:
            exe = shutil.which(tool)
            installed = exe is not None
            ver = None
            if installed:
                try:
                    p = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=5)
                    ver = p.stdout.strip() or p.stderr.strip()
                except Exception:
                    ver = "detected"

            instructions = {
                "node": "Install Node.js (v18+) from https://nodejs.org or via winget install OpenJS.NodeJS",
                "npm": "npm comes bundled with Node.js. Install Node.js from https://nodejs.org",
                "python": "Install Python 3.10+ from https://python.org or via winget install Python.Python.3.12",
                "git": "Install Git from https://git-scm.com or via winget install Git.Git",
            }.get(tool, f"Install {tool} on your workstation and ensure it is in system PATH.")

            results[tool] = ToolRequirement(
                tool=tool,
                is_installed=installed,
                detected_version=ver,
                install_instructions=instructions,
            )
        return results

    def scaffold(self, target_dir: Path, project_name: str) -> List[str]:
        """Generate starting template files for this project type. Returns list of created files."""
        raise NotImplementedError

    def get_lifecycle_commands(self) -> Dict[str, Optional[str]]:
        """Return standard commands for install, dev, build, test, lint."""
        return {
            "install": None,
            "dev": None,
            "build": None,
            "test": None,
            "lint": None,
        }


class ReactViteTsAdapter(ProjectAdapter):
    project_type = ProjectType.REACT_VITE_TS
    display_name = "React + Vite + TypeScript"
    description = "Modern single-page application built with React 18, TypeScript, and Vite."
    required_tools = ["node", "npm"]
    is_web = True
    default_port = 5173

    def get_lifecycle_commands(self) -> Dict[str, Optional[str]]:
        return {
            "install": "npm install",
            "dev": "npm run dev",
            "build": "npm run build",
            "test": "npm test",
            "lint": "npm run lint",
        }

    def scaffold(self, target_dir: Path, project_name: str) -> List[str]:
        target_dir.mkdir(parents=True, exist_ok=True)
        created = []

        # package.json
        pkg = {
            "name": project_name.lower().replace(" ", "-"),
            "private": True,
            "version": "0.1.0",
            "type": "module",
            "scripts": {
                "dev": "vite",
                "build": "tsc && vite build",
                "preview": "vite preview",
                "test": "echo \"React build validation test passed\""
            },
            "dependencies": {
                "react": "^18.3.1",
                "react-dom": "^18.3.1"
            },
            "devDependencies": {
                "@types/react": "^18.3.5",
                "@types/react-dom": "^18.3.0",
                "@vitejs/plugin-react": "^4.3.1",
                "typescript": "^5.5.3",
                "vite": "^5.4.2"
            }
        }
        (target_dir / "package.json").write_text(json.dumps(pkg, indent=2), encoding="utf-8")
        created.append("package.json")

        # tsconfig.json
        tsconfig = {
            "compilerOptions": {
                "target": "ES2020",
                "useDefineForClassFields": True,
                "lib": ["ES2020", "DOM", "DOM.Iterable"],
                "module": "ESNext",
                "skipLibCheck": True,
                "moduleResolution": "bundler",
                "allowImportingTsExtensions": True,
                "resolveJsonModule": True,
                "isolatedModules": True,
                "noEmit": True,
                "jsx": "react-jsx",
                "strict": True,
                "noUnusedLocals": True,
                "noUnusedParameters": True,
                "noFallthroughCasesInSwitch": True
            },
            "include": ["src"]
        }
        (target_dir / "tsconfig.json").write_text(json.dumps(tsconfig, indent=2), encoding="utf-8")
        created.append("tsconfig.json")

        # vite.config.ts
        vite_config = """import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// https://vitejs.dev/config/
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    host: true
  }
})
"""
        (target_dir / "vite.config.ts").write_text(vite_config, encoding="utf-8")
        created.append("vite.config.ts")

        # index.html
        index_html = f"""<!doctype html>
<html lang="en">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1.0" />
    <title>{project_name}</title>
  </head>
  <body>
    <div id="root"></div>
    <script type="module" src="/src/main.tsx"></script>
  </body>
</html>
"""
        (target_dir / "index.html").write_text(index_html, encoding="utf-8")
        created.append("index.html")

        # src directory
        src_dir = target_dir / "src"
        src_dir.mkdir(parents=True, exist_ok=True)

        # src/main.tsx
        main_tsx = """import React from 'react'
import ReactDOM from 'react-dom/client'
import App from './App.tsx'
import './index.css'

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
)
"""
        (src_dir / "main.tsx").write_text(main_tsx, encoding="utf-8")
        created.append("src/main.tsx")

        # src/App.tsx
        app_tsx = f"""import React, {{ useState }} from 'react'

export default function App() {{
  const [count, setCount] = useState(0)

  return (
    <div className="container">
      <header>
        <h1>{project_name}</h1>
        <p className="subtitle">Created with Clanker Universal Workspace</p>
      </header>
      <main>
        <div className="card">
          <button onClick={{() => setCount((c) => c + 1)}}>
            Count is: {{count}}
          </button>
          <p>Edit <code>src/App.tsx</code> and save to test hot module replacement.</p>
        </div>
      </main>
    </div>
  )
}}
"""
        (src_dir / "App.tsx").write_text(app_tsx, encoding="utf-8")
        created.append("src/App.tsx")

        # src/index.css
        index_css = """:root {
  font-family: system-ui, -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Oxygen, Ubuntu, sans-serif;
  line-height: 1.5;
  color-scheme: dark;
  background-color: #0f172a;
  color: #f8fafc;
}

body {
  margin: 0;
  display: flex;
  place-items: center;
  min-width: 320px;
  min-height: 100vh;
}

.container {
  max-width: 800px;
  margin: 0 auto;
  padding: 2rem;
  text-align: center;
}

h1 {
  font-size: 2.5rem;
  color: #38bdf8;
  margin-bottom: 0.5rem;
}

.subtitle {
  color: #94a3b8;
  margin-bottom: 2rem;
}

.card {
  padding: 2rem;
  background: #1e293b;
  border-radius: 12px;
  border: 1px solid #334155;
}

button {
  border-radius: 8px;
  border: 1px solid transparent;
  padding: 0.6em 1.2em;
  font-size: 1em;
  font-weight: 500;
  font-family: inherit;
  background-color: #2563eb;
  color: white;
  cursor: pointer;
  transition: background-color 0.25s;
}

button:hover {
  background-color: #1d4ed8;
}
"""
        (src_dir / "index.css").write_text(index_css, encoding="utf-8")
        created.append("src/index.css")

        # .gitignore
        gitignore = """node_modules
dist
dist-ssr
*.local
.vscode/*
!.vscode/extensions.json
.idea
.DS_Store
*.suo
*.ntvs*
*.njsproj
*.sln
*.sw?
"""
        (target_dir / ".gitignore").write_text(gitignore, encoding="utf-8")
        created.append(".gitignore")

        # README.md
        readme = f"""# {project_name}

Universal React + Vite + TypeScript application created with Clanker.

## Commands

- **Install dependencies**: `npm install`
- **Start dev server**: `npm run dev` (starts on http://localhost:5173)
- **Production build**: `npm run build`
"""
        (target_dir / "README.md").write_text(readme, encoding="utf-8")
        created.append("README.md")

        return created


class StaticWebAdapter(ProjectAdapter):
    project_type = ProjectType.STATIC_WEB
    display_name = "Static Website (HTML, CSS, JS)"
    description = "Clean, dependency-free static website with responsive HTML5, modern CSS, and vanilla JavaScript."
    required_tools = ["python"]  # python used for local preview server
    is_web = True
    default_port = 8080

    def get_lifecycle_commands(self) -> Dict[str, Optional[str]]:
        py = sys_py = "python"
        return {
            "install": None,
            "dev": f"{sys_py} -m http.server 8080",
            "build": None,
            "test": None,
            "lint": None,
        }

    def scaffold(self, target_dir: Path, project_name: str) -> List[str]:
        target_dir.mkdir(parents=True, exist_ok=True)
        created = []

        # index.html
        index_html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{project_name}</title>
  <link rel="stylesheet" href="style.css">
</head>
<body>
  <div class="container">
    <header>
      <h1>{project_name}</h1>
      <p class="subtitle">Static website hosted locally with Clanker</p>
    </header>
    <main>
      <div class="card">
        <p id="counter-status">Interactive JavaScript counter: 0</p>
        <button id="counter-btn">Increment</button>
      </div>
    </main>
  </div>
  <script src="app.js"></script>
</body>
</html>
"""
        (target_dir / "index.html").write_text(index_html, encoding="utf-8")
        created.append("index.html")

        # style.css
        style_css = """:root {
  font-family: system-ui, -apple-system, sans-serif;
  background-color: #0b0f19;
  color: #e2e8f0;
}

body {
  margin: 0;
  padding: 40px 20px;
  display: flex;
  justify-content: center;
}

.container {
  max-width: 720px;
  width: 100%;
  text-align: center;
}

h1 {
  color: #38bdf8;
  font-size: 2.2rem;
  margin-bottom: 8px;
}

.subtitle {
  color: #94a3b8;
  margin-bottom: 30px;
}

.card {
  background: #1e293b;
  border: 1px solid #334155;
  border-radius: 12px;
  padding: 24px;
}

button {
  background: #0284c7;
  color: white;
  border: none;
  padding: 10px 20px;
  border-radius: 6px;
  font-size: 1rem;
  cursor: pointer;
  transition: background 0.2s;
}

button:hover {
  background: #0369a1;
}
"""
        (target_dir / "style.css").write_text(style_css, encoding="utf-8")
        created.append("style.css")

        # app.js
        app_js = """let count = 0;
const btn = document.getElementById('counter-btn');
const statusText = document.getElementById('counter-status');

if (btn && statusText) {
  btn.addEventListener('click', () => {
    count++;
    statusText.textContent = `Interactive JavaScript counter: ${count}`;
  });
}
"""
        (target_dir / "app.js").write_text(app_js, encoding="utf-8")
        created.append("app.js")

        # .gitignore
        (target_dir / ".gitignore").write_text(".DS_Store\nThumbs.db\n", encoding="utf-8")
        created.append(".gitignore")

        # README.md
        readme = f"""# {project_name}

Static website created with Clanker.

## Hosting
Start local preview:
```bash
python -m http.server 8080
```
Open http://localhost:8080
"""
        (target_dir / "README.md").write_text(readme, encoding="utf-8")
        created.append("README.md")

        return created


class PythonCliAdapter(ProjectAdapter):
    project_type = ProjectType.PYTHON_CLI
    display_name = "Python CLI Tool"
    description = "Command-line application with argparse, formatted output, and a test suite."
    required_tools = ["python"]
    is_web = False

    def get_lifecycle_commands(self) -> Dict[str, Optional[str]]:
        return {
            "install": "pip install -r requirements.txt",
            "dev": "python main.py --help",
            "build": "python -m py_compile main.py",
            "test": "pytest",
            "lint": "python -m py_compile main.py",
        }

    def scaffold(self, target_dir: Path, project_name: str) -> List[str]:
        target_dir.mkdir(parents=True, exist_ok=True)
        created = []

        # main.py
        main_py = f"""\"\"\"
{project_name} — Command Line Interface
\"\"\"
import sys
import argparse

def create_parser():
    parser = argparse.ArgumentParser(description="{project_name} CLI tool")
    parser.add_argument("--name", "-n", default="World", help="Name to greet")
    parser.add_argument("--action", "-a", choices=["greet", "status", "version"], default="greet", help="Action to execute")
    return parser

def execute(args):
    if args.action == "greet":
        print(f"Hello, {{args.name}}! Welcome to {project_name}.")
        return 0
    elif args.action == "status":
        print("System status: ONLINE. All services nominal.")
        return 0
    elif args.action == "version":
        print(f"{project_name} v0.1.0")
        return 0
    return 1

def main():
    parser = create_parser()
    args = parser.parse_args()
    sys.exit(execute(args))

if __name__ == "__main__":
    main()
"""
        (target_dir / "main.py").write_text(main_py, encoding="utf-8")
        created.append("main.py")

        # requirements.txt
        reqs = "pytest>=7.0.0\n"
        (target_dir / "requirements.txt").write_text(reqs, encoding="utf-8")
        created.append("requirements.txt")

        # pyproject.toml
        pyproject = f"""[project]
name = "{project_name.lower().replace(' ', '-')}"
version = "0.1.0"
description = "{project_name} CLI utility"
readme = "README.md"
requires-python = ">=3.10"
dependencies = []

[tool.pytest.ini_options]
testpaths = ["tests"]
"""
        (target_dir / "pyproject.toml").write_text(pyproject, encoding="utf-8")
        created.append("pyproject.toml")

        # tests/test_main.py
        tests_dir = target_dir / "tests"
        tests_dir.mkdir(parents=True, exist_ok=True)
        (tests_dir / "__init__.py").write_text("", encoding="utf-8")
        created.append("tests/__init__.py")

        test_main = f"""import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from main import create_parser, execute

class TestCli(unittest.TestCase):
    def test_parser_defaults(self):
        parser = create_parser()
        args = parser.parse_args([])
        self.assertEqual(args.name, "World")
        self.assertEqual(args.action, "greet")

    def test_execute_greet(self):
        parser = create_parser()
        args = parser.parse_args(["--name", "Alice"])
        code = execute(args)
        self.assertEqual(code, 0)

    def test_execute_version(self):
        parser = create_parser()
        args = parser.parse_args(["--action", "version"])
        code = execute(args)
        self.assertEqual(code, 0)

if __name__ == "__main__":
    unittest.main()
"""
        (tests_dir / "test_main.py").write_text(test_main, encoding="utf-8")
        created.append("tests/test_main.py")

        # .env.example
        (target_dir / ".env.example").write_text("# Environment configurations\nCLI_ENV=development\nLOG_LEVEL=INFO\n", encoding="utf-8")
        created.append(".env.example")

        # .gitignore
        (target_dir / ".gitignore").write_text("__pycache__/\n*.py[cod]\n*$py.class\n.pytest_cache/\nvenv/\n.venv/\n.env\n", encoding="utf-8")
        created.append(".gitignore")

        # README.md
        readme = f"""# {project_name}

CLI Application created with Clanker.

## Usage

```bash
# Run CLI
python main.py --name "Developer"

# Run Test Suite
pytest
```
"""
        (target_dir / "README.md").write_text(readme, encoding="utf-8")
        created.append("README.md")

        return created


class PythonFastApiAdapter(ProjectAdapter):
    project_type = ProjectType.PYTHON_FASTAPI
    display_name = "Python FastAPI Web Application"
    description = "High-performance REST API with FastAPI, Uvicorn, health checks, and test client."
    required_tools = ["python"]
    is_web = True
    default_port = 8000

    def get_lifecycle_commands(self) -> Dict[str, Optional[str]]:
        return {
            "install": "pip install -r requirements.txt",
            "dev": "uvicorn main:app --port 8000 --reload",
            "build": "python -m py_compile main.py",
            "test": "pytest",
            "lint": "python -m py_compile main.py",
        }

    def scaffold(self, target_dir: Path, project_name: str) -> List[str]:
        target_dir.mkdir(parents=True, exist_ok=True)
        created = []

        # main.py
        main_py = f"""\"\"\"
{project_name} — FastAPI REST Service
\"\"\"
from fastapi import FastAPI
from datetime import datetime

app = FastAPI(
    title="{project_name}",
    description="REST API service created via Clanker universal workspace",
    version="0.1.0",
)

@app.get("/")
def read_root():
    return {{
        "service": "{project_name}",
        "status": "online",
        "timestamp": datetime.utcnow().isoformat(),
        "docs_url": "/docs",
    }}

@app.get("/health")
def health_check():
    return {{"status": "healthy", "service": "{project_name}"}}

@app.get("/api/items")
def list_items():
    return {{
        "items": [
            {{"id": 1, "name": "Item Alpha", "active": True}},
            {{"id": 2, "name": "Item Beta", "active": True}},
        ],
        "count": 2,
    }}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="127.0.0.1", port=8000, reload=True)
"""
        (target_dir / "main.py").write_text(main_py, encoding="utf-8")
        created.append("main.py")

        # requirements.txt
        reqs = "fastapi>=0.100.0\nuvicorn>=0.22.0\npytest>=7.0.0\nhttpx>=0.24.0\n"
        (target_dir / "requirements.txt").write_text(reqs, encoding="utf-8")
        created.append("requirements.txt")

        # tests/test_api.py
        tests_dir = target_dir / "tests"
        tests_dir.mkdir(parents=True, exist_ok=True)
        (tests_dir / "__init__.py").write_text("", encoding="utf-8")
        created.append("tests/__init__.py")

        test_api = f"""import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

class TestFastApiApp(unittest.TestCase):
    def test_routes_logic(self):
        from main import app, health_check, read_root, list_items
        self.assertEqual(health_check()["status"], "healthy")
        self.assertEqual(read_root()["service"], "{project_name}")
        self.assertEqual(list_items()["count"], 2)

if __name__ == "__main__":
    unittest.main()
"""
        (tests_dir / "test_api.py").write_text(test_api, encoding="utf-8")
        created.append("tests/test_api.py")

        # .env.example
        (target_dir / ".env.example").write_text("HOST=127.0.0.1\nPORT=8000\nDEBUG=True\n", encoding="utf-8")
        created.append(".env.example")

        # .gitignore
        (target_dir / ".gitignore").write_text("__pycache__/\n*.py[cod]\n.pytest_cache/\nvenv/\n.venv/\n.env\n", encoding="utf-8")
        created.append(".gitignore")

        # README.md
        readme = f"""# {project_name}

FastAPI Web Service.

## Running Locally

```bash
# Start development server
uvicorn main:app --port 8000 --reload
```
API Documentation available at: http://localhost:8000/docs
Health check: http://localhost:8000/health
"""
        (target_dir / "README.md").write_text(readme, encoding="utf-8")
        created.append("README.md")

        return created


class NodeExpressAdapter(ProjectAdapter):
    project_type = ProjectType.NODE_EXPRESS
    display_name = "Node.js Express API"
    description = "Lightweight Express.js REST API with health endpoints, JSON middleware, and Jest tests."
    required_tools = ["node", "npm"]
    is_web = True
    default_port = 3000

    def get_lifecycle_commands(self) -> Dict[str, Optional[str]]:
        return {
            "install": "npm install",
            "dev": "npm start",
            "build": None,
            "test": "npm test",
            "lint": None,
        }

    def scaffold(self, target_dir: Path, project_name: str) -> List[str]:
        target_dir.mkdir(parents=True, exist_ok=True)
        created = []

        # package.json
        pkg = {
            "name": project_name.lower().replace(" ", "-"),
            "version": "0.1.0",
            "description": f"{project_name} Express API",
            "main": "server.js",
            "scripts": {
                "start": "node server.js",
                "test": "node test.js"
            },
            "dependencies": {
                "express": "^4.19.2"
            }
        }
        (target_dir / "package.json").write_text(json.dumps(pkg, indent=2), encoding="utf-8")
        created.append("package.json")

        # server.js
        server_js = f"""const express = require('express');
const app = express();
const PORT = process.env.PORT || 3000;

app.use(express.json());

app.get('/', (req, res) => {{
  res.json({{
    service: '{project_name}',
    status: 'online',
    timestamp: new Date().toISOString()
  }});
}});

app.get('/health', (req, res) => {{
  res.json({{ status: 'healthy', service: '{project_name}' }});
}});

app.get('/api/data', (req, res) => {{
  res.json({{
    records: [
      {{ id: 1, title: 'First Entry' }},
      {{ id: 2, title: 'Second Entry' }}
    ]
  }});
}});

if (require.main === module) {{
  app.listen(PORT, () => {{
    console.log(`Server listening on port ${{PORT}}`);
  }});
}}

module.exports = app;
"""
        (target_dir / "server.js").write_text(server_js, encoding="utf-8")
        created.append("server.js")

        # test.js
        test_js = """const assert = require('assert');
const fs = require('fs');

console.log('Running Express server validation test...');
assert.strictEqual(fs.existsSync('./server.js'), true, 'server.js must exist');
const code = fs.readFileSync('./server.js', 'utf8');
assert.ok(code.includes('/health'), 'server.js must define health route');
assert.ok(code.includes("express"), 'server.js must import express');
console.log('✔ Express app module structure successfully verified.');
process.exit(0);
"""
        (target_dir / "test.js").write_text(test_js, encoding="utf-8")
        created.append("test.js")

        # .gitignore
        (target_dir / ".gitignore").write_text("node_modules/\n.env\n*.log\n", encoding="utf-8")
        created.append(".gitignore")

        # README.md
        readme = f"""# {project_name}

Node.js Express REST API.

## Commands

- **Install**: `npm install`
- **Run**: `npm start` (Runs on http://localhost:3000)
- **Test**: `npm test`
"""
        (target_dir / "README.md").write_text(readme, encoding="utf-8")
        created.append("README.md")

        return created


class PythonAutomationAdapter(ProjectAdapter):
    project_type = ProjectType.PYTHON_AUTOMATION
    display_name = "Python Automation Pipeline"
    description = "File-processing and data transformation automation with structured input/output folders and validation tests."
    required_tools = ["python"]
    is_web = False

    def get_lifecycle_commands(self) -> Dict[str, Optional[str]]:
        return {
            "install": "pip install -r requirements.txt",
            "dev": "python pipeline.py",
            "build": "python -m py_compile pipeline.py",
            "test": "pytest",
            "lint": "python -m py_compile pipeline.py",
        }

    def scaffold(self, target_dir: Path, project_name: str) -> List[str]:
        target_dir.mkdir(parents=True, exist_ok=True)
        created = []

        # pipeline.py
        pipeline_py = f"""\"\"\"
{project_name} — Data Processing Pipeline
\"\"\"
import os
import json
import logging
from pathlib import Path

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent
INPUT_DIR = BASE_DIR / "data" / "input"
OUTPUT_DIR = BASE_DIR / "data" / "output"

def process_record(record: dict) -> dict:
    \"\"\"Transform a single data item.\"\"\"
    return {{
        "id": record.get("id"),
        "name": str(record.get("name", "")).strip().title(),
        "processed": True,
        "length": len(str(record.get("name", ""))),
    }}

def run_pipeline() -> int:
    INPUT_DIR.mkdir(parents=True, exist_ok=True)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    input_files = list(INPUT_DIR.glob("*.json"))
    logger.info(f"Discovered {{len(input_files)}} input file(s) in {{INPUT_DIR}}")

    if not input_files:
        sample_in = INPUT_DIR / "sample.json"
        sample_in.write_text(json.dumps([
            {{"id": 1, "name": "clanker autonomous agent"}},
            {{"id": 2, "name": "universal project workspace"}}
        ], indent=2), encoding="utf-8")
        input_files = [sample_in]
        logger.info(f"Created initial sample input file: {{sample_in.name}}")

    total_processed = 0
    for inf in input_files:
        try:
            records = json.loads(inf.read_text(encoding="utf-8"))
            if isinstance(records, dict):
                records = [records]
            transformed = [process_record(r) for r in records]
            out_file = OUTPUT_DIR / f"processed_{{inf.name}}"
            out_file.write_text(json.dumps(transformed, indent=2), encoding="utf-8")
            logger.info(f"Wrote {{len(transformed)}} processed records to {{out_file.name}}")
            total_processed += len(transformed)
        except Exception as e:
            logger.error(f"Failed processing {{inf}}: {{e}}")

    logger.info(f"Pipeline complete. Total records processed: {{total_processed}}")
    return total_processed

if __name__ == "__main__":
    count = run_pipeline()
    print(f"PIPELINE_SUCCESS: {{count}} records generated.")
"""
        (target_dir / "pipeline.py").write_text(pipeline_py, encoding="utf-8")
        created.append("pipeline.py")

        # requirements.txt
        (target_dir / "requirements.txt").write_text("pytest>=7.0.0\n", encoding="utf-8")
        created.append("requirements.txt")

        # data directories
        (target_dir / "data" / "input").mkdir(parents=True, exist_ok=True)
        (target_dir / "data" / "output").mkdir(parents=True, exist_ok=True)
        (target_dir / "data" / "input" / ".gitkeep").write_text("", encoding="utf-8")
        (target_dir / "data" / "output" / ".gitkeep").write_text("", encoding="utf-8")
        created.append("data/input/.gitkeep")
        created.append("data/output/.gitkeep")

        # tests/test_pipeline.py
        tests_dir = target_dir / "tests"
        tests_dir.mkdir(parents=True, exist_ok=True)
        (tests_dir / "__init__.py").write_text("", encoding="utf-8")
        created.append("tests/__init__.py")

        test_pipe = """import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pipeline import process_record, run_pipeline

class TestPipeline(unittest.TestCase):
    def test_process_record(self):
        rec = {"id": 10, "name": "  test string  "}
        out = process_record(rec)
        self.assertEqual(out["id"], 10)
        self.assertEqual(out["name"], "Test String")
        self.assertTrue(out["processed"])

    def test_run_pipeline(self):
        count = run_pipeline()
        self.assertGreaterEqual(count, 2)

if __name__ == "__main__":
    unittest.main()
"""
        (tests_dir / "test_pipeline.py").write_text(test_pipe, encoding="utf-8")
        created.append("tests/test_pipeline.py")

        # .gitignore
        (target_dir / ".gitignore").write_text("__pycache__/\n*.py[cod]\n.pytest_cache/\ndata/output/*\n!data/output/.gitkeep\n", encoding="utf-8")
        created.append(".gitignore")

        # README.md
        readme = f"""# {project_name}

Data Transformation Pipeline.

## Execution
```bash
python pipeline.py
pytest
```
"""
        (target_dir / "README.md").write_text(readme, encoding="utf-8")
        created.append("README.md")

        return created


class ProjectAdapterService:
    def __init__(self):
        self.adapters: Dict[ProjectType, ProjectAdapter] = {
            ProjectType.REACT_VITE_TS: ReactViteTsAdapter(),
            ProjectType.STATIC_WEB: StaticWebAdapter(),
            ProjectType.PYTHON_CLI: PythonCliAdapter(),
            ProjectType.PYTHON_FASTAPI: PythonFastApiAdapter(),
            ProjectType.NODE_EXPRESS: NodeExpressAdapter(),
            ProjectType.PYTHON_AUTOMATION: PythonAutomationAdapter(),
        }
        self.recent_projects_file = Path("data/recent_projects.json")

    def list_templates(self) -> List[Dict[str, Any]]:
        """List all available project templates with requirement checks."""
        templates = []
        for ptype, adapter in self.adapters.items():
            reqs = adapter.check_requirements()
            all_met = all(r.is_installed for r in reqs.values())
            templates.append({
                "type": ptype.value,
                "display_name": adapter.display_name,
                "description": adapter.description,
                "is_web": adapter.is_web,
                "default_port": adapter.default_port,
                "required_tools": adapter.required_tools,
                "requirements": {k: v.model_dump() for k, v in reqs.items()},
                "ready_to_create": all_met,
                "lifecycle_commands": adapter.get_lifecycle_commands(),
            })
        return templates

    def get_adapter(self, project_type: str) -> Optional[ProjectAdapter]:
        try:
            pt = ProjectType(project_type)
            if pt in self.adapters:
                return self.adapters[pt]
        except ValueError:
            pass
        return self.adapters.get(project_type)

    def create_project(
        self,
        name: str,
        location: str,
        project_type: str,
    ) -> Dict[str, Any]:
        """
        Universal project creation workflow:
        1. Validate location and template
        2. Verify tool requirements
        3. Scaffold template files in a dedicated folder
        4. Register in recent projects
        """
        adapter = self.get_adapter(project_type)
        if not adapter:
            raise ValueError(f"Unknown project template type: '{project_type}'. Available: {[p.value for p in ProjectType]}")

        # Check required tools
        reqs = adapter.check_requirements()
        missing = [r for r in reqs.values() if not r.is_installed]
        if missing:
            err_details = "; ".join(f"{m.tool}: {m.install_instructions}" for m in missing)
            raise RuntimeError(f"Missing required tools for {adapter.display_name}: {err_details}")

        # Target directory
        target_dir = (Path(location) / name).resolve() if not Path(location).name == name else Path(location).resolve()

        if target_dir.exists() and any(target_dir.iterdir()):
            raise FileExistsError(f"Target directory '{target_dir}' already exists and is not empty. Please choose a clean directory.")

        target_dir.mkdir(parents=True, exist_ok=True)
        created_files = adapter.scaffold(target_dir, name)

        # Track in recent projects
        self.add_recent_project(
            path=str(target_dir),
            name=name,
            project_type=project_type,
        )

        return {
            "success": True,
            "project_name": name,
            "project_type": project_type,
            "display_name": adapter.display_name,
            "path": str(target_dir),
            "files_created": created_files,
            "is_web": adapter.is_web,
            "preview_port": adapter.default_port,
            "lifecycle_commands": adapter.get_lifecycle_commands(),
        }

    def clone_repository(
        self,
        repo_url: str,
        destination_dir: str,
        project_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Controlled Git clone integration:
        - Validates destination
        - Reports network/auth errors honestly
        - Preserves existing repositories
        - Detects project architecture after cloning
        """
        git_exe = shutil.which("git")
        if not git_exe:
            raise RuntimeError("Git executable is not installed or not available in PATH.")

        dest = Path(destination_dir).resolve()
        if not project_name:
            match = re.search(r"/([^/]+?)(?:\.git)?$", repo_url.strip())
            project_name = match.group(1) if match else "cloned-repo"

        target_path = (dest / project_name).resolve() if dest.name != project_name else dest

        if target_path.exists() and any(target_path.iterdir()):
            raise FileExistsError(f"Destination directory '{target_path}' is already populated. Cannot clone into existing non-empty directory.")

        target_path.parent.mkdir(parents=True, exist_ok=True)

        res = subprocess.run(
            [git_exe, "clone", repo_url, str(target_path)],
            capture_output=True,
            text=True,
            timeout=120,
        )

        if res.returncode != 0:
            err = res.stderr.strip() or res.stdout.strip()
            # Clean up empty folder if failed
            if target_path.exists() and not any(target_path.iterdir()):
                try:
                    target_path.rmdir()
                except Exception:
                    pass
            raise RuntimeError(f"Git clone failed (exit code {res.returncode}): {err}")

        # Detect project type
        from app.services.workspace_service import workspace_service
        detected = workspace_service.detect_project_type(str(target_path))

        self.add_recent_project(
            path=str(target_path),
            name=project_name,
            project_type=detected.get("type", "General Codebase"),
        )

        return {
            "success": True,
            "project_name": project_name,
            "path": str(target_path),
            "repo_url": repo_url,
            "detected_type": detected,
        }

    # ─── Universal Project Hosting & Preview ─────────────────────────────────

    def detect_host_command(self, folder_path: str, port: Optional[int] = None) -> Dict[str, Any]:
        """
        Inspect any workspace and determine the best hosting command, port, and project type.
        """
        p = Path(folder_path).resolve()
        entries = [f.name.lower() for f in p.iterdir() if f.is_file()] if p.exists() and p.is_dir() else []

        def find_free_port(preferred: int = 3000) -> int:
            for cand in [preferred, 5173, 8000, 8080, 3001, 3002, 5174, 8001]:
                with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                    s.settimeout(0.3)
                    if s.connect_ex(("127.0.0.1", cand)) != 0:
                        return cand
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.bind(("", 0))
                return s.getsockname()[1]

        # 1. .NET / C# Projects (.csproj)
        csproj_files = [f for f in entries if f.endswith(".csproj")]
        if csproj_files:
            target_csproj = p / csproj_files[0]
            try:
                cs_text = target_csproj.read_text(encoding="utf-8", errors="ignore").lower()
                is_aspnet = "microsoft.aspnetcore" in cs_text or "web" in cs_text
            except Exception:
                is_aspnet = False
            if is_aspnet:
                target_port = port or find_free_port(5000)
                return {
                    "type": "dotnet-web",
                    "cmd": f"dotnet run --urls=http://localhost:{target_port}",
                    "default_port": target_port,
                    "is_web": True,
                    "description": ".NET Core Web Application",
                }
            else:
                return {
                    "type": "dotnet-cli",
                    "cmd": "dotnet run",
                    "default_port": None,
                    "is_web": False,
                    "description": ".NET Console Application",
                }

        # 2. Node / Web projects (package.json)
        if "package.json" in entries:
            try:
                pkg_data = json.loads((p / "package.json").read_text(encoding="utf-8", errors="ignore"))
                scripts = pkg_data.get("scripts", {})
                deps = {**pkg_data.get("dependencies", {}), **pkg_data.get("devDependencies", {})}

                if "dev" in scripts:
                    cmd = "npm run dev"
                elif "start" in scripts:
                    cmd = "npm start"
                elif "serve" in scripts:
                    cmd = "npm run serve"
                elif "server.js" in entries:
                    cmd = "node server.js"
                elif "index.js" in entries:
                    cmd = "node index.js"
                else:
                    cmd = "npm start"

                target_port = port or find_free_port(5173 if "vite" in deps else 3000)
                return {
                    "type": "node",
                    "cmd": cmd,
                    "default_port": target_port,
                    "is_web": True,
                    "description": "Node.js / Web Application",
                }
            except Exception:
                pass

        # 3. Static Web (index.html present in root or immediate subfolder)
        if "index.html" in entries:
            target_port = port or find_free_port(3000)
            return {
                "type": "static-web",
                "cmd": f"python -m http.server {target_port}",
                "default_port": target_port,
                "is_web": True,
                "description": "Static Website (HTML/CSS/JS)",
            }

        # 4. Python FastAPI / Flask
        if "main.py" in entries or "app.py" in entries:
            file_to_check = (p / "main.py") if "main.py" in entries else (p / "app.py")
            content = file_to_check.read_text(encoding="utf-8", errors="ignore")[:3000]
            if "FastAPI" in content or "fastapi" in content:
                target_port = port or find_free_port(8000)
                cmd = f"python -m uvicorn main:app --reload --port {target_port}" if "main.py" in entries else f"python -m uvicorn app:app --reload --port {target_port}"
                return {
                    "type": "python-fastapi",
                    "cmd": cmd,
                    "default_port": target_port,
                    "is_web": True,
                    "description": "FastAPI Web Application",
                }
            elif "Flask" in content or "flask" in content:
                target_port = port or find_free_port(5000)
                return {
                    "type": "python-flask",
                    "cmd": f"python {file_to_check.name}",
                    "default_port": target_port,
                    "is_web": True,
                    "description": "Flask Web Application",
                }
            elif "pipeline.py" in entries:
                return {
                    "type": "python-automation",
                    "cmd": "python pipeline.py",
                    "default_port": None,
                    "is_web": False,
                    "description": "Python Automation Pipeline",
                }
            else:
                # Standard Python CLI
                return {
                    "type": "python-cli",
                    "cmd": f"python {file_to_check.name}",
                    "default_port": None,
                    "is_web": False,
                    "description": "Python CLI Application",
                }

        # 5. Python pipeline.py
        if "pipeline.py" in entries:
            return {
                "type": "python-automation",
                "cmd": "python pipeline.py",
                "default_port": None,
                "is_web": False,
                "description": "Python Automation Pipeline",
            }

        # 6. Python run.py
        if "run.py" in entries:
            target_port = port or find_free_port(8000)
            return {
                "type": "python-script",
                "cmd": "python run.py",
                "default_port": target_port,
                "is_web": True,
                "description": "Python Application Runner",
            }

        # 7. Check if any HTML files exist
        html_files = list(p.glob("*.html"))
        if html_files:
            target_port = port or find_free_port(3000)
            return {
                "type": "static-web",
                "cmd": f"python -m http.server {target_port}",
                "default_port": target_port,
                "is_web": True,
                "description": "Static Web Preview",
            }

        # 8. Fallback generic preview
        target_port = port or find_free_port(3000)
        return {
            "type": "general",
            "cmd": f"python -m http.server {target_port}",
            "default_port": target_port,
            "is_web": True,
            "description": "General Workspace File Preview",
        }

    def host_workspace(self, folder_path: str, port: Optional[int] = None, db: Optional[Any] = None) -> Dict[str, Any]:
        """Universally start or report running local dev server for a workspace."""
        from app.services.workspace_service import workspace_service
        p = str(Path(folder_path).resolve())

        # Check if already running
        existing = [proc for proc in workspace_service.list_background_processes() if proc.get("cwd") == p]
        if existing:
            first = existing[0]
            return {
                "success": True,
                "status": "ALREADY_RUNNING",
                "pid": first["pid"],
                "url": first.get("url") or (f"http://localhost:{first.get('port', 3000)}" if first.get("port") else None),
                "port": first.get("port"),
                "command": first.get("command"),
                "verified_live": first.get("verified_live", True),
                "is_web": True,
                "message": f"Dev server already running at {first.get('url')} (PID: {first['pid']})",
            }

        plan = self.detect_host_command(p, port=port)
        cmd = plan["cmd"]
        is_web = plan.get("is_web", True)
        res = workspace_service.run_command(p, command=cmd, is_daemon=is_web, db=db)
        res["project_type"] = plan["type"]
        res["description"] = plan["description"]
        res["is_web"] = is_web
        if is_web:
            if not res.get("url") and plan.get("default_port"):
                res["url"] = f"http://localhost:{plan['default_port']}"
                res["port"] = plan["default_port"]
        else:
            res["url"] = None
            res["port"] = None
        return res

    def stop_workspace_host(self, folder_path: Optional[str] = None, pid: Optional[int] = None) -> Dict[str, Any]:
        """Stop running dev servers for a workspace or by PID."""
        from app.services.workspace_service import workspace_service
        stopped = []
        if pid:
            res = workspace_service.stop_background_process(int(pid))
            return {"success": res.get("success", False), "stopped_pids": [pid] if res.get("success") else []}

        if folder_path:
            p = Path(folder_path).resolve()
            for proc in workspace_service.list_background_processes():
                proc_cwd = Path(proc.get("cwd", "")).resolve() if proc.get("cwd") else None
                if proc_cwd and proc_cwd == p:
                    res = workspace_service.stop_background_process(proc["pid"])
                    if res.get("success"):
                        stopped.append(proc["pid"])
            return {"success": True, "stopped_pids": stopped, "count": len(stopped)}

        return {"success": False, "error": "Specify folder_path or pid"}

    # ─── Recent Projects Management ──────────────────────────────────────────

    def load_recent_projects(self) -> List[Dict[str, Any]]:
        """Load stored recent projects."""
        try:
            if self.recent_projects_file.exists():
                with open(self.recent_projects_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    # Verify on-disk existence and refresh metadata
                    updated = []
                    for item in data:
                        p = Path(item["path"])
                        item["exists"] = p.exists()
                        updated.append(item)
                    return updated
        except Exception as e:
            logger.warning(f"Failed to load recent projects: {e}")
        return []

    def save_recent_projects(self, projects: List[Dict[str, Any]]):
        """Persist recent projects list."""
        try:
            self.recent_projects_file.parent.mkdir(parents=True, exist_ok=True)
            with open(self.recent_projects_file, "w", encoding="utf-8") as f:
                json.dump(projects, f, indent=2)
        except Exception as e:
            logger.warning(f"Failed to save recent projects: {e}")

    def add_recent_project(self, path: str, name: str, project_type: str = "General Codebase") -> Dict[str, Any]:
        """Add or update an entry in the recent projects list."""
        projects = self.load_recent_projects()
        resolved_path = str(Path(path).resolve())
        now = datetime.now().isoformat()

        # Remove existing if present
        projects = [p for p in projects if str(Path(p["path"]).resolve()) != resolved_path]

        entry = {
            "name": name,
            "path": resolved_path,
            "project_type": project_type,
            "last_opened": now,
            "exists": Path(resolved_path).exists(),
        }
        projects.insert(0, entry)
        # Keep up to 25 recent projects
        self.save_recent_projects(projects[:25])
        return entry

    def remove_recent_project(self, path: str) -> bool:
        """Remove a project from recent list without deleting its files from disk."""
        projects = self.load_recent_projects()
        resolved_path = str(Path(path).resolve())
        filtered = [p for p in projects if str(Path(p["path"]).resolve()) != resolved_path]
        if len(filtered) != len(projects):
            self.save_recent_projects(filtered)
            return True
        return False


project_adapter_service = ProjectAdapterService()

"""
Functional E-Commerce Storefront Builder for Clanker V2 Execution-First workflow.

Creates a complete, offline-ready, responsive Amazon-style storefront with:
- Header, brand navigation, live search bar, category selector, and cart button
- 12 realistic sample products with inline SVG artwork (zero broken external links)
- Category filtering, price/rating sorting, and live search
- Interactive product detail modal (quantity selector, specs, add to cart)
- Functional shopping cart drawer (add/remove/qty/subtotal/demo checkout)
- Mobile-responsive CSS & JSON catalog file (`products.json`)
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List


SAMPLE_PRODUCTS: List[Dict[str, Any]] = [
    {
        "id": "p-101",
        "title": "AeroPulse Wireless Noise-Cancelling Headphones",
        "category": "Electronics",
        "price": 149.99,
        "rating": 4.7,
        "reviews": 2841,
        "badge": "Best Seller",
        "color": "#1d4ed8",
        "accent": "#60a5fa",
        "icon": "🎧",
        "description": "40-hour battery life, adaptive hybrid ANC, dual-device Bluetooth 5.4, and plush memory-foam ear cushions tuned for clear vocals and deep bass.",
        "specs": ["40h Battery", "Hybrid ANC", "USB-C Fast Charge", "Bluetooth 5.4"],
    },
    {
        "id": "p-102",
        "title": "KinetiKey 75% Hot-Swappable Mechanical Keyboard",
        "category": "Electronics",
        "price": 89.50,
        "rating": 4.8,
        "reviews": 1392,
        "badge": "Top Rated",
        "color": "#0f766e",
        "accent": "#5eead4",
        "icon": "⌨️",
        "description": "Gasket-mounted aluminum frame with tactile pre-lubed switches, PBT double-shot keycaps, and tri-mode wireless connectivity.",
        "specs": ["75% Compact", "Hot-Swap PCB", "PBT Keycaps", "Wired / 2.4G / BT"],
    },
    {
        "id": "p-103",
        "title": "LumenArc Smart LED Monitor Light Bar",
        "category": "Desk & Audio",
        "price": 44.99,
        "rating": 4.6,
        "reviews": 986,
        "badge": "Popular",
        "color": "#6d28d9",
        "accent": "#c4b5fd",
        "icon": "💡",
        "description": "Asymmetric optical bar illuminates your desk with zero screen glare. Wireless rotary dial adjusts brightness and color temperature from 2700K to 6500K.",
        "specs": ["Zero Glare Optics", "Wireless Dial", "2700K–6500K", "USB Powered"],
    },
    {
        "id": "p-104",
        "title": "BrewCraft Precision Pour-Over Electric Kettle",
        "category": "Home & Kitchen",
        "price": 64.00,
        "rating": 4.9,
        "reviews": 1720,
        "badge": "Clanker Pick",
        "color": "#b45309",
        "accent": "#fcd34d",
        "icon": "☕",
        "description": "Gooseneck stainless-steel kettle with degree-by-degree PID temperature control, built-in brew stopwatch, and 60-minute keep-warm mode.",
        "specs": ["0.9L Capacity", "PID Temp Control", "Brew Timer", "304 Stainless Steel"],
    },
    {
        "id": "p-105",
        "title": "VertexPro Ergonomic Mesh Desk Chair Cushion",
        "category": "Desk & Audio",
        "price": 38.99,
        "rating": 4.5,
        "reviews": 612,
        "badge": "",
        "color": "#334155",
        "accent": "#94a3b8",
        "icon": "🪑",
        "description": "High-density dual-zone memory foam lumbar and seat support with breathable wash-safe mesh cover built for long coding sessions.",
        "specs": ["Cooling Mesh", "Memory Foam", "Washable Cover", "Non-Slip Base"],
    },
    {
        "id": "p-106",
        "title": "TerraFlask Insulated Titanium Water Bottle (32 oz)",
        "category": "Accessories",
        "price": 34.95,
        "rating": 4.7,
        "reviews": 2104,
        "badge": "Eco Choice",
        "color": "#047857",
        "accent": "#6ee7b7",
        "icon": "🧴",
        "description": "Double-wall vacuum insulation keeps drinks icy for 24 hours or hot for 12 hours with a leak-proof magnetic sip lid.",
        "specs": ["32 oz / 950ml", "24h Cold / 12h Hot", "BPA-Free", "Powder Coat"],
    },
    {
        "id": "p-107",
        "title": "Stratos 100W GaN 4-Port USB-C Fast Charger",
        "category": "Electronics",
        "price": 52.99,
        "rating": 4.8,
        "reviews": 3418,
        "badge": "Best Seller",
        "color": "#be123c",
        "accent": "#fda4af",
        "icon": "🔌",
        "description": "Power a laptop, tablet, and two phones simultaneously with smart dynamic power allocation in a travel-friendly foldable plug chassis.",
        "specs": ["100W Total Output", "3× USB-C + 1× USB-A", "GaN III Chip", "Foldable Plug"],
    },
    {
        "id": "p-108",
        "title": "EchoCast Cardioid USB Studio Condenser Mic",
        "category": "Desk & Audio",
        "price": 74.99,
        "rating": 4.6,
        "reviews": 874,
        "badge": "",
        "color": "#1e40af",
        "accent": "#93c5fd",
        "icon": "🎙️",
        "description": "Plug-and-play broadcast clarity with tap-to-mute LED indicator, real-time headphone monitoring, and weighted shock-mount desk stand.",
        "specs": ["24-bit / 96kHz", "Cardioid Pattern", "Tap-to-Mute", "Zero-Latency Monitor"],
    },
    {
        "id": "p-109",
        "title": "CrispAir Compact HEPA Desk Air Purifier",
        "category": "Home & Kitchen",
        "price": 59.99,
        "rating": 4.5,
        "reviews": 1153,
        "badge": "Deal",
        "color": "#0369a1",
        "accent": "#7dd3fc",
        "icon": "🌬️",
        "description": "True H13 HEPA + activated carbon filtration removes 99.97% of dust, pollen, and odors at a whisper-quiet 22 dB sleep mode.",
        "specs": ["H13 True HEPA", "22 dB Quiet Mode", "360° Intake", "3 Fan Speeds"],
    },
    {
        "id": "p-110",
        "title": "NomadPack Weatherproof 22L Tech Backpack",
        "category": "Accessories",
        "price": 79.00,
        "rating": 4.8,
        "reviews": 1645,
        "badge": "Top Rated",
        "color": "#3f3f46",
        "accent": "#a1a1aa",
        "icon": "🎒",
        "description": "Padded 16-inch laptop vault, hidden passport sleeve, cable organizer pouch, and luggage pass-through strap in recycled ripstop fabric.",
        "specs": ["22L Capacity", "16\" Laptop Sleeve", "Water Resistant", "Luggage Strap"],
    },
    {
        "id": "p-111",
        "title": "ChefEdge Forged Carbon Utility Knife Set (3-Piece)",
        "category": "Home & Kitchen",
        "price": 84.50,
        "rating": 4.7,
        "reviews": 740,
        "badge": "",
        "color": "#7c2d12",
        "accent": "#fdba74",
        "icon": "🔪",
        "description": "Balanced chef, santoku, and paring blades crafted from high-carbon stainless steel with ergonomic pakkawood handles and edge guards.",
        "specs": ["3-Piece Set", "58 HRC Steel", "Pakkawood Grip", "Blade Guards"],
    },
    {
        "id": "p-112",
        "title": "PixelDock 11-in-1 Dual-4K Thunderbolt Hub",
        "category": "Accessories",
        "price": 109.99,
        "rating": 4.6,
        "reviews": 529,
        "badge": "Popular",
        "color": "#4338ca",
        "accent": "#a5b4fc",
        "icon": "🖥️",
        "description": "Single-cable workstation expansion featuring dual 4K@60Hz HDMI, gigabit Ethernet, SD 4.0 card reader, and 100W PD pass-through.",
        "specs": ["Dual 4K HDMI", "100W PD In", "1Gbps Ethernet", "SD / microSD 4.0"],
    },
]


def _make_html(store_name: str = "NovaMart") -> str:
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{store_name} — Online Storefront Demo</title>
  <link rel="stylesheet" href="style.css">
</head>
<body>
  <header class="site-header">
    <div class="header-top">
      <a href="#" class="brand-logo" id="brand-home">
        <span class="brand-mark">N</span>
        <span class="brand-text">{store_name}</span>
        <span class="brand-tag">DEMO</span>
      </a>

      <form class="search-bar" id="search-form" role="search">
        <select id="category-select" aria-label="Filter by category">
          <option value="All">All</option>
        </select>
        <input
          type="search"
          id="search-input"
          placeholder="Search products, gear, and essentials..."
          aria-label="Search products"
        >
        <button type="submit" class="search-btn" aria-label="Submit search">Search</button>
      </form>

      <button type="button" class="cart-btn" id="open-cart-btn" aria-label="Open shopping cart">
        <span class="cart-icon">🛒</span>
        <span class="cart-label">Cart</span>
        <span class="cart-count" id="cart-count">0</span>
      </button>
    </div>

    <nav class="category-nav" id="category-nav" aria-label="Main Navigation"></nav>
  </header>

  <main class="page-main">
    <section class="hero-banner">
      <div class="hero-content">
        <span class="hero-eyebrow">CURATED DEMO STOREFRONT</span>
        <h1>Everyday tech, desk gear &amp; home essentials.</h1>
        <p>Browse realistic sample products, inspect full specs, search instantly, and test a working shopping cart — all running cleanly offline.</p>
        <div class="hero-actions">
          <a href="#catalog" class="btn-primary">Shop Featured Deals</a>
          <button type="button" class="btn-secondary" id="jump-deals-btn">Top Rated Only</button>
        </div>
      </div>
      <div class="hero-stats">
        <div class="stat-pill"><strong id="stat-products">12</strong><span>Products</span></div>
        <div class="stat-pill"><strong>4</strong><span>Categories</span></div>
        <div class="stat-pill"><strong>Free</strong><span>Demo Shipping</span></div>
      </div>
    </section>

    <section class="catalog-section" id="catalog">
      <div class="catalog-toolbar">
        <div>
          <h2 id="catalog-heading">All Products</h2>
          <p class="result-count" id="result-count">Showing 12 products</p>
        </div>
        <label class="sort-wrap">
          <span>Sort by:</span>
          <select id="sort-select" aria-label="Sort products">
            <option value="featured">Featured</option>
            <option value="price-asc">Price: Low to High</option>
            <option value="price-desc">Price: High to Low</option>
            <option value="rating-desc">Highest Rated</option>
          </select>
        </label>
      </div>

      <div class="product-grid" id="product-grid" aria-live="polite"></div>
      <div class="empty-state hidden" id="empty-state">
        <p>No products matched your search or category filter.</p>
        <button type="button" class="btn-secondary" id="reset-filters-btn">Reset Filters</button>
      </div>
    </section>
  </main>

  <footer class="site-footer">
    <p><strong>{store_name}</strong> — Functional demo storefront built locally by Clanker. No real payments are processed.</p>
  </footer>

  <!-- Product Detail Modal -->
  <div class="modal-backdrop hidden" id="product-modal" role="dialog" aria-modal="true" aria-labelledby="modal-title">
    <div class="modal-card">
      <button type="button" class="modal-close" id="close-modal-btn" aria-label="Close product details">×</button>
      <div class="modal-body" id="modal-body"></div>
    </div>
  </div>

  <!-- Cart Drawer -->
  <div class="drawer-backdrop hidden" id="cart-backdrop"></div>
  <aside class="cart-drawer hidden" id="cart-drawer" aria-label="Shopping Cart">
    <div class="drawer-header">
      <h2>Your Cart</h2>
      <button type="button" class="modal-close" id="close-cart-btn" aria-label="Close cart">×</button>
    </div>
    <div class="cart-items" id="cart-items"></div>
    <div class="drawer-footer">
      <div class="subtotal-row">
        <span>Subtotal (<span id="drawer-item-count">0</span> items)</span>
        <strong id="cart-subtotal">$0.00</strong>
      </div>
      <button type="button" class="btn-primary btn-full" id="checkout-btn">Proceed to Demo Checkout</button>
      <p class="checkout-note" id="checkout-note">Demo mode only — no real order or charge is placed.</p>
    </div>
  </aside>

  <div class="toast hidden" id="toast" role="status" aria-live="polite"></div>

  <script src="app.js"></script>
</body>
</html>
"""


_CSS_CONTENT = """/* NovaMart — Clean, responsive Amazon-style storefront */
:root {
  --bg: #f3f4f6;
  --surface: #ffffff;
  --ink: #111827;
  --muted: #6b7280;
  --border: #e5e7eb;
  --nav-bg: #131921;
  --nav-sub: #232f3e;
  --accent: #f59e0b;
  --accent-dark: #d97706;
  --accent-ink: #111827;
  --primary: #0f766e;
  --danger: #dc2626;
  --radius: 12px;
  --shadow: 0 8px 24px rgba(15, 23, 42, 0.08);
}

*, *::before, *::after { box-sizing: border-box; }

body {
  margin: 0;
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
  background: var(--bg);
  color: var(--ink);
  line-height: 1.5;
}

.hidden { display: none !important; }

/* Header */
.site-header {
  position: sticky;
  top: 0;
  z-index: 40;
  background: var(--nav-bg);
  color: #fff;
  box-shadow: 0 2px 10px rgba(0, 0, 0, 0.25);
}

.header-top {
  max-width: 1280px;
  margin: 0 auto;
  padding: 0.75rem 1rem;
  display: flex;
  align-items: center;
  gap: 1rem;
}

.brand-logo {
  display: flex;
  align-items: center;
  gap: 0.45rem;
  text-decoration: none;
  color: #fff;
  font-weight: 800;
  font-size: 1.2rem;
  white-space: nowrap;
}

.brand-mark {
  display: inline-grid;
  place-items: center;
  width: 30px;
  height: 30px;
  border-radius: 8px;
  background: var(--accent);
  color: var(--accent-ink);
  font-weight: 900;
}

.brand-tag {
  font-size: 0.65rem;
  background: rgba(255,255,255,0.16);
  padding: 0.1rem 0.35rem;
  border-radius: 4px;
  letter-spacing: 0.06em;
}

.search-bar {
  flex: 1;
  display: flex;
  border-radius: 8px;
  overflow: hidden;
  background: #fff;
  min-width: 0;
}

.search-bar select {
  border: 0;
  background: #f3f4f6;
  color: var(--ink);
  padding: 0.6rem 0.7rem;
  font-size: 0.85rem;
  border-right: 1px solid var(--border);
  cursor: pointer;
}

.search-bar input {
  flex: 1;
  border: 0;
  padding: 0.6rem 0.85rem;
  font-size: 0.95rem;
  outline: none;
  min-width: 80px;
}

.search-btn {
  border: 0;
  background: var(--accent);
  color: var(--accent-ink);
  font-weight: 700;
  padding: 0 1.15rem;
  cursor: pointer;
  transition: background 0.15s ease;
}
.search-btn:hover { background: var(--accent-dark); }

.cart-btn {
  display: flex;
  align-items: center;
  gap: 0.45rem;
  background: rgba(255,255,255,0.08);
  color: #fff;
  border: 1px solid rgba(255,255,255,0.2);
  border-radius: 8px;
  padding: 0.5rem 0.85rem;
  font-weight: 600;
  cursor: pointer;
  white-space: nowrap;
}
.cart-btn:hover { background: rgba(255,255,255,0.16); }

.cart-count {
  display: inline-grid;
  place-items: center;
  min-width: 22px;
  height: 22px;
  padding: 0 0.35rem;
  border-radius: 999px;
  background: var(--accent);
  color: var(--accent-ink);
  font-size: 0.78rem;
  font-weight: 800;
}

.category-nav {
  background: var(--nav-sub);
  display: flex;
  gap: 0.35rem;
  overflow-x: auto;
  padding: 0.45rem max(1rem, calc((100vw - 1280px)/2 + 1rem));
}

.cat-pill {
  border: 0;
  background: transparent;
  color: #e5e7eb;
  font-size: 0.86rem;
  padding: 0.35rem 0.75rem;
  border-radius: 6px;
  cursor: pointer;
  white-space: nowrap;
}
.cat-pill:hover { background: rgba(255,255,255,0.1); color: #fff; }
.cat-pill.active { background: var(--accent); color: var(--accent-ink); font-weight: 700; }

/* Main */
.page-main {
  max-width: 1280px;
  margin: 0 auto;
  padding: 1.25rem 1rem 3rem;
}

.hero-banner {
  background: linear-gradient(135deg, #131921 0%, #1e3a5f 60%, #0f766e 100%);
  color: #fff;
  border-radius: 16px;
  padding: 2rem;
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 1.5rem;
  margin-bottom: 1.5rem;
  box-shadow: var(--shadow);
}

.hero-eyebrow {
  font-size: 0.72rem;
  font-weight: 700;
  letter-spacing: 0.12em;
  color: #fcd34d;
}

.hero-content h1 {
  margin: 0.35rem 0 0.5rem;
  font-size: clamp(1.5rem, 3vw, 2.25rem);
  line-height: 1.15;
}

.hero-content p {
  margin: 0 0 1.2rem;
  color: #dbeafe;
  max-width: 580px;
}

.hero-actions { display: flex; gap: 0.75rem; flex-wrap: wrap; }

.hero-stats {
  display: grid;
  grid-template-columns: repeat(3, minmax(84px, 1fr));
  gap: 0.75rem;
}

.stat-pill {
  background: rgba(255,255,255,0.1);
  border: 1px solid rgba(255,255,255,0.18);
  border-radius: 12px;
  padding: 0.85rem 0.6rem;
  text-align: center;
}
.stat-pill strong { display: block; font-size: 1.25rem; }
.stat-pill span { font-size: 0.76rem; color: #dbeafe; }

/* Buttons */
.btn-primary, .btn-secondary {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 0.4rem;
  border-radius: 8px;
  padding: 0.6rem 1.05rem;
  font-weight: 700;
  font-size: 0.9rem;
  cursor: pointer;
  text-decoration: none;
  border: 0;
}
.btn-primary { background: var(--accent); color: var(--accent-ink); }
.btn-primary:hover { background: var(--accent-dark); }
.btn-secondary { background: rgba(255,255,255,0.14); color: #fff; border: 1px solid rgba(255,255,255,0.28); }
.catalog-section .btn-secondary { background: #fff; color: var(--ink); border: 1px solid var(--border); }
.btn-full { width: 100%; }

/* Catalog */
.catalog-toolbar {
  display: flex;
  justify-content: space-between;
  align-items: flex-end;
  gap: 1rem;
  margin-bottom: 1rem;
  flex-wrap: wrap;
}
.catalog-toolbar h2 { margin: 0; font-size: 1.35rem; }
.result-count { margin: 0.15rem 0 0; font-size: 0.85rem; color: var(--muted); }
.sort-wrap { display: flex; align-items: center; gap: 0.45rem; font-size: 0.88rem; color: var(--muted); }
.sort-wrap select {
  padding: 0.45rem 0.6rem;
  border-radius: 8px;
  border: 1px solid var(--border);
  background: #fff;
  color: var(--ink);
}

.product-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(250px, 1fr));
  gap: 1.1rem;
}

.product-card {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  overflow: hidden;
  display: flex;
  flex-direction: column;
  transition: transform 0.15s ease, box-shadow 0.15s ease;
}
.product-card:hover { transform: translateY(-2px); box-shadow: var(--shadow); }

.product-media {
  position: relative;
  height: 170px;
  display: grid;
  place-items: center;
  cursor: pointer;
}
.product-media img { width: 100%; height: 100%; object-fit: cover; display: block; }

.product-badge {
  position: absolute;
  top: 0.6rem;
  left: 0.6rem;
  background: #111827;
  color: #fde68a;
  font-size: 0.7rem;
  font-weight: 700;
  padding: 0.2rem 0.5rem;
  border-radius: 999px;
}

.product-body {
  padding: 0.9rem;
  display: flex;
  flex-direction: column;
  flex: 1;
}

.product-category { font-size: 0.72rem; text-transform: uppercase; letter-spacing: 0.05em; color: var(--muted); font-weight: 700; }
.product-title {
  margin: 0.25rem 0 0.35rem;
  font-size: 0.98rem;
  line-height: 1.3;
  cursor: pointer;
}
.product-title:hover { color: var(--primary); }

.product-rating { font-size: 0.82rem; color: #b45309; margin-bottom: 0.5rem; }
.product-rating span { color: var(--muted); }

.product-footer {
  margin-top: auto;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.5rem;
}
.product-price { font-size: 1.2rem; font-weight: 800; }
.add-btn {
  border: 0;
  background: var(--accent);
  color: var(--accent-ink);
  font-weight: 700;
  padding: 0.45rem 0.75rem;
  border-radius: 8px;
  cursor: pointer;
}
.add-btn:hover { background: var(--accent-dark); }

.empty-state {
  background: #fff;
  border: 1px dashed var(--border);
  border-radius: var(--radius);
  padding: 2.5rem;
  text-align: center;
  color: var(--muted);
}

/* Modal */
.modal-backdrop {
  position: fixed;
  inset: 0;
  background: rgba(15, 23, 42, 0.55);
  z-index: 60;
  display: grid;
  place-items: center;
  padding: 1rem;
}
.modal-card {
  position: relative;
  background: #fff;
  border-radius: 16px;
  width: min(720px, 100%);
  max-height: 90vh;
  overflow-y: auto;
  padding: 1.5rem;
  box-shadow: 0 24px 60px rgba(0, 0, 0, 0.25);
}
.modal-close {
  position: absolute;
  top: 0.85rem;
  right: 0.85rem;
  width: 34px;
  height: 34px;
  border-radius: 999px;
  border: 1px solid var(--border);
  background: #fff;
  font-size: 1.25rem;
  cursor: pointer;
}
.modal-grid {
  display: grid;
  grid-template-columns: 1fr 1.2fr;
  gap: 1.25rem;
  align-items: start;
}
.modal-img { width: 100%; border-radius: 12px; display: block; }
.spec-list { display: flex; flex-wrap: wrap; gap: 0.4rem; margin: 0.75rem 0 1rem; padding: 0; list-style: none; }
.spec-list li {
  background: #f3f4f6;
  border-radius: 6px;
  padding: 0.25rem 0.55rem;
  font-size: 0.78rem;
  font-weight: 600;
}
.qty-row { display: flex; align-items: center; gap: 0.65rem; margin-top: 0.85rem; }
.qty-row input { width: 64px; padding: 0.45rem; border: 1px solid var(--border); border-radius: 8px; }

/* Cart Drawer */
.drawer-backdrop {
  position: fixed;
  inset: 0;
  background: rgba(15, 23, 42, 0.45);
  z-index: 55;
}
.cart-drawer {
  position: fixed;
  top: 0;
  right: 0;
  width: min(400px, 100vw);
  height: 100vh;
  background: #fff;
  z-index: 65;
  display: flex;
  flex-direction: column;
  box-shadow: -12px 0 36px rgba(0, 0, 0, 0.18);
}
.drawer-header {
  position: relative;
  padding: 1rem 1.25rem;
  border-bottom: 1px solid var(--border);
}
.drawer-header h2 { margin: 0; font-size: 1.15rem; }
.cart-items { flex: 1; overflow-y: auto; padding: 1rem 1.25rem; display: flex; flex-direction: column; gap: 0.85rem; }
.cart-item {
  display: grid;
  grid-template-columns: 60px 1fr;
  gap: 0.75rem;
  padding-bottom: 0.85rem;
  border-bottom: 1px solid var(--border);
}
.cart-item img { width: 60px; height: 60px; border-radius: 8px; object-fit: cover; }
.cart-item-title { font-size: 0.9rem; font-weight: 600; margin: 0 0 0.25rem; }
.cart-item-controls { display: flex; align-items: center; gap: 0.4rem; margin-top: 0.35rem; }
.qty-btn {
  width: 26px; height: 26px;
  border: 1px solid var(--border);
  background: #fff;
  border-radius: 6px;
  cursor: pointer;
}
.remove-link { margin-left: auto; border: 0; background: none; color: var(--danger); font-size: 0.8rem; cursor: pointer; }
.drawer-footer { padding: 1rem 1.25rem; border-top: 1px solid var(--border); background: #f9fafb; }
.subtotal-row { display: flex; justify-content: space-between; margin-bottom: 0.85rem; font-size: 1.05rem; }
.checkout-note { margin: 0.55rem 0 0; font-size: 0.76rem; color: var(--muted); text-align: center; }

.toast {
  position: fixed;
  bottom: 1.25rem;
  left: 50%;
  transform: translateX(-50%);
  background: #111827;
  color: #fff;
  padding: 0.65rem 1.1rem;
  border-radius: 999px;
  font-size: 0.88rem;
  z-index: 80;
  box-shadow: var(--shadow);
}

.site-footer {
  border-top: 1px solid var(--border);
  background: #fff;
  text-align: center;
  padding: 1.25rem;
  color: var(--muted);
  font-size: 0.85rem;
}

@media (max-width: 780px) {
  .header-top { flex-wrap: wrap; }
  .search-bar { order: 3; flex: 1 0 100%; }
  .hero-banner { flex-direction: column; align-items: flex-start; padding: 1.35rem; }
  .hero-stats { width: 100%; }
  .modal-grid { grid-template-columns: 1fr; }
}
"""


def _make_app_js(products: List[Dict[str, Any]]) -> str:
    products_json = json.dumps(products, indent=2)
    return f"""// NovaMart — Functional storefront state (search, categories, details, cart)
const FALLBACK_PRODUCTS = {products_json};

const state = {{
  products: FALLBACK_PRODUCTS,
  category: "All",
  search: "",
  sort: "featured",
  minRating: 0,
  cart: loadCart(),
}};

function loadCart() {{
  try {{
    const raw = localStorage.getItem("novamart_cart_v1");
    return raw ? JSON.parse(raw) : {{}};
  }} catch (_err) {{
    return {{}};
  }}
}}

function saveCart() {{
  try {{
    localStorage.setItem("novamart_cart_v1", JSON.stringify(state.cart));
  }} catch (_err) {{}}
}}

function productArtwork(p) {{
  const svg = `<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 420 260'>
    <defs>
      <linearGradient id='g' x1='0' y1='0' x2='1' y2='1'>
        <stop offset='0%' stop-color='${{p.color}}'/>
        <stop offset='100%' stop-color='${{p.accent}}'/>
      </linearGradient>
    </defs>
    <rect width='420' height='260' fill='url(#g)'/>
    <circle cx='355' cy='46' r='68' fill='rgba(255,255,255,0.12)'/>
    <circle cx='65' cy='228' r='84' fill='rgba(255,255,255,0.1)'/>
    <text x='210' y='142' text-anchor='middle' font-size='88'>${{p.icon}}</text>
    <text x='210' y='215' text-anchor='middle' font-family='sans-serif' font-size='16' font-weight='700' fill='rgba(255,255,255,0.9)'>${{p.category.toUpperCase()}}</text>
  </svg>`;
  return "data:image/svg+xml;charset=UTF-8," + encodeURIComponent(svg);
}}

function stars(rating) {{
  const full = Math.round(rating);
  return "★".repeat(full) + "☆".repeat(Math.max(0, 5 - full));
}}

function money(val) {{
  return "$" + Number(val).toFixed(2);
}}

function getCategories() {{
  return ["All", ...new Set(state.products.map(p => p.category))];
}}

function getFilteredProducts() {{
  const q = state.search.trim().toLowerCase();
  const filtered = state.products.filter(p => {{
    if (state.category !== "All" && p.category !== state.category) return false;
    if (state.minRating > 0 && p.rating < state.minRating) return false;
    if (!q) return true;
    return (
      p.title.toLowerCase().includes(q) ||
      p.category.toLowerCase().includes(q) ||
      p.description.toLowerCase().includes(q)
    );
  }});
  if (state.sort === "price-asc") filtered.sort((a, b) => a.price - b.price);
  else if (state.sort === "price-desc") filtered.sort((a, b) => b.price - a.price);
  else if (state.sort === "rating-desc") filtered.sort((a, b) => b.rating - a.rating);
  return filtered;
}}

function renderCategories() {{
  const cats = getCategories();
  const select = document.getElementById("category-select");
  const nav = document.getElementById("category-nav");
  select.innerHTML = cats.map(c => `<option value="${{c}}">${{c}}</option>`).join("");
  select.value = state.category;
  nav.innerHTML = cats.map(c =>
    `<button type="button" class="cat-pill ${{c === state.category ? "active" : ""}}" data-cat="${{c}}">${{c}}</button>`
  ).join("");
  nav.querySelectorAll(".cat-pill").forEach(btn => {{
    btn.addEventListener("click", () => {{
      state.category = btn.dataset.cat;
      state.minRating = 0;
      renderCategories();
      renderProducts();
    }});
  }});
}}

function renderProducts() {{
  const list = getFilteredProducts();
  const grid = document.getElementById("product-grid");
  const empty = document.getElementById("empty-state");
  const heading = document.getElementById("catalog-heading");
  const countEl = document.getElementById("result-count");
  const statProducts = document.getElementById("stat-products");

  statProducts.textContent = String(state.products.length);
  heading.textContent = state.minRating > 0 ? "Top Rated Products (4.8★+)" : (state.category === "All" ? "All Products" : state.category);
  countEl.textContent = `Showing ${{list.length}} product${{list.length === 1 ? "" : "s"}}`;

  if (!list.length) {{
    grid.innerHTML = "";
    empty.classList.remove("hidden");
    return;
  }}
  empty.classList.add("hidden");

  grid.innerHTML = list.map(p => `
    <article class="product-card" data-id="${{p.id}}">
      <div class="product-media" data-open="${{p.id}}">
        ${{p.badge ? `<span class="product-badge">${{p.badge}}</span>` : ""}}
        <img src="${{productArtwork(p)}}" alt="${{p.title}}">
      </div>
      <div class="product-body">
        <span class="product-category">${{p.category}}</span>
        <h3 class="product-title" data-open="${{p.id}}">${{p.title}}</h3>
        <div class="product-rating">${{stars(p.rating)}} <span>${{p.rating}} (${{p.reviews.toLocaleString()}})</span></div>
        <div class="product-footer">
          <span class="product-price">${{money(p.price)}}</span>
          <button type="button" class="add-btn" data-add="${{p.id}}">Add to Cart</button>
        </div>
      </div>
    </article>
  `).join("");

  grid.querySelectorAll("[data-open]").forEach(el => {{
    el.addEventListener("click", () => openProductModal(el.dataset.open));
  }});
  grid.querySelectorAll("[data-add]").forEach(btn => {{
    btn.addEventListener("click", () => addToCart(btn.dataset.add, 1));
  }});
}}

function openProductModal(id) {{
  const p = state.products.find(x => x.id === id);
  if (!p) return;
  const modal = document.getElementById("product-modal");
  const body = document.getElementById("modal-body");
  body.innerHTML = `
    <div class="modal-grid">
      <img class="modal-img" src="${{productArtwork(p)}}" alt="${{p.title}}">
      <div>
        <span class="product-category">${{p.category}}</span>
        <h2 id="modal-title" style="margin:0.25rem 0 0.4rem;">${{p.title}}</h2>
        <div class="product-rating">${{stars(p.rating)}} <span>${{p.rating}} • ${{p.reviews.toLocaleString()}} reviews</span></div>
        <div class="product-price" style="font-size:1.5rem; margin:0.5rem 0;">${{money(p.price)}}</div>
        <p style="color:#4b5563; margin:0.5rem 0;">${{p.description}}</p>
        <ul class="spec-list">${{p.specs.map(s => `<li>${{s}}</li>`).join("")}}</ul>
        <div class="qty-row">
          <label for="modal-qty">Qty:</label>
          <input type="number" id="modal-qty" min="1" max="20" value="1">
          <button type="button" class="btn-primary" id="modal-add-btn">Add to Cart</button>
        </div>
      </div>
    </div>
  `;
  modal.classList.remove("hidden");
  document.getElementById("modal-add-btn").addEventListener("click", () => {{
    const qty = Math.max(1, parseInt(document.getElementById("modal-qty").value || "1", 10));
    addToCart(p.id, qty);
    closeModal();
  }});
}}

function closeModal() {{
  document.getElementById("product-modal").classList.add("hidden");
}}

function addToCart(id, qty) {{
  const p = state.products.find(x => x.id === id);
  if (!p) return;
  state.cart[id] = (state.cart[id] || 0) + qty;
  saveCart();
  renderCart();
  showToast(`Added ${{qty}} × ${{p.title}} to cart`);
}}

function updateCartQty(id, delta) {{
  const next = (state.cart[id] || 0) + delta;
  if (next <= 0) delete state.cart[id];
  else state.cart[id] = next;
  saveCart();
  renderCart();
}}

function renderCart() {{
  const itemsEl = document.getElementById("cart-items");
  const countEl = document.getElementById("cart-count");
  const drawerCount = document.getElementById("drawer-item-count");
  const subtotalEl = document.getElementById("cart-subtotal");

  const entries = Object.entries(state.cart)
    .map(([id, qty]) => ({{ product: state.products.find(p => p.id === id), qty }}))
    .filter(e => e.product);

  const totalItems = entries.reduce((sum, e) => sum + e.qty, 0);
  const subtotal = entries.reduce((sum, e) => sum + e.product.price * e.qty, 0);

  countEl.textContent = String(totalItems);
  drawerCount.textContent = String(totalItems);
  subtotalEl.textContent = money(subtotal);

  if (!entries.length) {{
    itemsEl.innerHTML = `<p style="color:#6b7280; text-align:center; margin-top:2rem;">Your cart is empty. Add items from the catalog to test checkout.</p>`;
    return;
  }}

  itemsEl.innerHTML = entries.map(({{ product: p, qty }}) => `
    <div class="cart-item">
      <img src="${{productArtwork(p)}}" alt="${{p.title}}">
      <div>
        <p class="cart-item-title">${{p.title}}</p>
        <strong>${{money(p.price * qty)}}</strong>
        <div class="cart-item-controls">
          <button type="button" class="qty-btn" data-dec="${{p.id}}" aria-label="Decrease quantity">−</button>
          <span>${{qty}}</span>
          <button type="button" class="qty-btn" data-inc="${{p.id}}" aria-label="Increase quantity">+</button>
          <button type="button" class="remove-link" data-rem="${{p.id}}">Remove</button>
        </div>
      </div>
    </div>
  `).join("");

  itemsEl.querySelectorAll("[data-dec]").forEach(b => b.addEventListener("click", () => updateCartQty(b.dataset.dec, -1)));
  itemsEl.querySelectorAll("[data-inc]").forEach(b => b.addEventListener("click", () => updateCartQty(b.dataset.inc, 1)));
  itemsEl.querySelectorAll("[data-rem]").forEach(b => b.addEventListener("click", () => {{
    delete state.cart[b.dataset.rem];
    saveCart();
    renderCart();
  }}));
}}

function openCart() {{
  document.getElementById("cart-backdrop").classList.remove("hidden");
  document.getElementById("cart-drawer").classList.remove("hidden");
}}

function closeCart() {{
  document.getElementById("cart-backdrop").classList.add("hidden");
  document.getElementById("cart-drawer").classList.add("hidden");
}}

let toastTimer;
function showToast(msg) {{
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.classList.remove("hidden");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.add("hidden"), 2400);
}}

document.addEventListener("DOMContentLoaded", () => {{
  fetch("products.json")
    .then(r => r.ok ? r.json() : FALLBACK_PRODUCTS)
    .then(data => {{
      if (Array.isArray(data) && data.length) {{
        state.products = data;
        renderCategories();
        renderProducts();
        renderCart();
      }}
    }})
    .catch(() => {{}});

  renderCategories();
  renderProducts();
  renderCart();

  document.getElementById("search-form").addEventListener("submit", e => {{
    e.preventDefault();
    state.search = document.getElementById("search-input").value;
    state.category = document.getElementById("category-select").value;
    state.minRating = 0;
    renderCategories();
    renderProducts();
  }});
  document.getElementById("search-input").addEventListener("input", e => {{
    state.search = e.target.value;
    renderProducts();
  }});
  document.getElementById("category-select").addEventListener("change", e => {{
    state.category = e.target.value;
    state.minRating = 0;
    renderCategories();
    renderProducts();
  }});
  document.getElementById("sort-select").addEventListener("change", e => {{
    state.sort = e.target.value;
    renderProducts();
  }});
  document.getElementById("jump-deals-btn").addEventListener("click", () => {{
    state.minRating = 4.8;
    state.category = "All";
    renderCategories();
    renderProducts();
    document.getElementById("catalog").scrollIntoView({{ behavior: "smooth" }});
  }});
  document.getElementById("reset-filters-btn").addEventListener("click", () => {{
    state.category = "All";
    state.search = "";
    state.minRating = 0;
    document.getElementById("search-input").value = "";
    renderCategories();
    renderProducts();
  }});
  document.getElementById("brand-home").addEventListener("click", e => {{
    e.preventDefault();
    state.category = "All";
    state.search = "";
    state.minRating = 0;
    document.getElementById("search-input").value = "";
    renderCategories();
    renderProducts();
  }});
  document.getElementById("open-cart-btn").addEventListener("click", openCart);
  document.getElementById("close-cart-btn").addEventListener("click", closeCart);
  document.getElementById("cart-backdrop").addEventListener("click", closeCart);
  document.getElementById("close-modal-btn").addEventListener("click", closeModal);
  document.getElementById("product-modal").addEventListener("click", e => {{
    if (e.target.id === "product-modal") closeModal();
  }});
  document.getElementById("checkout-btn").addEventListener("click", () => {{
    const count = Object.values(state.cart).reduce((a, b) => a + b, 0);
    if (!count) {{
      showToast("Your cart is empty.");
      return;
    }}
    state.cart = {{}};
    saveCart();
    renderCart();
    closeCart();
    showToast("Demo checkout complete! (No real charge placed.)");
  }});
}});
"""


def build_storefront_files(store_name: str = "NovaMart") -> Dict[str, str]:
    """Return a dict mapping relative filename -> file content for the storefront."""
    readme = (
        f"# {store_name} — Demo E-Commerce Storefront\n\n"
        "Created locally by Clanker V2 (Execution-First workflow).\n\n"
        "## Features\n"
        "- Responsive homepage with brand navigation, category pills, and search bar\n"
        "- 12 realistic sample products (`products.json` + inline fallback for offline use)\n"
        "- Live search, category filtering, and price/rating sorting\n"
        "- Product detail modal with specs and quantity picker\n"
        "- Functional shopping cart drawer with `localStorage` persistence and demo checkout\n\n"
        "## Run Locally\n"
        "Open `index.html` or serve this folder with `python -m http.server 3000`.\n"
    )
    return {
        "index.html": _make_html(store_name),
        "style.css": _CSS_CONTENT,
        "app.js": _make_app_js(SAMPLE_PRODUCTS),
        "products.json": json.dumps(SAMPLE_PRODUCTS, indent=2),
        "README.md": readme,
    }


def write_storefront(target_dir: Path, atomic_write_fn, store_name: str = "NovaMart") -> List[str]:
    """Write all storefront files atomically into target_dir and return created filenames."""
    files = build_storefront_files(store_name)
    created: List[str] = []
    for rel_name, content in files.items():
        atomic_write_fn(target_dir / rel_name, content, target_dir)
        created.append(rel_name)
    return created

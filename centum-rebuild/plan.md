# Plan
## Task type: landing_page

## Sections
1. Hero section: Headline, subheadline, price/sale tag, CTA buttons (Buy/Demo).
2. PageSpeed Proof: Large visual stats (100/100/100/100).
3. Value Proposition: 6 benefit cards (Zero bloat, SEO, AdSense, Layouts, Language support, Dark mode).
4. Feature Comparison: Centum vs. SEOPlus table.
5. Pricing & FAQ: One-time license, FAQ section.

## Copy
- Headline: "The Blogger template that scores PageSpeed 100."
- Tagline: "Zero bloat. Full features. Perfect scores."
- CTA: "Get Centum for $9"

## Facts
- Scores: 100/100/100/100 (Performance, Accessibility, Best Practices, SEO) - Measured Dec 1, 2026.
- Price: $9 (Launch sale until Dec 16), then $19.
- Features: 8 layouts, RTL/LTR support.

## Motion
8 subtle animations: Fade-in hero, Slide-up stats, Staggered card entry, Hover-scale buttons, Smooth scroll to FAQ, Tab switching, Accordion expand, Dark-mode toggle transition.

## SEO
- Title: Centum - The World's Fastest Blogger Template
- Description: Achieve 100/100 PageSpeed scores with Centum. Zero bloat, SEO-optimized, AdSense-ready. Perfect for bloggers and magazine sites.
- OpenGraph/Twitter: Standard meta tags included.

## JSON-LD
- Product schema for Centum license.
- FAQ schema for setup and features.

## GEO
- robots.txt: Disallow /admin.
- sitemap.xml: Standard structure.
- llms.txt: Basic project overview.

## Font + CLS
- Fonts: System-ui/sans-serif.
- CLS: Reserved dimensions for images/ads. No external fonts.

## Mobile
- 390px responsive, no horizontal scroll.

## Host order
1. Cloudflare Pages
2. Vercel
3. GH-Pages

## To-do tree
- Initialization:
  - Create project folders and files.
  - Setup git repo/worktree.
- Development:
  - Implement base HTML/CSS (navy/green theme).
  - Add Hero and Stats section.
  - Add Feature Cards and Comparison table.
  - Add FAQ and Footer.
  - Implement basic responsiveness (390px).
- Verification:
  - Validate HTML/CSS structure.
  - Run lighthouse check locally.
- Deployment:
  - Deploy to Cloudflare Pages.
  - Run PageSpeed Insights.
  - Report findings.

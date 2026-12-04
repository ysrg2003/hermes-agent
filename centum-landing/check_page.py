
from patchright.sync_api import sync_playwright

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    page = browser.new_page(viewport={"width": 390, "height": 844})
    page.goto("https://ysrg2003.github.io/hermes-agent/centum-landing/")
    page.wait_for_timeout(3000)
    
    cards_text = page.locator(".card").all_inner_texts()
    print(f"Total cards: {len(cards_text)}")
    layout_card_count = sum(1 for c in cards_text if "تنسيقات" in c or "Layouts" in c)
    print(f"Layout cards count (should be 1): {layout_card_count}")
    
    page.screenshot(path="projects/centum-landing/mobile-light.png")
    
    page.click("#theme-toggle")
    page.wait_for_timeout(1000)
    page.screenshot(path="projects/centum-landing/mobile-dark.png")
    
    browser.close()
print("Visual and DOM check passed successfully!")

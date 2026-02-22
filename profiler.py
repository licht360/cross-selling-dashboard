"""
Client profile generator — scrapes a client's website and uses Claude Haiku
to generate a structured business profile for cross-selling assessment.
"""

import re
import requests
from bs4 import BeautifulSoup
from database import get_setting


def scrape_website(url):
    """Scrape text content from a website (homepage + about page)."""
    if not url:
        return None, "Geen URL opgegeven."

    # Normalize URL
    url = url.strip()
    if not url.startswith(('http://', 'https://')):
        url = 'https://' + url

    headers = {
        'User-Agent': 'Mozilla/5.0 (compatible; RegoortCrossSelling/1.0)',
        'Accept-Language': 'nl,en;q=0.9',
    }

    pages_text = []

    # Fetch homepage
    try:
        resp = requests.get(url, headers=headers, timeout=15)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, 'html.parser')

        # Remove scripts, styles, nav, footer
        for tag in soup(['script', 'style', 'nav', 'footer', 'header', 'noscript']):
            tag.decompose()

        text = soup.get_text(separator='\n', strip=True)
        # Collapse blank lines
        text = re.sub(r'\n{3,}', '\n\n', text)
        if text.strip():
            pages_text.append(f"=== HOMEPAGE ===\n{text[:5000]}")
    except Exception as e:
        return None, f"Fout bij ophalen van {url}: {str(e)}"

    # Try to find and fetch about page
    about_patterns = [
        '/over-ons', '/about', '/about-us', '/over', '/bedrijf',
        '/company', '/wie-zijn-wij', '/organisatie',
    ]

    base_url = url.rstrip('/')
    about_fetched = False

    # First try common URL patterns
    for pattern in about_patterns:
        try:
            about_url = base_url + pattern
            resp = requests.get(about_url, headers=headers, timeout=10)
            if resp.status_code == 200 and len(resp.text) > 500:
                soup = BeautifulSoup(resp.text, 'html.parser')
                for tag in soup(['script', 'style', 'nav', 'footer', 'header', 'noscript']):
                    tag.decompose()
                text = soup.get_text(separator='\n', strip=True)
                text = re.sub(r'\n{3,}', '\n\n', text)
                if text.strip() and len(text.strip()) > 100:
                    pages_text.append(f"=== OVER ONS / ABOUT ===\n{text[:5000]}")
                    about_fetched = True
                    break
        except Exception:
            continue

    # If no about page found via URL patterns, try links from homepage
    if not about_fetched:
        try:
            resp = requests.get(url, headers=headers, timeout=10)
            soup = BeautifulSoup(resp.text, 'html.parser')
            about_keywords = ['over ons', 'about', 'over', 'bedrijf', 'company', 'wie zijn wij']
            for link in soup.find_all('a', href=True):
                link_text = (link.get_text() or '').strip().lower()
                if any(kw in link_text for kw in about_keywords):
                    href = link['href']
                    if href.startswith('/'):
                        href = base_url + href
                    elif not href.startswith('http'):
                        href = base_url + '/' + href
                    try:
                        resp2 = requests.get(href, headers=headers, timeout=10)
                        if resp2.status_code == 200:
                            soup2 = BeautifulSoup(resp2.text, 'html.parser')
                            for tag in soup2(['script', 'style', 'nav', 'footer', 'header', 'noscript']):
                                tag.decompose()
                            text = soup2.get_text(separator='\n', strip=True)
                            text = re.sub(r'\n{3,}', '\n\n', text)
                            if text.strip() and len(text.strip()) > 100:
                                pages_text.append(f"=== OVER ONS / ABOUT ===\n{text[:5000]}")
                                about_fetched = True
                                break
                    except Exception:
                        continue
        except Exception:
            pass

    combined = '\n\n'.join(pages_text)
    if not combined.strip():
        return None, "Geen bruikbare tekst gevonden op de website."

    return combined, None


def generate_profile(website_text, klantnaam, categories):
    """Generate a client profile using Claude Haiku API.

    Args:
        website_text: Scraped text from the client's website
        klantnaam: Client/company name
        categories: List of Regoort product category names

    Returns:
        (profile_text, error_message) tuple
    """
    api_key = get_setting('anthropic_api_key', '')
    if not api_key:
        return None, "Geen API-sleutel geconfigureerd. Ga naar Instellingen om de Anthropic API-sleutel in te stellen."

    categories_str = ', '.join(categories) if categories else 'Onbekend'

    prompt = f"""Analyseer de volgende website-inhoud van het bedrijf "{klantnaam}" en maak een zakelijk profiel.

WEBSITE-INHOUD:
{website_text}

INSTRUCTIES:
Maak een gestructureerd profiel met de volgende onderdelen:

1. **Bedrijfsnaam**: {klantnaam}
2. **Locatie**: Waar is het bedrijf gevestigd? (alleen vermelden als gevonden)
3. **Sector**: In welke sector(en) is het bedrijf actief?
4. **Kernactiviteiten**: Wat doet het bedrijf precies? (max 3 zinnen)
5. **Relevantie voor Regoort productcategorieën**: Beoordeel per categorie hieronder of dit bedrijf waarschijnlijk behoefte heeft aan deze producten. Regoort Lichttechniek levert kabeldraagsystemen en montagesystemen.

Beschikbare productcategorieën: {categories_str}

Beoordeel per categorie:
- "Waarschijnlijk" — als er duidelijke aanwijzingen zijn dat het bedrijf dit type product nodig heeft
- "Mogelijk" — als het aannemelijk is maar niet zeker
- "Onwaarschijnlijk" — als er geen aanwijzingen zijn

Geef per categorie een korte toelichting van maximaal 1 zin.

6. **Ontbrekende info**: Welke informatie ontbreekt om een betere beoordeling te maken?

REGELS:
- Maximaal 300 woorden
- Geen marketingtaal, alleen feitelijke analyse
- Baseer je uitsluitend op de website-inhoud, geen aannames
- Als informatie ontbreekt, vermeld dat expliciet
- Schrijf in het Nederlands"""

    try:
        import anthropic
        client = anthropic.Anthropic(api_key=api_key)

        response = client.messages.create(
            model="claude-haiku-4-5",
            max_tokens=1024,
            messages=[{"role": "user", "content": prompt}]
        )

        profile_text = response.content[0].text
        return profile_text, None

    except anthropic.AuthenticationError:
        return None, "Ongeldige API-sleutel. Controleer de sleutel in Instellingen."
    except anthropic.RateLimitError:
        return None, "API-limiet bereikt. Probeer het later opnieuw."
    except anthropic.APIStatusError as e:
        return None, f"API-fout ({e.status_code}): {e.message}"
    except anthropic.APIConnectionError:
        return None, "Kan geen verbinding maken met de Anthropic API. Controleer uw internetverbinding."
    except Exception as e:
        return None, f"Onverwachte fout: {str(e)}"

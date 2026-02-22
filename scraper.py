import requests
from bs4 import BeautifulSoup
from datetime import datetime
from database import get_db

SCRAPE_URL = 'https://www.regoort.nl/4402-kabeldraagsytemen'
TIMEOUT = 15


def scrape_categories():
    """Scrape product categories from regoort.nl. Returns (categories, error_message)."""
    try:
        headers = {
            'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) '
                          'AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
        }
        response = requests.get(SCRAPE_URL, headers=headers, timeout=TIMEOUT)
        response.raise_for_status()

        soup = BeautifulSoup(response.text, 'html.parser')
        categories = []
        seen_urls = set()

        # Primary strategy: navigation menu links (li.level1 > a.level1)
        for link in soup.select('li.level1 a.level1'):
            href = link.get('href', '')
            if '/4402-kabeldraagsytemen/' not in href:
                continue
            if href in seen_urls:
                continue
            seen_urls.add(href)

            name = link.get('title', '') or link.get_text(strip=True)
            if not name:
                continue

            categories.append({
                'naam': name,
                'url': href,
                'aantal_producten': None,
            })

        # Fallback: any link pointing to a kabeldraagsytemen subcategory
        if not categories:
            for link in soup.find_all('a', href=True):
                href = link.get('href', '')
                if '/4402-kabeldraagsytemen/' not in href or href == SCRAPE_URL:
                    continue
                if href in seen_urls:
                    continue
                seen_urls.add(href)

                name = link.get('title', '') or link.get_text(strip=True)
                if not name or len(name) > 60:
                    continue

                categories.append({
                    'naam': name,
                    'url': href,
                    'aantal_producten': None,
                })

        if not categories:
            return [], "Geen subcategorieën gevonden op de pagina. Mogelijk is de website-structuur gewijzigd."

        return categories, None

    except requests.Timeout:
        return [], "Timeout bij het ophalen van categorieën van regoort.nl."
    except requests.ConnectionError:
        return [], "Kan geen verbinding maken met regoort.nl."
    except requests.RequestException as e:
        return [], f"Fout bij het ophalen van categorieën: {str(e)}"
    except Exception as e:
        return [], f"Onverwachte fout bij scraping: {str(e)}"


def save_categories(categories):
    """Save scraped categories to the database, replacing existing ones."""
    conn = get_db()
    cursor = conn.cursor()
    now = datetime.now().strftime('%Y-%m-%d %H:%M:%S')

    # Get existing matching data before clearing
    cursor.execute("""
        SELECT s.naam as sector_naam, p.naam as categorie_naam
        FROM sector_categorie_matching scm
        JOIN sectoren s ON scm.sector_id = s.id
        JOIN productcategorieen p ON scm.categorie_id = p.id
    """)
    existing_matches = {}
    for row in cursor.fetchall():
        existing_matches.setdefault(row['sector_naam'], []).append(row['categorie_naam'])

    # Clear old data
    cursor.execute("DELETE FROM sector_categorie_matching")
    cursor.execute("DELETE FROM productcategorieen")

    # Insert new categories
    for cat in categories:
        cursor.execute(
            "INSERT INTO productcategorieen (naam, url, aantal_producten, datum_opgehaald) VALUES (?, ?, ?, ?)",
            (cat['naam'], cat['url'], cat.get('aantal_producten'), now)
        )

    # Restore matching
    for sector_naam, cat_names in existing_matches.items():
        cursor.execute("SELECT id FROM sectoren WHERE naam = ?", (sector_naam,))
        sector_row = cursor.fetchone()
        if not sector_row:
            continue
        for cat_name in cat_names:
            cursor.execute("SELECT id FROM productcategorieen WHERE naam LIKE ?", (f'%{cat_name}%',))
            cat_row = cursor.fetchone()
            if cat_row:
                try:
                    cursor.execute(
                        "INSERT INTO sector_categorie_matching (sector_id, categorie_id) VALUES (?, ?)",
                        (sector_row['id'], cat_row['id'])
                    )
                except Exception:
                    pass

    conn.commit()
    conn.close()


def refresh_categories():
    """Scrape and save categories. Returns (success, message)."""
    categories, error = scrape_categories()
    if error:
        return False, error
    if not categories:
        return False, "Geen categorieën gevonden."

    save_categories(categories)
    return True, f"{len(categories)} categorieën succesvol opgehaald en opgeslagen."


def get_stored_categories():
    """Get categories from database."""
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM productcategorieen ORDER BY naam")
    rows = cursor.fetchall()
    conn.close()
    return rows


def categories_exist():
    """Check if any categories are stored in the database."""
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT COUNT(*) FROM productcategorieen")
    count = cursor.fetchone()[0]
    conn.close()
    return count > 0

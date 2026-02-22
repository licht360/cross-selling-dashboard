import sqlite3
import os
from datetime import datetime

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'crossselling.db')

DEFAULT_SECTORS = ['agrarisch', 'industrieel', 'utiliteit', 'logistiek', 'retail', 'overig']

DEFAULT_MATCHING = {
    'agrarisch': ['Kabelladders', 'Kabelgoten', 'Bevestigingsmaterialen', 'Unistrut Montagesystemen'],
    'industrieel': ['Kabelladders', 'Kabelgoten', 'Draadgoten', 'Kabelbuis', 'Bevestigingsmaterialen',
                    'Unistrut Montagesystemen', 'Unistrut Frames'],
    'utiliteit': ['Kabelgoten', 'Draadgoten', 'Kabelbuis', 'Bevestigingsmaterialen',
                  'vloerkanalen'],
    'logistiek': ['Kabelladders', 'Kabelgoten', 'Bevestigingsmaterialen', 'Unistrut Montagesystemen'],
    'retail': ['Kabelgoten', 'Draadgoten', 'Kabelbuis', 'vloerkanalen',
               'Bevestigingsmaterialen'],
    'overig': ['Kabelladders', 'Kabelgoten', 'Bevestigingsmaterialen'],
}

SECTOR_HOOKS = {
    'agrarisch': 'Eén leverancier voor zowel je stalverlichting als kabelgoten en montagesystemen. '
                 'Scheelt jou een inkoopadres en wij kennen je projecten al.',
    'industrieel': 'Je koopt al verlichting bij ons voor je projecten. De kabeldraagsystemen die daarbij '
                   'horen kunnen wij nu ook leveren. Eén aanspreekpunt, één leverancier, minder coördinatie.',
    'utiliteit': 'Bij utiliteitsbouw komen verlichting en kabelmanagement altijd samen. Wij kunnen nu beide '
                 'leveren, dat vereenvoudigt je inkoop en projectcoördinatie.',
    'logistiek': 'In distributiecentra en magazijnen gaan verlichting en kabelinfrastructuur hand in hand. '
                 'Wij kunnen nu het complete pakket aanbieden.',
    'retail': 'Bij winkel- en retailprojecten komen verlichting en kabelgoten samen. Wij leveren nu beide, '
              'scheelt jou een leverancier.',
    'overig': 'Wij hebben ons assortiment uitgebreid met een compleet programma kabeldraagsystemen. '
              'Gezien onze samenwerking denk ik dat dit voor jullie interessant kan zijn.',
}


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    conn = get_db()
    cursor = conn.cursor()

    cursor.executescript('''
        CREATE TABLE IF NOT EXISTS klanten (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            klantnaam TEXT NOT NULL,
            omzet REAL DEFAULT 0,
            sectoren TEXT DEFAULT '',
            huidige_producten TEXT DEFAULT '',
            crosssell_resultaat TEXT DEFAULT '',
            status TEXT DEFAULT 'niet_benaderd',
            notities TEXT DEFAULT '',
            website_url TEXT DEFAULT '',
            profiel TEXT DEFAULT '',
            profiel_datum DATETIME,
            datum_laatst_benaderd DATE,
            datum_aangemaakt DATETIME DEFAULT CURRENT_TIMESTAMP,
            datum_gewijzigd DATETIME DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS instellingen (
            sleutel TEXT PRIMARY KEY,
            waarde TEXT DEFAULT ''
        );

        CREATE TABLE IF NOT EXISTS contactmomenten (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            klant_id INTEGER NOT NULL,
            datum DATETIME DEFAULT CURRENT_TIMESTAMP,
            type TEXT NOT NULL,
            notitie TEXT DEFAULT '',
            FOREIGN KEY (klant_id) REFERENCES klanten(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS productcategorieen (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            naam TEXT NOT NULL,
            url TEXT DEFAULT '',
            aantal_producten INTEGER,
            datum_opgehaald DATETIME DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS sectoren (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            naam TEXT NOT NULL UNIQUE
        );

        CREATE TABLE IF NOT EXISTS sector_categorie_matching (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sector_id INTEGER NOT NULL,
            categorie_id INTEGER NOT NULL,
            FOREIGN KEY (sector_id) REFERENCES sectoren(id) ON DELETE CASCADE,
            FOREIGN KEY (categorie_id) REFERENCES productcategorieen(id) ON DELETE CASCADE,
            UNIQUE(sector_id, categorie_id)
        );

        CREATE TABLE IF NOT EXISTS scripts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sector_id INTEGER NOT NULL,
            type TEXT NOT NULL,
            tekst TEXT DEFAULT '',
            FOREIGN KEY (sector_id) REFERENCES sectoren(id) ON DELETE CASCADE,
            UNIQUE(sector_id, type)
        );

        CREATE TABLE IF NOT EXISTS klant_categorie_extra (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            klant_id INTEGER NOT NULL,
            categorie_id INTEGER NOT NULL,
            FOREIGN KEY (klant_id) REFERENCES klanten(id) ON DELETE CASCADE,
            FOREIGN KEY (categorie_id) REFERENCES productcategorieen(id) ON DELETE CASCADE,
            UNIQUE(klant_id, categorie_id)
        );
    ''')

    # Migration: handle old schema with single 'sector' column
    try:
        cursor.execute("SELECT sector FROM klanten LIMIT 1")
        # Old column exists — rename it to 'sectoren'
        cursor.execute("ALTER TABLE klanten RENAME COLUMN sector TO sectoren")
    except Exception:
        pass

    # Migration: rename afgenomen_producten -> huidige_producten
    try:
        cursor.execute("SELECT afgenomen_producten FROM klanten LIMIT 1")
        cursor.execute("ALTER TABLE klanten RENAME COLUMN afgenomen_producten TO huidige_producten")
    except Exception:
        pass

    # Migration: add crosssell_resultaat if missing
    try:
        cursor.execute("SELECT crosssell_resultaat FROM klanten LIMIT 1")
    except Exception:
        try:
            cursor.execute("ALTER TABLE klanten ADD COLUMN crosssell_resultaat TEXT DEFAULT ''")
        except Exception:
            pass

    # Migration: add website_url if missing
    try:
        cursor.execute("SELECT website_url FROM klanten LIMIT 1")
    except Exception:
        try:
            cursor.execute("ALTER TABLE klanten ADD COLUMN website_url TEXT DEFAULT ''")
        except Exception:
            pass

    # Migration: add profiel + profiel_datum if missing
    try:
        cursor.execute("SELECT profiel FROM klanten LIMIT 1")
    except Exception:
        try:
            cursor.execute("ALTER TABLE klanten ADD COLUMN profiel TEXT DEFAULT ''")
        except Exception:
            pass
    try:
        cursor.execute("SELECT profiel_datum FROM klanten LIMIT 1")
    except Exception:
        try:
            cursor.execute("ALTER TABLE klanten ADD COLUMN profiel_datum DATETIME")
        except Exception:
            pass

    conn.commit()
    conn.close()


def seed_sectors():
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT COUNT(*) FROM sectoren")
    if cursor.fetchone()[0] == 0:
        for sector in DEFAULT_SECTORS:
            cursor.execute("INSERT INTO sectoren (naam) VALUES (?)", (sector,))
        conn.commit()
    conn.close()


def seed_matching():
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT COUNT(*) FROM sector_categorie_matching")
    if cursor.fetchone()[0] > 0:
        conn.close()
        return

    for sector_name, category_names in DEFAULT_MATCHING.items():
        cursor.execute("SELECT id FROM sectoren WHERE naam = ?", (sector_name,))
        sector_row = cursor.fetchone()
        if not sector_row:
            continue
        sector_id = sector_row['id']

        for cat_name in category_names:
            cursor.execute("SELECT id FROM productcategorieen WHERE naam LIKE ?", (f'%{cat_name}%',))
            cat_row = cursor.fetchone()
            if cat_row:
                try:
                    cursor.execute(
                        "INSERT INTO sector_categorie_matching (sector_id, categorie_id) VALUES (?, ?)",
                        (sector_id, cat_row['id'])
                    )
                except sqlite3.IntegrityError:
                    pass

    conn.commit()
    conn.close()


def _build_phone_script(sector_name, hook):
    return (
        f"Goedendag, u spreekt met [naam] van Regoort Lichttechniek.\n\n"
        f"Ik bel even omdat wij al langer samenwerken en ik u graag wil bijpraten "
        f"over een uitbreiding van ons assortiment.\n\n"
        f"Wij hebben ons assortiment uitgebreid met kabeldraagsystemen en montagesystemen.\n\n"
        f"{hook}\n\n"
        f"Ik stel voor dat ik samen met mijn collega van kabeldraagsystemen een keer langskom "
        f"zodat we kunnen kijken wat voor jullie relevant is. Wanneer schikt het?"
    )


def _build_mail_script(sector_name, hook):
    return (
        f"Onderwerp: Uitbreiding assortiment Regoort — relevant voor {sector_name}projecten\n\n"
        f"Beste {{klantnaam}},\n\n"
        f"Graag breng ik u op de hoogte van een uitbreiding van ons assortiment. "
        f"Naast verlichting leveren wij nu ook kabeldraagsystemen en montagesystemen.\n\n"
        f"{hook}\n\n"
        f"Ik kom graag samen met mijn collega langs om te bespreken wat voor u relevant is.\n\n"
        f"Met vriendelijke groet,\n[naam]\nRegoort Lichttechniek"
    )


def seed_scripts():
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT COUNT(*) FROM scripts")
    if cursor.fetchone()[0] > 0:
        conn.close()
        return

    for sector_name, hook in SECTOR_HOOKS.items():
        cursor.execute("SELECT id FROM sectoren WHERE naam = ?", (sector_name,))
        sector_row = cursor.fetchone()
        if not sector_row:
            continue
        sector_id = sector_row['id']

        phone_script = _build_phone_script(sector_name, hook)
        mail_script = _build_mail_script(sector_name, hook)

        try:
            cursor.execute(
                "INSERT INTO scripts (sector_id, type, tekst) VALUES (?, 'telefoon', ?)",
                (sector_id, phone_script)
            )
        except sqlite3.IntegrityError:
            pass
        try:
            cursor.execute(
                "INSERT INTO scripts (sector_id, type, tekst) VALUES (?, 'mail', ?)",
                (sector_id, mail_script)
            )
        except sqlite3.IntegrityError:
            pass

    conn.commit()
    conn.close()


def parse_sectoren(sectoren_str):
    """Parse comma-separated sector string into a list of sector names."""
    if not sectoren_str:
        return []
    return [s.strip() for s in sectoren_str.split(',') if s.strip()]


def format_sectoren(sector_list):
    """Format a list of sector names into a comma-separated string."""
    return ', '.join(sector_list)


def get_setting(key, default=''):
    conn = get_db()
    row = conn.execute("SELECT waarde FROM instellingen WHERE sleutel = ?", (key,)).fetchone()
    conn.close()
    return row['waarde'] if row else default


def set_setting(key, value):
    conn = get_db()
    conn.execute("""
        INSERT INTO instellingen (sleutel, waarde) VALUES (?, ?)
        ON CONFLICT(sleutel) DO UPDATE SET waarde = excluded.waarde
    """, (key, value))
    conn.commit()
    conn.close()

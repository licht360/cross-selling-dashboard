# Cross-Selling Dashboard — Regoort Lichttechniek

Lokale webapplicatie voor cross-selling tracking van kabeldraagsystemen naar bestaande klanten.

## Installatie

```bash
# 1. Installeer dependencies
pip install -r requirements.txt

# 2. Start de applicatie
python run.py

# 3. Open in de browser
# http://127.0.0.1:5000
```

## Functionaliteiten

- **Dashboard**: Overzicht van alle klanten met status tracking en filters
- **Klantbeheer**: Toevoegen, bewerken en verwijderen van klanten
- **Contactmomenten**: Registreer telefoon, email, bezoek of overig contact
- **Import/Export**: Excel import met preview en duplicaatdetectie, export met filters
- **Productcategorieën**: Automatisch opgehaald van regoort.nl via web scraping
- **Sector matching**: Koppel productcategorieën aan sectoren
- **Scripts**: Telefoon- en mailscripts per sector, bewerkbaar

## Tech Stack

- Python Flask
- SQLite
- Bootstrap 5
- openpyxl (Excel)
- BeautifulSoup4 + requests (web scraping)

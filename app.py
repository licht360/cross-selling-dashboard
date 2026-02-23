import os
import io
from datetime import datetime
from flask import (Flask, render_template, request, redirect, url_for,
                   flash, send_file, jsonify)
from openpyxl import Workbook, load_workbook
from database import (get_db, init_db, seed_sectors, seed_matching, seed_scripts,
                       parse_sectoren, format_sectoren, get_setting, set_setting)
from scraper import refresh_categories, categories_exist
from profiler import scrape_website, generate_profile

app = Flask(__name__)
app.secret_key = os.urandom(24)

STATUS_OPTIONS = [
    ('niet_benaderd', 'Niet benaderd', 'secondary'),
    ('gebeld', 'Gebeld', 'primary'),
    ('afspraak_gepland', 'Afspraak gepland', 'warning'),
    ('afspraak_gehad', 'Afspraak gehad', 'info'),
    ('offerte', 'Offerte', 'purple'),
    ('order', 'Order', 'success'),
    ('afgewezen', 'Afgewezen', 'danger'),
]

CONTACT_TYPES = ['telefoon', 'email', 'bezoek', 'overig']


def get_status_badge(status):
    for val, label, color in STATUS_OPTIONS:
        if val == status:
            return label, color
    return status, 'secondary'


def get_sectors():
    conn = get_db()
    sectors = conn.execute("SELECT * FROM sectoren ORDER BY naam").fetchall()
    conn.close()
    return sectors


app.jinja_env.globals['get_status_badge'] = get_status_badge
app.jinja_env.globals['STATUS_OPTIONS'] = STATUS_OPTIONS
app.jinja_env.globals['CONTACT_TYPES'] = CONTACT_TYPES
app.jinja_env.globals['parse_sectoren'] = parse_sectoren


def initialize_app():
    init_db()
    seed_sectors()

    if not categories_exist():
        success, message = refresh_categories()
        if not success:
            print(f"WAARSCHUWING: {message}")

    seed_matching()
    seed_scripts()


# --- DASHBOARD ---

@app.route('/')
def dashboard():
    conn = get_db()

    filter_status = request.args.get('status', '')
    filter_sector = request.args.get('sector', '')
    sort_by = request.args.get('sort', 'klantnaam')
    sort_dir = request.args.get('dir', 'asc')

    allowed_sort = ['klantnaam', 'cddeb', 'omzet', 'sectoren', 'status', 'datum_laatst_benaderd']
    if sort_by not in allowed_sort:
        sort_by = 'klantnaam'
    if sort_dir not in ('asc', 'desc'):
        sort_dir = 'asc'

    query = "SELECT * FROM klanten WHERE 1=1"
    params = []

    if filter_status:
        query += " AND status = ?"
        params.append(filter_status)
    if filter_sector:
        # Match sector anywhere in the comma-separated list (with or without spaces)
        query += " AND (sectoren = ? OR sectoren LIKE ? OR sectoren LIKE ? OR sectoren LIKE ?)"
        params.append(filter_sector)
        params.append(f'{filter_sector},%')
        params.append(f'%, {filter_sector}%')
        params.append(f'%,{filter_sector}%')

    query += f" ORDER BY {sort_by} {'ASC' if sort_dir == 'asc' else 'DESC'}"

    klanten = conn.execute(query, params).fetchall()

    # Stats
    total = conn.execute("SELECT COUNT(*) FROM klanten").fetchone()[0]
    total_omzet = conn.execute("SELECT COALESCE(SUM(omzet), 0) FROM klanten").fetchone()[0]

    status_counts = {}
    for val, label, color in STATUS_OPTIONS:
        count = conn.execute("SELECT COUNT(*) FROM klanten WHERE status = ?", (val,)).fetchone()[0]
        status_counts[val] = count

    sectors = get_sectors()
    conn.close()

    return render_template('dashboard.html',
                           klanten=klanten,
                           total=total,
                           total_omzet=total_omzet,
                           status_counts=status_counts,
                           sectors=sectors,
                           filter_status=filter_status,
                           filter_sector=filter_sector,
                           sort_by=sort_by,
                           sort_dir=sort_dir)


# --- CLIENT DETAIL ---

@app.route('/klant/<int:klant_id>', methods=['GET', 'POST'])
def klant_detail(klant_id):
    conn = get_db()

    if request.method == 'POST':
        action = request.form.get('action', '')

        if action == 'update_klant':
            selected_sectors = request.form.getlist('sectoren')
            sectoren_str = format_sectoren(selected_sectors)

            conn.execute("""
                UPDATE klanten SET klantnaam=?, cddeb=?, omzet=?, sectoren=?, meest_verkochte_producten=?,
                crosssell_resultaat=?, status=?, notities=?, website_url=?,
                datum_laatst_benaderd=?, datum_gewijzigd=CURRENT_TIMESTAMP
                WHERE id=?
            """, (
                request.form['klantnaam'],
                request.form.get('cddeb', ''),
                float(request.form.get('omzet', 0) or 0),
                sectoren_str,
                request.form.get('meest_verkochte_producten', ''),
                request.form.get('crosssell_resultaat', ''),
                request.form.get('status', 'niet_benaderd'),
                request.form.get('notities', ''),
                request.form.get('website_url', ''),
                request.form.get('datum_laatst_benaderd') or None,
                klant_id
            ))
            conn.commit()
            flash('Klantgegevens bijgewerkt.', 'success')

        elif action == 'add_contact':
            conn.execute("""
                INSERT INTO contactmomenten (klant_id, type, notitie)
                VALUES (?, ?, ?)
            """, (
                klant_id,
                request.form.get('contact_type', 'overig'),
                request.form.get('contact_notitie', '')
            ))
            conn.execute("""
                UPDATE klanten SET datum_laatst_benaderd = CURRENT_DATE, datum_gewijzigd = CURRENT_TIMESTAMP
                WHERE id = ?
            """, (klant_id,))
            conn.commit()
            flash('Contactmoment toegevoegd.', 'success')

        elif action == 'save_extra_categories':
            # Save manually selected extra categories for this client
            conn.execute("DELETE FROM klant_categorie_extra WHERE klant_id = ?", (klant_id,))
            extra_cat_ids = request.form.getlist('extra_categories')
            for cat_id in extra_cat_ids:
                conn.execute(
                    """INSERT INTO klant_categorie_extra (klant_id, categorie_id) VALUES (?, ?)
                       ON CONFLICT(klant_id, categorie_id) DO NOTHING""",
                    (klant_id, int(cat_id))
                )
            conn.commit()
            flash('Extra productcategorieën opgeslagen.', 'success')

        conn.close()
        return redirect(url_for('klant_detail', klant_id=klant_id))

    klant = conn.execute("SELECT * FROM klanten WHERE id = ?", (klant_id,)).fetchone()
    if not klant:
        conn.close()
        flash('Klant niet gevonden.', 'danger')
        return redirect(url_for('dashboard'))

    contactmomenten = conn.execute(
        "SELECT * FROM contactmomenten WHERE klant_id = ? ORDER BY datum DESC",
        (klant_id,)
    ).fetchall()

    # Get suggested categories for ALL of this client's sectors (combined, deduplicated)
    klant_sectoren = parse_sectoren(klant['sectoren'])
    suggested_categories = []
    suggested_cat_ids = set()
    if klant_sectoren:
        placeholders = ','.join('?' * len(klant_sectoren))
        rows = conn.execute(f"""
            SELECT DISTINCT p.* FROM productcategorieen p
            JOIN sector_categorie_matching scm ON p.id = scm.categorie_id
            JOIN sectoren s ON scm.sector_id = s.id
            WHERE s.naam IN ({placeholders})
            ORDER BY p.naam
        """, klant_sectoren).fetchall()
        suggested_categories = rows
        suggested_cat_ids = {row['id'] for row in rows}

    # Get manually added extra categories for this client
    extra_cat_rows = conn.execute(
        "SELECT categorie_id FROM klant_categorie_extra WHERE klant_id = ?",
        (klant_id,)
    ).fetchall()
    extra_cat_ids = {row['categorie_id'] for row in extra_cat_rows}

    # Get extra categories (manually added, not already in suggested)
    extra_categories = []
    if extra_cat_ids:
        placeholders = ','.join('?' * len(extra_cat_ids))
        extra_categories = conn.execute(f"""
            SELECT * FROM productcategorieen WHERE id IN ({placeholders}) ORDER BY naam
        """, list(extra_cat_ids)).fetchall()

    # All categories for the extra-selection form
    all_categories = conn.execute("SELECT * FROM productcategorieen ORDER BY naam").fetchall()

    # Get scripts for all sectors of this client (combined)
    scripts_by_sector = {}
    if klant_sectoren:
        placeholders = ','.join('?' * len(klant_sectoren))
        rows = conn.execute(f"""
            SELECT s.naam as sector_naam, sc.type, sc.tekst FROM scripts sc
            JOIN sectoren s ON sc.sector_id = s.id
            WHERE s.naam IN ({placeholders})
            ORDER BY s.naam
        """, klant_sectoren).fetchall()
        for row in rows:
            sector_name = row['sector_naam']
            if sector_name not in scripts_by_sector:
                scripts_by_sector[sector_name] = {}
            text = row['tekst'].replace('{klantnaam}', klant['klantnaam'])
            scripts_by_sector[sector_name][row['type']] = text

    sectors = get_sectors()
    conn.close()

    return render_template('klant_detail.html',
                           klant=klant,
                           klant_sectoren=klant_sectoren,
                           contactmomenten=contactmomenten,
                           suggested_categories=suggested_categories,
                           extra_categories=extra_categories,
                           extra_cat_ids=extra_cat_ids,
                           suggested_cat_ids=suggested_cat_ids,
                           all_categories=all_categories,
                           scripts_by_sector=scripts_by_sector,
                           sectors=sectors)


# --- NEW CLIENT ---

@app.route('/klant/nieuw', methods=['GET', 'POST'])
def klant_nieuw():
    if request.method == 'POST':
        selected_sectors = request.form.getlist('sectoren')
        sectoren_str = format_sectoren(selected_sectors)

        conn = get_db()
        result = conn.execute("""
            INSERT INTO klanten (klantnaam, cddeb, omzet, sectoren, meest_verkochte_producten, status, notities, website_url)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?) RETURNING id
        """, (
            request.form['klantnaam'],
            request.form.get('cddeb', ''),
            float(request.form.get('omzet', 0) or 0),
            sectoren_str,
            request.form.get('meest_verkochte_producten', ''),
            request.form.get('status', 'niet_benaderd'),
            request.form.get('notities', ''),
            request.form.get('website_url', '')
        ))
        klant_id = result.fetchone()[0]
        conn.commit()
        conn.close()
        flash('Klant succesvol toegevoegd.', 'success')
        return redirect(url_for('klant_detail', klant_id=klant_id))

    sectors = get_sectors()
    return render_template('klant_nieuw.html', sectors=sectors)


# --- DELETE CLIENT ---

@app.route('/klant/<int:klant_id>/verwijderen', methods=['POST'])
def klant_verwijderen(klant_id):
    conn = get_db()
    conn.execute("DELETE FROM klanten WHERE id = ?", (klant_id,))
    conn.commit()
    conn.close()
    flash('Klant verwijderd.', 'success')
    return redirect(url_for('dashboard'))


# --- IMPORT ---

@app.route('/import/jaar/opslaan', methods=['POST'])
def import_jaar_opslaan():
    jaar = request.form.get('importjaar', '').strip()
    if jaar.isdigit() and len(jaar) == 4:
        set_setting('importjaar', jaar)
    return redirect(url_for('import_page'))


@app.route('/import', methods=['GET', 'POST'])
def import_page():
    importjaar = get_setting('importjaar', str(datetime.now().year - 1))

    if request.method == 'POST':
        action = request.form.get('action', '')

        if action == 'preview':
            file = request.files.get('file')
            if not file or not file.filename.endswith('.xlsx'):
                flash('Upload een geldig .xlsx bestand.', 'danger')
                return redirect(url_for('import_page'))

            try:
                wb = load_workbook(file, data_only=True)
                ws = wb.active

                headers = [cell.value for cell in ws[1] if cell.value]
                headers_lower = [str(h).lower().strip() if h else '' for h in headers]

                col_map = {}
                for i, h in enumerate(headers_lower):
                    col_map[h] = i

                # Verplichte kolommen controleren
                for req in ['klantnaam', 'cddeb']:
                    if req not in col_map:
                        flash(f'Verplichte kolom ontbreekt: "{req}"', 'danger')
                        return redirect(url_for('import_page'))

                # Zoek omzet-kolom (omzet of omzet_YYYY)
                def find_col(base, col_map):
                    if base in col_map:
                        return col_map[base]
                    for key in col_map:
                        if key.startswith(base + '_'):
                            return col_map[key]
                    return None

                omzet_idx = find_col('omzet', col_map)
                producten_idx = find_col('meest_verkochte_producten', col_map)
                # Achterwaartse compatibiliteit
                if producten_idx is None:
                    producten_idx = find_col('huidige_producten', col_map) or find_col('afgenomen_producten', col_map)

                preview_data = []
                conn = get_db()
                existing_names = set()
                for row in conn.execute("SELECT klantnaam FROM klanten"):
                    existing_names.add(row['klantnaam'].lower().strip())

                for row in ws.iter_rows(min_row=2, values_only=True):
                    if not row or not row[col_map['klantnaam']]:
                        continue
                    naam = str(row[col_map['klantnaam']]).strip()
                    if not naam:
                        continue

                    cddeb = str(row[col_map['cddeb']]) if row[col_map['cddeb']] else ''
                    omzet = float(row[omzet_idx]) if omzet_idx is not None and row[omzet_idx] else 0
                    producten = str(row[producten_idx]) if producten_idx is not None and row[producten_idx] else ''

                    sector_val = ''
                    if 'sectoren' in col_map:
                        sector_val = row[col_map['sectoren']]
                    elif 'sector' in col_map:
                        sector_val = row[col_map['sector']]

                    website = ''
                    for wkey in ['website_url', 'website', 'url']:
                        if wkey in col_map and row[col_map[wkey]]:
                            website = str(row[col_map[wkey]])
                            break

                    is_duplicate = naam.lower().strip() in existing_names
                    preview_data.append({
                        'klantnaam': naam,
                        'cddeb': cddeb,
                        'omzet': omzet,
                        'sectoren': str(sector_val) if sector_val else '',
                        'meest_verkochte_producten': producten,
                        'website_url': website,
                        'is_duplicate': is_duplicate,
                    })

                conn.close()
                wb.close()

                sectors = get_sectors()
                return render_template('import.html', preview=preview_data,
                                       sectors=sectors, importjaar=importjaar)

            except Exception as e:
                flash(f'Fout bij het lezen van het bestand: {str(e)}', 'danger')
                return redirect(url_for('import_page'))

        elif action == 'confirm_import':
            conn = get_db()
            added = 0
            skipped = 0
            overwritten = 0

            names = request.form.getlist('klantnaam')
            cddebs = request.form.getlist('cddeb')
            omzetten = request.form.getlist('omzet')
            sectoren_list = request.form.getlist('sectoren')
            producten = request.form.getlist('meest_verkochte_producten')
            websites = request.form.getlist('website_url')
            duplicates = request.form.getlist('is_duplicate')
            actions_list = request.form.getlist('duplicate_action')

            for i in range(len(names)):
                naam = names[i].strip()
                cddeb = cddebs[i] if i < len(cddebs) else ''
                omzet = float(omzetten[i]) if omzetten[i] else 0
                sectoren_val = sectoren_list[i] if i < len(sectoren_list) else ''
                prods = producten[i] if i < len(producten) else ''
                website = websites[i] if i < len(websites) else ''
                is_dup = duplicates[i] == 'True' if i < len(duplicates) else False
                dup_action = actions_list[i] if i < len(actions_list) else 'skip'

                if is_dup:
                    if dup_action == 'overwrite':
                        conn.execute("""
                            UPDATE klanten SET cddeb=?, omzet=?, sectoren=?, meest_verkochte_producten=?,
                            website_url=?, datum_gewijzigd=CURRENT_TIMESTAMP
                            WHERE LOWER(TRIM(klantnaam)) = ?
                        """, (cddeb, omzet, sectoren_val, prods, website, naam.lower().strip()))
                        overwritten += 1
                    else:
                        skipped += 1
                else:
                    conn.execute("""
                        INSERT INTO klanten (klantnaam, cddeb, omzet, sectoren, meest_verkochte_producten, website_url)
                        VALUES (?, ?, ?, ?, ?, ?)
                    """, (naam, cddeb, omzet, sectoren_val, prods, website))
                    added += 1

            conn.commit()
            conn.close()

            msg = f'Import voltooid: {added} toegevoegd'
            if overwritten:
                msg += f', {overwritten} overschreven'
            if skipped:
                msg += f', {skipped} overgeslagen'
            flash(msg + '.', 'success')
            return redirect(url_for('dashboard'))

    sectors = get_sectors()
    return render_template('import.html', preview=None, sectors=sectors, importjaar=importjaar)


# --- EXPORT ---

@app.route('/export', methods=['GET', 'POST'])
def export_page():
    if request.method == 'POST':
        conn = get_db()
        statuses = request.form.getlist('statuses')

        query = """
            SELECT k.klantnaam, k.cddeb, k.omzet, k.sectoren, k.status, k.meest_verkochte_producten,
                   k.crosssell_resultaat, k.website_url, k.datum_laatst_benaderd, k.notities
            FROM klanten k
        """
        params = []
        if statuses:
            placeholders = ','.join('?' * len(statuses))
            query += f" WHERE k.status IN ({placeholders})"
            params = statuses

        query += " ORDER BY k.klantnaam"
        klanten = conn.execute(query, params).fetchall()

        exportjaar = get_setting('importjaar', str(datetime.now().year - 1))

        wb = Workbook()
        ws = wb.active
        ws.title = "Klanten Export"

        headers = ['klantnaam', 'cddeb', f'omzet_{exportjaar}', 'sectoren', 'status',
                   'website_url', 'gesuggereerde_producten', 'extra_producten',
                   f'meest_verkochte_producten_{exportjaar}',
                   'crosssell_resultaat', 'datum_laatst_benaderd', 'notities']
        ws.append(headers)

        for col in range(1, len(headers) + 1):
            ws.cell(row=1, column=col).font = ws.cell(row=1, column=col).font.copy(bold=True)

        for klant in klanten:
            # Get suggested categories from all sectors
            suggested = []
            klant_secs = parse_sectoren(klant['sectoren'])
            if klant_secs:
                placeholders = ','.join('?' * len(klant_secs))
                cats = conn.execute(f"""
                    SELECT DISTINCT p.naam FROM productcategorieen p
                    JOIN sector_categorie_matching scm ON p.id = scm.categorie_id
                    JOIN sectoren s ON scm.sector_id = s.id
                    WHERE s.naam IN ({placeholders})
                    ORDER BY p.naam
                """, klant_secs).fetchall()
                suggested = [c['naam'] for c in cats]

            # Get extra categories
            klant_row = conn.execute("SELECT id FROM klanten WHERE klantnaam = ?",
                                     (klant['klantnaam'],)).fetchone()
            extra = []
            if klant_row:
                extra_cats = conn.execute("""
                    SELECT p.naam FROM productcategorieen p
                    JOIN klant_categorie_extra kce ON p.id = kce.categorie_id
                    WHERE kce.klant_id = ?
                    ORDER BY p.naam
                """, (klant_row['id'],)).fetchall()
                extra = [c['naam'] for c in extra_cats]

            status_label = klant['status']
            for val, label, _ in STATUS_OPTIONS:
                if val == klant['status']:
                    status_label = label
                    break

            ws.append([
                klant['klantnaam'],
                klant['cddeb'] or '',
                klant['omzet'],
                klant['sectoren'],
                status_label,
                klant['website_url'] or '',
                ', '.join(suggested),
                ', '.join(extra),
                klant['meest_verkochte_producten'],
                klant['crosssell_resultaat'],
                klant['datum_laatst_benaderd'] or '',
                klant['notities'],
            ])

        # Auto-width columns
        for col in ws.columns:
            max_len = 0
            col_letter = col[0].column_letter
            for cell in col:
                if cell.value:
                    max_len = max(max_len, len(str(cell.value)))
            ws.column_dimensions[col_letter].width = min(max_len + 2, 50)

        conn.close()

        output = io.BytesIO()
        wb.save(output)
        output.seek(0)

        filename = f"cross_selling_export_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"
        return send_file(output, as_attachment=True, download_name=filename,
                         mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')

    exportjaar = get_setting('importjaar', str(datetime.now().year - 1))
    return render_template('export.html', exportjaar=exportjaar)


# --- SETTINGS ---

@app.route('/instellingen', methods=['GET'])
def instellingen():
    conn = get_db()

    categories = conn.execute("SELECT * FROM productcategorieen ORDER BY naam").fetchall()
    sectors = conn.execute("SELECT * FROM sectoren ORDER BY naam").fetchall()

    # Get matching data
    matching = {}
    for sector in sectors:
        matched_ids = conn.execute(
            "SELECT categorie_id FROM sector_categorie_matching WHERE sector_id = ?",
            (sector['id'],)
        ).fetchall()
        matching[sector['id']] = [row['categorie_id'] for row in matched_ids]

    # Get scripts
    scripts = {}
    for sector in sectors:
        sector_scripts = conn.execute(
            "SELECT type, tekst FROM scripts WHERE sector_id = ?",
            (sector['id'],)
        ).fetchall()
        scripts[sector['id']] = {row['type']: row['tekst'] for row in sector_scripts}

    conn.close()

    api_key = get_setting('anthropic_api_key', '')

    return render_template('instellingen.html',
                           categories=categories,
                           sectors=sectors,
                           matching=matching,
                           scripts=scripts,
                           api_key=api_key)


@app.route('/instellingen/refresh-categories', methods=['POST'])
def refresh_cats():
    success, message = refresh_categories()
    if success:
        flash(message, 'success')
    else:
        flash(message, 'warning')
    return redirect(url_for('instellingen'))


@app.route('/instellingen/sector/add', methods=['POST'])
def add_sector():
    naam = request.form.get('naam', '').strip()
    if not naam:
        flash('Sectornaam is verplicht.', 'danger')
        return redirect(url_for('instellingen'))

    conn = get_db()
    try:
        result = conn.execute("INSERT INTO sectoren (naam) VALUES (?) RETURNING id", (naam,))
        sector_id = result.fetchone()[0]
        # Create empty scripts
        conn.execute("INSERT INTO scripts (sector_id, type, tekst) VALUES (?, 'telefoon', '')", (sector_id,))
        conn.execute("INSERT INTO scripts (sector_id, type, tekst) VALUES (?, 'mail', '')", (sector_id,))
        conn.commit()
        flash(f'Sector "{naam}" toegevoegd.', 'success')
    except Exception:
        flash(f'Sector "{naam}" bestaat al.', 'danger')
    conn.close()
    return redirect(url_for('instellingen'))


@app.route('/instellingen/sector/<int:sector_id>/rename', methods=['POST'])
def rename_sector(sector_id):
    new_name = request.form.get('naam', '').strip()
    if not new_name:
        flash('Sectornaam is verplicht.', 'danger')
        return redirect(url_for('instellingen'))

    conn = get_db()
    old = conn.execute("SELECT naam FROM sectoren WHERE id = ?", (sector_id,)).fetchone()
    if old:
        old_name = old['naam']
        # Update all klanten that reference the old sector name in their comma-separated list
        klanten = conn.execute("SELECT id, sectoren FROM klanten WHERE sectoren LIKE ?",
                                (f'%{old_name}%',)).fetchall()
        for klant in klanten:
            secs = parse_sectoren(klant['sectoren'])
            secs = [new_name if s == old_name else s for s in secs]
            conn.execute("UPDATE klanten SET sectoren = ? WHERE id = ?",
                         (format_sectoren(secs), klant['id']))
    try:
        conn.execute("UPDATE sectoren SET naam = ? WHERE id = ?", (new_name, sector_id))
        conn.commit()
        flash(f'Sector hernoemd naar "{new_name}".', 'success')
    except Exception:
        flash(f'Sector "{new_name}" bestaat al.', 'danger')
    conn.close()
    return redirect(url_for('instellingen'))


@app.route('/instellingen/sector/<int:sector_id>/delete', methods=['POST'])
def delete_sector(sector_id):
    conn = get_db()
    sector = conn.execute("SELECT naam FROM sectoren WHERE id = ?", (sector_id,)).fetchone()
    if not sector:
        flash('Sector niet gevonden.', 'danger')
        conn.close()
        return redirect(url_for('instellingen'))

    sector_name = sector['naam']
    # Check if any client has this sector in their list
    client_count = conn.execute(
        "SELECT COUNT(*) FROM klanten WHERE sectoren = ? OR sectoren LIKE ? OR sectoren LIKE ? OR sectoren LIKE ?",
        (sector_name, f'{sector_name},%', f'%, {sector_name}%', f'%,{sector_name}%')
    ).fetchone()[0]

    if client_count > 0:
        flash(f'Kan sector "{sector_name}" niet verwijderen: {client_count} klant(en) gekoppeld.', 'danger')
    else:
        conn.execute("DELETE FROM sectoren WHERE id = ?", (sector_id,))
        conn.commit()
        flash(f'Sector "{sector_name}" verwijderd.', 'success')

    conn.close()
    return redirect(url_for('instellingen'))


@app.route('/instellingen/matching/save', methods=['POST'])
def save_matching():
    conn = get_db()
    conn.execute("DELETE FROM sector_categorie_matching")

    sectors = conn.execute("SELECT * FROM sectoren").fetchall()
    for sector in sectors:
        key = f"sector_{sector['id']}"
        cat_ids = request.form.getlist(key)
        for cat_id in cat_ids:
            conn.execute(
                "INSERT INTO sector_categorie_matching (sector_id, categorie_id) VALUES (?, ?)",
                (sector['id'], int(cat_id))
            )

    conn.commit()
    conn.close()
    flash('Sector-categorie matching opgeslagen.', 'success')
    return redirect(url_for('instellingen'))


@app.route('/instellingen/scripts/save', methods=['POST'])
def save_scripts():
    conn = get_db()
    sectors = conn.execute("SELECT * FROM sectoren").fetchall()

    for sector in sectors:
        phone_key = f"script_telefoon_{sector['id']}"
        mail_key = f"script_mail_{sector['id']}"

        phone_text = request.form.get(phone_key, '')
        mail_text = request.form.get(mail_key, '')

        conn.execute("""
            INSERT INTO scripts (sector_id, type, tekst) VALUES (?, 'telefoon', ?)
            ON CONFLICT(sector_id, type) DO UPDATE SET tekst = excluded.tekst
        """, (sector['id'], phone_text))

        conn.execute("""
            INSERT INTO scripts (sector_id, type, tekst) VALUES (?, 'mail', ?)
            ON CONFLICT(sector_id, type) DO UPDATE SET tekst = excluded.tekst
        """, (sector['id'], mail_text))

    conn.commit()
    conn.close()
    flash('Scripts opgeslagen.', 'success')
    return redirect(url_for('instellingen'))


# --- SAVE API KEY ---

@app.route('/instellingen/api-key/save', methods=['POST'])
def save_api_key():
    api_key = request.form.get('api_key', '').strip()
    set_setting('anthropic_api_key', api_key)
    if api_key:
        flash('API-sleutel opgeslagen.', 'success')
    else:
        flash('API-sleutel verwijderd.', 'info')
    return redirect(url_for('instellingen'))


# --- GENERATE PROFILE ---

@app.route('/klant/<int:klant_id>/profiel', methods=['POST'])
def generate_klant_profiel(klant_id):
    conn = get_db()
    klant = conn.execute("SELECT * FROM klanten WHERE id = ?", (klant_id,)).fetchone()
    if not klant:
        conn.close()
        flash('Klant niet gevonden.', 'danger')
        return redirect(url_for('dashboard'))

    website_url = klant['website_url']
    if not website_url:
        conn.close()
        flash('Geen website URL ingevuld voor deze klant.', 'warning')
        return redirect(url_for('klant_detail', klant_id=klant_id))

    # Scrape website
    website_text, error = scrape_website(website_url)
    if error:
        conn.close()
        flash(f'Website scraping mislukt: {error}', 'danger')
        return redirect(url_for('klant_detail', klant_id=klant_id))

    # Get all product categories for the prompt
    categories = conn.execute("SELECT naam FROM productcategorieen ORDER BY naam").fetchall()
    cat_names = [c['naam'] for c in categories]

    # Generate profile via Claude API
    profile_text, error = generate_profile(website_text, klant['klantnaam'], cat_names)
    if error:
        conn.close()
        flash(f'Profiel genereren mislukt: {error}', 'danger')
        return redirect(url_for('klant_detail', klant_id=klant_id))

    # Save profile
    conn.execute("""
        UPDATE klanten SET profiel=?, profiel_datum=CURRENT_TIMESTAMP,
        datum_gewijzigd=CURRENT_TIMESTAMP WHERE id=?
    """, (profile_text, klant_id))
    conn.commit()
    conn.close()

    flash('Klantprofiel succesvol gegenereerd.', 'success')
    return redirect(url_for('klant_detail', klant_id=klant_id))


# --- SAVE PROFILE (manual edit) ---

@app.route('/klant/<int:klant_id>/profiel/opslaan', methods=['POST'])
def save_klant_profiel(klant_id):
    conn = get_db()
    profiel_text = request.form.get('profiel', '')
    conn.execute("""
        UPDATE klanten SET profiel=?, datum_gewijzigd=CURRENT_TIMESTAMP WHERE id=?
    """, (profiel_text, klant_id))
    conn.commit()
    conn.close()
    flash('Profiel opgeslagen.', 'success')
    return redirect(url_for('klant_detail', klant_id=klant_id))


if __name__ == '__main__':
    initialize_app()
    app.run(debug=True, port=5001)

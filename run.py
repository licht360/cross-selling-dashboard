#!/usr/bin/env python3
"""Cross-Selling Dashboard — Regoort Lichttechniek"""

from app import app, initialize_app

if __name__ == '__main__':
    initialize_app()
    print("\n" + "=" * 50)
    print("  Cross-Selling Dashboard gestart!")
    print("  Open in browser: http://127.0.0.1:5001")
    print("=" * 50 + "\n")
    app.run(debug=True, port=5001)

"""
Vercel serverless entry point — imports the Flask app and initialises the database.
This file is invoked by Vercel's @vercel/python runtime.
"""

import os
import sys

# Add the project root to the Python path so that app.py, database.py, etc.
# can be imported even though this file lives in the api/ subdirectory.
project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, project_root)

from app import app, initialize_app

# Run once per cold start — creates tables and seeds data if needed.
initialize_app()

# Vercel's Python runtime looks for an `app` variable (WSGI callable).
app = app

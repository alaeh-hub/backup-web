"""Shared API error responses."""
from flask import jsonify

def bad(msg, code=400):
    return jsonify(error=str(msg)), code

"""
Run this ONCE to remove the old/sample products (TMT Bar, old generic Pipe/Sheet/Coil
entries, etc.) and replace them with ONLY the new Steel Pipes / Fire Fighting Fittings /
Hollow Sections / Structural Steel catalog shown in app.py's CATALOG list.

Usage:
    python reset_catalog.py
"""
from app import db, CATALOG, slug

keep_names = {row[0] for row in CATALOG}
keep_cats = {row[1] for row in CATALOG}

deleted_products = db.products.delete_many({"name": {"$nin": list(keep_names)}})
deleted_categories = db.categories.delete_many({"name": {"$nin": list(keep_cats)}})

# re-run seed() logic to make sure every catalog item + category exists, each with its own image
for n, cat, img, g, s, t, w, u in CATALOG:
    if not db.categories.find_one({"slug": slug(cat)}):
        db.categories.insert_one(dict(name=cat, slug=slug(cat)))
    if not db.products.find_one({"name": n}):
        db.products.insert_one(dict(name=n, category=cat, cat=slug(cat), image="/static/products/photos/%s.jpg" % img, grade=g, size=s, thickness=t, weight=w, stock=100.0, unit=u))
    else:
        db.products.update_one({"name": n}, {"$set": {"image": "/static/products/photos/%s.jpg" % img}})

print(f"Removed {deleted_products.deleted_count} old product(s) and {deleted_categories.deleted_count} old categor(y/ies).")
print(f"Catalog now has {db.products.count_documents({})} product(s) across {db.categories.count_documents({})} categories.")

import sys
from app import db, generate_password_hash
if len(sys.argv) < 2 or len(sys.argv[1]) < 8: sys.exit("Usage: python setpassword.py NEWPASSWORD  (8+ characters)")
db.users.update_one({"role": "admin"}, {"$set": {"pw": generate_password_hash(sys.argv[1])}}); print("Admin password updated.")

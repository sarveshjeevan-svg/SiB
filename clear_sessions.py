from app import app, db, User

with app.app_context():
    for user in User.query.all():
        user.session_token = None
    db.session.commit()
    print("✅ All sessions cleared successfully.")

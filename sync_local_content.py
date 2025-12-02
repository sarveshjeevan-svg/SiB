from google.cloud import storage
import os

BUCKET_NAME = "learning-portal-sync"
STATIC_DATA_DIR = os.path.join(os.path.dirname(__file__), "static", "data")

def upload_local_content():
    client = storage.Client()
    bucket = client.bucket(BUCKET_NAME)

    for f in os.listdir(STATIC_DATA_DIR):
        path = os.path.join(STATIC_DATA_DIR, f)
        if not os.path.isfile(path):
            continue
        blob = bucket.blob(f"data/{f}")
        blob.upload_from_filename(path)
        print(f"☁️ Uploaded {f} to {BUCKET_NAME}/data/")

if __name__ == "__main__":
    upload_local_content()
    print("✅ Local content synced to cloud.")

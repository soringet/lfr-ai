import shutil
import os
import time

path = r"e:\lfr-ai\data\qdrant"

if __name__ == "__main__":
    print(f"Cleaning {path}...")
    if os.path.exists(path):
        try:
            shutil.rmtree(path)
            print("Success.")
        except Exception as e:
            print(f"Error: {e}")
            # Retry once after small delay if locked
            time.sleep(2)
            try:
                shutil.rmtree(path)
                print("Success on retry.")
            except Exception as e2:
                print(f"Error on retry: {e2}")
    else:
        print("Path does not exist, nothing to clean.")

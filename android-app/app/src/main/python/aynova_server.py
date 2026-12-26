import os
import threading

_server_thread = None

def start_server(data_dir):
    global _server_thread
    os.makedirs(data_dir, exist_ok=True)
    os.environ["AYNOVA_DATA_DIR"] = data_dir
    os.environ["AYNOVA_SECRET_KEY_FILE"] = os.path.join(data_dir, ".aynova_secret_key")

    import app as aynova_app
    aynova_app.app.config["TEMPLATES_AUTO_RELOAD"] = False

    if _server_thread is None or not _server_thread.is_alive():
        _server_thread = threading.Thread(
            target=lambda: aynova_app.app.run(
                host="127.0.0.1", port=5000, debug=False,
                use_reloader=False, threaded=True
            ),
            daemon=True
        )
        _server_thread.start()
    return True

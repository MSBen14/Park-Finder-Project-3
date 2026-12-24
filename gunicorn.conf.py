# Read automatically by gunicorn. Loads park data as soon as the site wakes up,
# so the first visitor isn't the one waiting for the National Park Service.
def post_worker_init(worker):
    import threading
    import app
    threading.Thread(target=app.warm_up, daemon=True).start()

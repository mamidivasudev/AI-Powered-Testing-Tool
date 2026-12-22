from urllib.parse import urlsplit

from config.settings import AppSettings
from demo_application.server import HMSDemoServer
from services.user_manual import Manual


def test_demo_manual(tmp_path):
    server = HMSDemoServer()
    base = server.start()
    try:
        settings = AppSettings()
        settings.execution.allowed_hosts = [urlsplit(base).netloc]
        settings.execution.headless = True
        scan = Manual(base + '/login')
        pages = scan.scan(settings,'demo','demo123')
        assert {'Sign in','Home','Register Patient','Patient List','Appointments'} == {p.title.split(' (')[0] for p in pages}  # a title may end with what the screen calls itself
        assert len({p.image for p in pages}) == len(pages)
        assert all(p.image.startswith(b'\x89PNG') and 'demo123' not in p.text for p in pages)
        from reporting.manual_export import export
        dest = export(tmp_path,'Demo user manual',pages)
        assert (dest/'User_Manual.pdf').exists()
        assert (dest/'User_Manual.docx').exists()
    finally:
        server.stop()

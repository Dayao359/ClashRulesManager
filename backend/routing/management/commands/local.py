import http.client
import webbrowser
from threading import Timer

from django.conf import settings
from django.contrib.staticfiles.handlers import StaticFilesHandler
from django.core.management import BaseCommand, CommandError, call_command
from django.core.wsgi import get_wsgi_application
from waitress import create_server


class Command(BaseCommand):
    help = "启动仅供本机访问的管理后台，首次启动时可创建管理员。"

    def add_arguments(self, parser):
        parser.add_argument("--port", type=int, default=8765)
        parser.add_argument("--open", action="store_true", help="打开默认浏览器")

    def handle(self, *args, **options):
        port = options["port"]
        if not 1024 <= port <= 65535 or settings.SECURE_SSL_REDIRECT:
            raise CommandError("本地模式仅支持回环地址及 1024 至 65535 的可用端口。")
        call_command("migrate", interactive=False, verbosity=0)
        settings.LOCAL_SETUP = True
        settings.PUBLIC_URL = f"http://127.0.0.1:{port}"
        app = StaticFilesHandler(get_wsgi_application())
        try:
            server = create_server(app, host="127.0.0.1", port=port, threads=8)
        except OSError as exc:
            if options["open"] and self.already_running(port):
                webbrowser.open(settings.PUBLIC_URL)
                return
            raise CommandError(f"无法监听本机端口 {port}，请检查是否已启动。") from exc
        self.stdout.write(f"本机管理地址 {settings.PUBLIC_URL}/  按 Ctrl+C 停止")
        self.stdout.flush()
        if options["open"]:
            Timer(0.5, webbrowser.open, args=(settings.PUBLIC_URL,)).start()
        try:
            server.run()
        finally:
            server.close()

    @staticmethod
    def already_running(port):
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
        try:
            conn.request("GET", "/")
            response = conn.getresponse()
            return response.status == 302 and response.getheader("X-CRM-Local") == "1"
        except (OSError, http.client.HTTPException):
            return False
        finally:
            conn.close()

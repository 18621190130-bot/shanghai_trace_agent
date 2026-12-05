"""Single-process Uvicorn runner with exclusive sockets and a testable lifecycle."""
import os
import socket
import threading
import uvicorn


class ASGIServer:
    def __init__(self,address,app):
        self.finished=threading.Event()
        self.running=False
        self.socket=socket.socket(socket.AF_INET,socket.SOCK_STREAM)
        try:
            if os.name=='nt':self.socket.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
            self.socket.bind(address)
            self.socket.listen(128)
        except BaseException:
            self.socket.close()
            raise
        self.server_port=self.socket.getsockname()[1]
        config=uvicorn.Config(app,host=address[0],port=self.server_port,workers=1,
            proxy_headers=False,ws='none',access_log=False,log_level='warning',timeout_graceful_shutdown=30)
        self.server=uvicorn.Server(config)

    def serve_forever(self):
        self.running=True
        try:self.server.run(sockets=[self.socket])
        finally:self.finished.set()

    def shutdown(self):
        self.server.should_exit=True
        if self.running and not self.finished.wait(35):
            raise RuntimeError("ASGI server did not shut down cleanly")

    def server_close(self):
        self.socket.close()

    def __enter__(self):return self

    def __exit__(self,*args):self.server_close()

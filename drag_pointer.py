"""Nonblocking latest-position channel for the Android drag arrow overlay."""
import socket
import struct
import subprocess
import threading

class DragPointer:
    def __init__(self, adb, serial):
        self.adb,self.serial=adb,serial
        self.stop=threading.Event();self.lock=threading.Lock()
        self.position=(0,0,0);self.sock=None
    def update(self, visible, x=0, y=0):
        with self.lock:self.position=(int(visible),round(x),round(y))
    def command(self,*args):
        r=subprocess.run([self.adb,'-s',self.serial,*args],capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=4,creationflags=0x08000000)
        if r.returncode:raise OSError(r.stderr)
        return r.stdout.strip()
    def run(self):
        port=None;user=None;started=False
        try:
            user=self.command('shell','am','get-current-user')
            if not user.isdigit():raise ValueError('Invalid user')
            result=self.command('shell','am','start-foreground-service','--user',user,'-n','com.phonebridge/.DragPointerService')
            if 'Error' in result:raise OSError(result)
            started=True
            port=self.command('forward','tcp:0','tcp:27186')
            for _ in range(10):
                if self.stop.wait(.1):return
                try:self.sock=socket.create_connection(('127.0.0.1',int(port)),.3);break
                except OSError:pass
            if not self.sock:raise OSError('拖动指针通道未连接')
            self.sock.settimeout(.5);self.sock.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
            previous=None;tick=0
            while not self.stop.is_set():
                with self.lock:position=self.position
                if position!=previous or (position[0] and tick%30==0):
                    self.sock.sendall(struct.pack('>Bii',*position));previous=position
                tick+=1;self.stop.wait(1/60)
        finally:
            if self.sock:self.sock.close()
            if port:
                try:self.command('forward','--remove','tcp:'+port)
                except (OSError,subprocess.TimeoutExpired):pass
            if started:
                try:self.command('shell','am','stopservice','--user',user,'-n','com.phonebridge/.DragPointerService')
                except (OSError,subprocess.TimeoutExpired):pass
    def close(self):self.stop.set()

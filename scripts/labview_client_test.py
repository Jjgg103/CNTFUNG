"""Cliente TCP de prueba: hace exactamente lo que haría un VI de LabVIEW.

Inicie antes el servidor:  python -m cntfung server   (o casilla en la GUI)
Uso:  python scripts/labview_client_test.py [host] [puerto]
"""
import socket
import sys


class LabVIEWStyleClient:
    def __init__(self, host="127.0.0.1", port=5025, timeout=60):
        self.sock = socket.create_connection((host, port), timeout=timeout)
        self.rfile = self.sock.makefile("r", encoding="ascii", newline="\n")

    def query(self, cmd: str) -> str:
        self.sock.sendall((cmd + "\n").encode("ascii"))
        return self.rfile.readline().strip()

    def sweep(self, f1, f2, n, scale="LOG") -> list[str]:
        self.sock.sendall(f"SWEEP {f1} {f2} {n} {scale}\n".encode())
        lines = []
        while (line := self.rfile.readline().strip()) != "END":
            if line.startswith("ERR"):
                raise RuntimeError(line)
            lines.append(line)
        return lines

    def close(self):
        self.sock.sendall(b"QUIT\n")
        self.sock.close()


if __name__ == "__main__":
    host = sys.argv[1] if len(sys.argv) > 1 else "127.0.0.1"
    port = int(sys.argv[2]) if len(sys.argv) > 2 else 5025
    c = LabVIEWStyleClient(host, port)
    for cmd in ["IDN?", "FREQ?", "LEVEL?", "MODE?", "HEADER?", "FREQ 10000",
                "READ current", "MEAS? 1000", "BADCMD"]:
        print(f"> {cmd:14s} < {c.query(cmd)}")
    for line in c.sweep(100, 100000, 4):
        print("  sweep:", line)
    c.close()

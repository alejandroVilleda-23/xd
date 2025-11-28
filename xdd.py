import paramiko
import json
import sys
import time

# Replace with your details
TAILSCALE_IP = "192.168.4.1"   # Tailscale IP of target
USERNAME = "pera"   # e.g. pi, ubuntu, etc.
PASSWORD = "2314"   # or use a key

# Initialize SSH client
client = paramiko.SSHClient()
client.set_missing_host_key_policy(paramiko.AutoAddPolicy())

#poniendo array con las esquinas en un json
json_payload = json.dumps([(18.887168, -99.028059), (18.887168, -99.027980), (18.887078, -99.028059), (18.887078, -99.027980)])

try:
    # Ejecutar el script remoto y enviarle JSON por stdin
    # 'python3 -u' para modo sin buffer y que la salida venga inmediatamente
    cmd = f"bash -lc 'source /home/pera/Desktop/proyecto_drone-main/venv2/bin/activate && python3 -u /home/pera/Desktop/proyecto_drone-main/test_receiving_path_2.py'"
    client.connect(TAILSCALE_IP, username=USERNAME, password=PASSWORD)
    stdin, stdout, stderr = client.exec_command(cmd, get_pty=False)

    # enviar JSON y cerrar stdin para indicar EOF
    stdin.write(json_payload)
    stdin.flush()
    stdin.channel.shutdown_write()

    # leer salida (bloqueante hasta que el proceso termine)
    out = stdout.read().decode('utf-8')
    err = stderr.read().decode('utf-8')

    if err:
        # opcionalmente mostrar errores del lado remoto
        print("REMOTE STDERR:", err, file=sys.stderr)

    try:
        response = json.loads(out.strip() or "{}")
    except json.JSONDecodeError:
        response = {"raw_stdout": out, "stderr": err}

finally:
    client.close()

print("Respuesta remota:", response)
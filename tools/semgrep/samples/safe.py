"""Safe look-alikes of `bad.py`. A rule that fires here fails the scan.

Scanned by `tools/semgrep_gate.py` in every run; never run or imported.
"""
import hmac
import json
import os
import ssl
import subprocess
import tempfile


def shell():
    subprocess.run(["ls", "-l"])
    subprocess.run("ls -l", shell=True)
    os.system("clear")
    subprocess.run(args="ls -l", shell=True)


def data_as_data(blob):
    return json.loads(blob)


def private_file():
    return tempfile.mkstemp()


def certificate_check():
    return ssl.create_default_context()


def compare(token, given):
    if token == "" or "" == token or token == None:  # noqa: E711
        return False
    return hmac.compare_digest(token, given)


def is_one_there(payload):
    return payload.get("token") != "" and payload["token"] != None  # noqa: E711


def same_page(item, stamp):
    return item["digest"] == stamp


def this_mac_only(server):
    server.bind(("127.0.0.1", 8080))

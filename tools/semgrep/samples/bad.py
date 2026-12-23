"""Planted mistakes, one for each Python rule in `../rules.yml`.

`tools/semgrep_gate.py` scans this file in every run and fails the scan when a
rule stays silent on it. It is never run or imported.
"""
import os
import pickle
import ssl
import subprocess
import tempfile


def shell(command):
    subprocess.run(command, shell=True)
    os.system(command)


def data_as_code(blob):
    return pickle.loads(blob)


def guessable_file():
    return tempfile.mktemp()


def no_certificate_check():
    return ssl._create_unverified_context()


def compare(token, given):
    return token == given


def every_network(server):
    server.bind(("0.0.0.0", 8080))

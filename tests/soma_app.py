"""Use real Kykeon tools to edit a fixed Soma app, then compile and boot the verified edit."""
import io
import os
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
import tempfile
import threading
from http.server import HTTPServer

from image import Broker, boot, errors, gateway, project, turns

original = 'Require Import Sandbox.\nmain := print "before edit".\n'
updated = original.replace("before edit", "guest edit verified")
patch = """apply_patch <<'PATCH'
*** Begin Patch
*** Update File: main.soma
@@
-main := print "before edit".
+main := print "guest edit verified".
*** End Patch
PATCH"""


class AppBroker(Broker):
    def reply(self, history):
        last = history[-1]["content"]
        if len(turns) == 0:
            command = "find . -name main.soma && rg -n 'before edit' main.soma && cp main.soma main.orig"
        elif len(turns) == 1:
            assert last.startswith("exit 0\n") and '2:main := print "before edit".' in last, last
            command = patch
        elif len(turns) == 2:
            assert last.startswith("exit 0\n") and "main.soma" in last, last
            command = "diff -u main.orig main.soma"
        else:
            assert len(turns) == 3 and last.startswith("exit 1\n") and '+main := print "guest edit verified".' in last, last
            command = "echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT"
        return "```bash\n" + command + "\n```"


def main():
    with tempfile.TemporaryDirectory() as tmp, HTTPServer((gateway, 0), AppBroker) as server:
        root = Path(tmp)
        disk = root / "root.tar"
        shutil.copyfile(project / "_build/rootfs.tar", disk)
        with tarfile.open(disk, "a") as archive:
            for path, data in [("./etc/mini-soma.cap", b"test-cap"), ("./home/agent/main.soma", original.encode())]:
                info = tarfile.TarInfo(path)
                info.size = len(data)
                archive.addfile(info, io.BytesIO(data))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            log = boot(disk, server.server_port, "mini-soma-agent 'Update the greeting'", dump="/home/agent/main.soma")
        finally:
            server.shutdown()
            thread.join()
        if errors or len(turns) != 4 or "Submitted." not in log:
            raise RuntimeError(f"Guest edit failed: {errors}")
        match = re.search(r'dump /home/agent/main.soma \((\d+) bytes\) -----\n', log)
        if not match:
            raise RuntimeError("Guest did not export main.soma")
        source = log[match.end():].encode()[:int(match[1])]
        if source != updated.encode():
            raise RuntimeError("Guest output differs from the expected fixture")
        (root / "main.soma").write_bytes(source)
        compiler = os.environ.get("SOMA", project.parent / "soma/_build/install/default/bin/soma")
        switch = os.environ.get("SOMA_MIRAGE_SWITCH", "hvf")
        subprocess.run([compiler, "build", "main.soma"], cwd=root, check=True,
                       env=dict(os.environ, SOMA_MIRAGE_SWITCH=switch), timeout=600)
        result = subprocess.run(["opam", "exec", f"--switch={switch}", "--", "solo5-hvt", "--", "main.hvt"],
                                cwd=root, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                check=True, timeout=30)
        if "guest edit verified" not in result.stdout.splitlines():
            raise RuntimeError(result.stdout)
        print("Guest patch, source export, Soma image build and application boot passed")


if __name__ == "__main__":
    main()

"""
maya_vscode_link.py - Connects Visual Studio Code to Autodesk Maya.

This one file has two jobs, depending on where it runs:

  1. INSIDE MAYA (Script Editor, Python tab):
         Open this file and run it. It opens a command port on
         localhost:7001 so VS Code can send code to Maya.

  2. FROM VS CODE (terminal / task):
         python maya_vscode_link.py path/to/script.py
     sends that script to the running Maya session and runs it there.
     Output and errors show up in Maya's Script Editor.

Press Ctrl+Shift+B in VS Code to send the file you are editing
(see .vscode/tasks.json).
"""

import os
import socket
import sys

HOST = "127.0.0.1"
PORT = 7001
PORT_NAME = ":{}".format(PORT)


# --------------------------------------------------------------------------
# Maya side
# --------------------------------------------------------------------------
def open_port(port_name=PORT_NAME):
    """Open a Python command port in Maya (safe to call more than once)."""
    import maya.cmds as cmds

    if cmds.commandPort(port_name, query=True):
        print("VS Code link: port {} is already open.".format(port_name))
        return
    cmds.commandPort(name=port_name, sourceType="python", echoOutput=False)
    print("VS Code link: listening on {}. Ready for VS Code.".format(port_name))


def close_port(port_name=PORT_NAME):
    """Close the command port."""
    import maya.cmds as cmds

    if cmds.commandPort(port_name, query=True):
        cmds.commandPort(name=port_name, close=True)
        print("VS Code link: port {} closed.".format(port_name))


def run_file(path):
    """Called inside Maya by VS Code. Runs a .py file as __main__.

    Modules that live next to the file are unloaded first, so edits to
    your own helper modules are picked up without restarting Maya.
    """
    path = os.path.abspath(path)
    folder = os.path.dirname(path)

    # If the file lives inside a "src" folder (src/ScalingTool/tools/...),
    # put src on the path so "import ScalingTool.core..." works.
    parts = folder.split(os.sep)
    if "src" in parts:
        folder = os.sep.join(parts[: len(parts) - parts[::-1].index("src")])

    if folder not in sys.path:
        sys.path.insert(0, folder)

    # Unload previously imported modules from this folder (fresh reload).
    # normcase: Windows paths aren't case sensitive (VS Code may send "f:\" while the shelf used "F:/")
    folder_key = os.path.normcase(folder) + os.sep
    for name, module in list(sys.modules.items()):
        module_file = getattr(module, "__file__", None) or ""
        if module_file and os.path.normcase(os.path.abspath(module_file)).startswith(folder_key):
            if name != __name__:
                del sys.modules[name]

    with open(path, "r", encoding="utf-8") as f:
        source = f.read()

    print("\n# --- VS Code -> Maya: running {} ---".format(path))
    namespace = {"__name__": "__main__", "__file__": path}
    exec(compile(source, path, "exec"), namespace)


# --------------------------------------------------------------------------
# VS Code side
# --------------------------------------------------------------------------
def send_file(path, host=HOST, port=PORT):
    """Send a file to Maya over the command port and run it there."""
    path = os.path.abspath(path).replace("\\", "/")
    link_path = os.path.abspath(__file__).replace("\\", "/")

    if path == link_path:
        print("That's the link file itself - open the script you want to send.")
        return 1

    # One-line command so Maya's commandPort handles it reliably.
    command = (
        "import sys, importlib.util as _u;"
        "_s = _u.spec_from_file_location('maya_vscode_link', {link!r});"
        "_m = _u.module_from_spec(_s); _s.loader.exec_module(_m);"
        "_m.run_file({path!r})"
    ).format(link=link_path, path=path)

    try:
        with socket.create_connection((host, port), timeout=5) as sock:
            sock.sendall(command.encode("utf-8"))
            sock.settimeout(2)
            try:
                reply = sock.recv(4096).decode("utf-8", "replace").strip("\x00\n ")
            except socket.timeout:
                reply = ""
    except (ConnectionRefusedError, socket.timeout, OSError):
        print(
            "Could not reach Maya on {}:{}.\n"
            "In Maya's Script Editor (Python tab), run maya_vscode_link.py "
            "to open the port, then try again.".format(host, port)
        )
        return 1

    print("Sent to Maya: {}".format(path))
    if reply and reply != "None":
        print("Maya replied: {}".format(reply))
    print("Check Maya's Script Editor for output.")
    return 0


# --------------------------------------------------------------------------
# Entry point
# --------------------------------------------------------------------------
def _in_maya():
    # Check the running program (maya.exe / mayapy.exe), not "can we import maya.cmds":
    # the autocomplete stubs in vendor/mayaSDK are on PYTHONPATH (.env), so that import
    # also works from a normal Python in VS Code's terminal.
    exe = os.path.basename(sys.executable).lower()
    return exe.startswith("maya")


if __name__ == "__main__":
    if _in_maya():
        open_port()
    elif len(sys.argv) > 1:
        sys.exit(send_file(sys.argv[1]))
    else:
        print(__doc__)

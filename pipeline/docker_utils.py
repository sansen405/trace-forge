import io
import tarfile
from pathlib import Path

import docker

_client = None

def client():
    """Connect to Docker once and reuse the connection."""
    global _client
    if _client is None:
        _client = docker.from_env()
    return _client


def build_image(context_dir, tag):
    """Build an image from a folder that contains a Dockerfile (like `docker build -t tag folder`)."""
    image, _logs = client().images.build(path=str(context_dir), tag=tag, rm=True)
    return image


def start_container(tag):
    """Start a container from an image and keep it alive until we remove it."""
    return client().containers.run(tag, "sleep infinity", detach=True)

def run(container, command, workdir="/repo", timeout=120, max_chars=4000):
    """Run one shell command inside the container.

    Returns (exit_code, output_text). Output is cut to the last `max_chars`
    characters, because huge logs confuse models and cost money.
    """
    wrapped = ["timeout", str(timeout), "bash", "-lc", command]
    exit_code, output = container.exec_run(wrapped, workdir=workdir)
    text = output.decode("utf-8", errors="replace")
    if exit_code == 124:  # the exit code `timeout` uses when it kills a command
        text += f"\n[command timed out after {timeout}s]"
    if len(text) > max_chars:
        text = "[...output truncated...]\n" + text[-max_chars:]
    return exit_code, text


def copy_in(container, src_dir, dest_dir):
    """Copy a local folder into the container. Docker's API wants a tar archive."""
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as tar:
        tar.add(str(Path(src_dir)), arcname=".")
    buffer.seek(0)
    container.exec_run(["mkdir", "-p", dest_dir])
    container.put_archive(dest_dir, buffer.getvalue())


def remove(container):
    """Stop and delete the container. The image stays, so the next run starts fresh."""
    container.remove(force=True)
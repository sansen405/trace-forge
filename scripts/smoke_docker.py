import docker

client = docker.from_env()

output = client.containers.run("python:3.11-slim", "python --version", remove=True)

print("Container says:", output.decode().strip())
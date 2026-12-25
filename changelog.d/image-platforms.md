---
kind: added
---
`docker.yml` has a `platforms` input, `linux/amd64`, `linux/arm64` or both (the default, as before), so an app can publish its image for one platform; pass it on both calls. Every build and push also gets the commit as a `COMMIT` build argument, on a pull request too, for an image that shows its commit: an image that declares no `ARG COMMIT` comes out the same. QEMU is set up only when ARM is built. What apps do: nothing; Darkroom passes `platforms: linux/amd64` and takes `VERSION` and `COMMIT` in its Dockerfile when it moves to this workflow (Darkroom#785), and `docs/adopting.md` lists what it publishes today beside what this does. `tests/test_docker_workflow.py`.

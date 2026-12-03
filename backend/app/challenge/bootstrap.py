import os

import httpx

DEFAULT_LOCAL_MODEL = "qwen3:4b"
DEFAULT_LOCAL_DIGEST = "359d7dd4bcdab3d86b87d73ac27966f4dbb9f5efdfcc75d34a8764a09474fae7"


def prepare_local_model(client: httpx.Client, model: str) -> None:
    installed = client.post("/api/show", json={"model": model})
    if installed.status_code == 404:
        client.post("/api/pull", json={"model": model, "stream": False}).raise_for_status()
    else:
        installed.raise_for_status()

    if model == DEFAULT_LOCAL_MODEL:
        listed = client.get("/api/tags")
        listed.raise_for_status()
        digest = next(
            (item.get("digest") for item in listed.json()["models"] if item["name"] == model),
            None,
        )
        if digest != DEFAULT_LOCAL_DIGEST:
            raise RuntimeError(
                f"Qwen3 manifest digest mismatch for {model}: "
                f"expected {DEFAULT_LOCAL_DIGEST}, got {digest or 'missing'}."
            )

    reply = client.post(
        "/api/generate",
        json={
            "model": model,
            "prompt": "Reply with OK.",
            "think": False,
            "stream": False,
            "options": {"num_ctx": 4096, "num_predict": 8, "temperature": 0},
        },
        timeout=httpx.Timeout(90, connect=5),
    )
    reply.raise_for_status()
    if reply.json().get("done") is not True:
        raise RuntimeError("Ollama did not complete the readiness generation.")


def main() -> None:
    provider = os.getenv("MODEL_PROVIDER", "local")
    if provider == "claude":
        if os.getenv("CLAUDE_CONFIGURED") != "yes":
            raise SystemExit("Set ANTHROPIC_API_KEY to use Claude.")
        return
    if provider != "local":
        raise SystemExit("MODEL_PROVIDER must be local or claude.")
    with httpx.Client(base_url="http://ollama:11434", timeout=httpx.Timeout(600, connect=5)) as client:
        prepare_local_model(client, os.getenv("LOCAL_MODEL", DEFAULT_LOCAL_MODEL))


if __name__ == "__main__":
    main()

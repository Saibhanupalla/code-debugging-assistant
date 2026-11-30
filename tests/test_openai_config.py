from app import bootstrap
from app.adapters.openai_repair import OpenAIRepairGenerator


def test_generator_sets_client_timeout_and_bounded_retries():
    generator = OpenAIRepairGenerator(
        api_key="sk-test", timeout_seconds=12.5, max_retries=1
    )

    assert generator.client.timeout == 12.5
    assert generator.client.max_retries == 1


def test_generator_defaults_are_bounded():
    generator = OpenAIRepairGenerator(api_key="sk-test")

    assert generator.client.timeout == 90.0
    assert generator.client.max_retries == 2


def test_bootstrap_reads_timeout_and_retries_from_env(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setenv("LLM_TIMEOUT_SECONDS", "45")
    monkeypatch.setenv("LLM_MAX_RETRIES", "0")

    generator = bootstrap._repair_generator()

    assert generator.client.timeout == 45.0
    assert generator.client.max_retries == 0
